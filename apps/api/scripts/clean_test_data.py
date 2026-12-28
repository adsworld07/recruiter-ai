"""
DEV-ONLY: Safely identifies and cleans up duplicate test candidate applications for a specific Hiring Goal.
This script is NOT wired to any API endpoint and should only be run manually by an engineer.
It uses raw asyncpg/SQLAlchemy to cascade delete in the proper topological order.

Usage:
  # Dry run to see what would be deleted
  poetry run python scripts/clean_test_data.py <hiring_goal_id>

  # Actually delete
  poetry run python scripts/clean_test_data.py <hiring_goal_id> --force
"""

import asyncio
import os
import sys
from uuid import UUID
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

# Safety check
if os.getenv("APP_ENV") == "production":
    print("ERROR: Cannot run this script against production.")
    sys.exit(1)

async def clean_goal(goal_id: str, force: bool = False):
    try:
        UUID(goal_id)
    except ValueError:
        print("Invalid goal ID")
        return

    # Use the local dev db url
    db_url = os.getenv("DATABASE_URL", "postgresql+asyncpg://recruiter_ai@127.0.0.1:5432/recruiter_ai")
    engine = create_async_engine(db_url)
    
    async with engine.begin() as conn:
        # 1. Identify duplicates. We keep the most recently updated application for each candidate_id
        apps_query = text("""
            SELECT id, candidate_id, created_at
            FROM candidate_applications
            WHERE hiring_goal_id = :goal_id
            ORDER BY created_at DESC
        """)
        
        result = await conn.execute(apps_query, {"goal_id": goal_id})
        apps = result.fetchall()
        
        if not apps:
            print("No applications found for goal.")
            return

        seen_candidates = set()
        apps_to_delete = []
        
        for app in apps:
            app_id, cand_id, created_at = app
            if cand_id in seen_candidates:
                apps_to_delete.append(str(app_id))
            else:
                seen_candidates.add(cand_id)
                
        # Also identify completely empty candidates (no name, no email) that might be orphaned
        # For simplicity, we just focus on the duplicate constraint here as requested.

        if not apps_to_delete:
            print("No duplicate test applications found.")
            return
            
        print(f"Found {len(apps_to_delete)} duplicate applications to delete: {apps_to_delete}")
        
        if not force:
            print("\nDRY RUN: Pass --force to actually delete these records.")
            return
            
        print("\nDeleting dependent records in topological order...")
        
        # 1. Timeline Events
        await conn.execute(text("DELETE FROM timeline_events WHERE application_id = ANY(:apps)"), {"apps": apps_to_delete})
        
        # 2. Attention Items
        await conn.execute(text("DELETE FROM attention_items WHERE application_id = ANY(:apps)"), {"apps": apps_to_delete})
        
        # 3. Resume Artifacts
        await conn.execute(text("DELETE FROM resume_artifacts WHERE application_id = ANY(:apps)"), {"apps": apps_to_delete})
        
        # 4. Candidate Evidence
        await conn.execute(text("DELETE FROM candidate_evidence WHERE application_id = ANY(:apps)"), {"apps": apps_to_delete})
        
        # 5. Twin Runs -> Decisions -> Requirement Judgments
        await conn.execute(text("""
            DELETE FROM requirement_judgments 
            WHERE decision_id IN (
                SELECT current_decision_id FROM candidate_applications WHERE id = ANY(:apps)
            )
        """), {"apps": apps_to_delete})
        
        await conn.execute(text("DELETE FROM twin_runs WHERE application_id = ANY(:apps)"), {"apps": apps_to_delete})
        
        await conn.execute(text("""
            DELETE FROM decisions 
            WHERE id IN (
                SELECT current_decision_id FROM candidate_applications WHERE id = ANY(:apps)
            )
        """), {"apps": apps_to_delete})
        
        # 6. Finally, the Applications
        await conn.execute(text("DELETE FROM candidate_applications WHERE id = ANY(:apps)"), {"apps": apps_to_delete})
        
        print("Cleanup complete.")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python clean_test_data.py <hiring_goal_id> [--force]")
        sys.exit(1)
        
    goal_id = sys.argv[1]
    force = "--force" in sys.argv
    asyncio.run(clean_goal(goal_id, force))
