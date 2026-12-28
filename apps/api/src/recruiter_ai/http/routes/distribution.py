"""D31: where a search's job is posted, and where its candidates came from.

One read for the Search Room's Posting panel: the tracked links and share
links for every free channel, the workspace feeds (LinkedIn, Indeed and
aggregators), ready-to-paste Naukri text, and the count of candidates by the
door they came through. Nothing here posts anywhere on the recruiter's behalf.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import func, select

from recruiter_ai.domain.clients import client_words
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.repositories import NotFoundError
from recruiter_ai.http.deps import DbDep, PrincipalDep, RepoDep, SettingsDep
from recruiter_ai.sourcing import distribution

router = APIRouter(prefix="/v1/hiring-goals/{hiring_goal_id}", tags=["distribution"])

# Doors other than the public job page, as the recruiter calls them.
SOURCE_LABELS: dict[str, str] = {
    "upload": "Resume upload",
    "manual": "Added by hand",
    "csv_import": "Spreadsheet import",
    "greenhouse_import": "Greenhouse",
    "rediscovery": "Earlier candidates",
    "sourcing:linkedin": "Chrome extension · LinkedIn",
    "sourcing:linkedin_recruiter": "Chrome extension · LinkedIn Recruiter",
    "sourcing:naukri": "Chrome extension · Naukri",
    "sourcing:github": "Chrome extension · GitHub",
}


def source_label(source: str, channel: str | None) -> tuple[str, str]:
    """(key, label) for a candidate's door; public-page applicants by channel."""
    if source == "public_application":
        key = channel or "direct"
        label = distribution.CHANNELS.get(key, distribution.CHANNELS["other"])
        return f"apply:{key}", f"Applied · {label}"
    if source in SOURCE_LABELS:
        return source, SOURCE_LABELS[source]
    if source.startswith("sourcing:"):
        return source, f"Chrome extension · {source.split(':', 1)[1].replace('_', ' ').title()}"
    return source, source.replace("_", " ").capitalize()


@router.get("/distribution")
async def get_distribution(
    hiring_goal_id: UUID, db: DbDep, repo: RepoDep, principal: PrincipalDep, settings: SettingsDep
) -> dict[str, Any]:
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    org = await db.get(Organization, principal.organization_id)
    pj = await repo.get_public_job_for_goal(hiring_goal_id)

    rows = (
        await db.execute(
            select(CandidateApplication.source, CandidateApplication.channel, func.count())
            .where(
                CandidateApplication.hiring_goal_id == hiring_goal_id,
                CandidateApplication.organization_id == principal.organization_id,
            )
            .group_by(CandidateApplication.source, CandidateApplication.channel)
        )
    ).all()
    counts: dict[str, dict[str, Any]] = {}
    for source, channel, n in rows:
        key, label = source_label(source, channel)
        entry = counts.setdefault(key, {"key": key, "label": label, "count": 0})
        entry["count"] += int(n)
    sources = sorted(counts.values(), key=lambda e: (-e["count"], e["label"]))

    base = settings.app_url.rstrip("/")
    feed_token = org.job_feed_token if org else None
    feeds = {
        "enabled": bool(feed_token),
        "linkedin_feed_url": f"{base}/v1/public/job-feeds/{feed_token}.xml" if feed_token else None,
        "indeed_feed_url": f"{base}/v1/public/job-feeds/{feed_token}/indeed.xml" if feed_token else None,
        "linkedin_company_id": org.linkedin_company_id if org else None,
        "can_manage": principal.membership_role == "admin",
    }
    out: dict[str, Any] = {
        "status": pj.status if pj else "not_published",
        "published": bool(pj and pj.status == "published"),
        "sources": sources,
        "total": sum(e["count"] for e in sources),
        "feeds": feeds,
        "links": None,
        "naukri_text": None,
        "drafts": None,
        "google": None,
    }
    if pj is not None and pj.status == "published":
        org_name = client_words(await db.get(HiringGoal, pj.hiring_goal_id)) or (org.name if org else None)
        out["links"] = distribution.channel_links(job=pj, organization_name=org_name, app_url=base)
        out["naukri_text"] = distribution.naukri_text(job=pj, organization_name=org_name, app_url=base)
        out["drafts"] = distribution.share_drafts(job=pj, organization_name=org_name, app_url=base)
        out["google"] = {
            "structured_data": True,
            "valid_through": distribution.valid_through(pj.published_at).isoformat() if pj.published_at else None,
            "rich_results_test_url": "https://search.google.com/test/rich-results?url="
            + quote(distribution.job_url(base, pj.slug), safe=""),
        }
    return out
