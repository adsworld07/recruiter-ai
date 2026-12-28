import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from recruiter_ai.domain.models.events import OutboxEvent
from recruiter_ai.infra.logging import safe_text

logger = logging.getLogger(__name__)

async def process_outbox_events(session_factory: async_sessionmaker, arq_pool: Any) -> None:
    """Poll the database for pending outbox events and dispatch to ARQ."""
    if not arq_pool:
        return
        
    async with session_factory() as session:
        # Lock rows with SKIP LOCKED so multiple workers don't grab the same events
        stmt = (
            select(OutboxEvent)
            .where(OutboxEvent.status == "PENDING")
            .order_by(OutboxEvent.created_at)
            .limit(50)
            .with_for_update(skip_locked=True)
        )
        result = await session.execute(stmt)
        events = result.scalars().all()
        
        if not events:
            return
            
        for event in events:
            try:
                # Dispatch generic domain event processor (to be implemented as needed)
                # For now we'll just log and mark as processed since we don't have TwinActions yet
                logger.info(f"Dispatching OutboxEvent {event.id} of type {event.event_type}")
                # e.g., await arq_pool.enqueue_job("handle_domain_event", event.id)
                
                event.status = "PROCESSED"
                event.processed_at = datetime.now(UTC)
            except Exception as e:
                logger.error("Failed to dispatch OutboxEvent %s: %s", event.id, type(e).__name__, exc_info=True)
                event.attempts += 1
                event.last_error = safe_text(e)
                if event.attempts >= 5:
                    event.status = "FAILED"
                    
        await session.commit()
