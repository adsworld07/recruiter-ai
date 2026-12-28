"""D31 readiness: "Where this job is posted" keeps working for as long as the job is open.

- an open job never reads as expired to Google or Indeed, however long it has been open;
- a closed job's panel says it is closed and carries no links to share.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from tests.conftest import register_user
from tests.test_job_feed import _publish
from recruiter_ai.sourcing import distribution


def _job(published_days_ago: int) -> SimpleNamespace:
    published = datetime.now(UTC) - timedelta(days=published_days_ago)
    return SimpleNamespace(
        status="published", published_at=published, created_at=published, slug="backend-engineer",
        public_title="Backend Engineer", public_description="Build things.", employment_type="full_time",
        location="Bengaluru", work_mode="onsite",
    )


def test_an_open_job_never_reads_as_expired() -> None:
    now = datetime.now(UTC)
    # Published 90 days ago and still open: a fixed 60-day window would have expired it a month ago.
    old = distribution.valid_through(_job(90).published_at)
    assert old is not None and old > now + timedelta(days=7)
    # A fresh posting keeps the full window.
    fresh = distribution.valid_through(_job(0).published_at)
    assert fresh is not None and fresh >= now + timedelta(days=distribution.VALID_DAYS - 1)

    data = distribution.job_posting_jsonld(job=_job(90), organization_name="Post & Co", app_url="https://app.example.com")
    assert data is not None and datetime.fromisoformat(data["validThrough"]) > now

    feed = distribution.indeed_feed(organization_name="Post & Co", app_url="https://app.example.com", jobs=[_job(90)])
    expiry = feed.decode().split("<expirationdate>")[1].split("</expirationdate>")[0]
    assert expiry > now.date().isoformat()


async def test_a_closed_jobs_panel_says_closed_and_offers_no_links(client, session_factory) -> None:
    await register_user(client, email="a@closed.example.com", organization_name="Closed Co")
    goal_id = await _publish(client, session_factory, "Backend Engineer")
    live = (await client.get(f"/v1/hiring-goals/{goal_id}/distribution")).json()
    assert live["published"] is True and "/jobs/" in live["links"]["direct"]
    assert live["links"]["linkedin"] == live["links"]["direct"] + "?src=linkedin"

    await client.post(f"/v1/hiring-goals/{goal_id}/close", json={"outcome": "stopped", "reason": "Budget cut", "acknowledge_loose_ends": True})
    closed = (await client.get(f"/v1/hiring-goals/{goal_id}/distribution")).json()
    assert closed["status"] == "closed" and closed["published"] is False
    assert closed["links"] is None and closed["naukri_text"] is None and closed["google"] is None
    assert closed["drafts"] is None


def _rich_job() -> SimpleNamespace:
    job = _job(0)
    job.public_description = (
        "About the role\nYou will own our payments backend.\n\nWhat you'll do\n"
        "• Build payment services in Python\n• Own **PostgreSQL** <performance>\n- Mentor two engineers\n"
        "* Ship weekly\n• Fifth bullet never shown"
    )
    job.work_mode = "hybrid"
    return job


def test_every_share_is_a_full_drafted_post_with_its_own_tracked_link() -> None:
    d = distribution.share_drafts(job=_rich_job(), organization_name="Kite Labs", app_url="https://app.example.com")
    link = "https://app.example.com/jobs/backend-engineer"
    for key, src in (("linkedin_post", "linkedin"), ("whatsapp", "whatsapp"), ("email_body", "email")):
        text = d[key]
        assert "Backend Engineer" in text and "Kite Labs" in text, key
        assert f"{link}?src={src}" in text, key
        assert "Build payment services in Python" in text and "Ship weekly" in text, key
        assert "Fifth bullet" not in text, key  # highlights, not the whole description
        assert "Own PostgreSQL <performance>" in text, key  # markdown dropped, the recruiter's words kept
    assert "Bengaluru" in d["linkedin_post"] and "Hybrid" in d["linkedin_post"]
    assert d["email_subject"] == "We're hiring: Backend Engineer at Kite Labs"
    assert "We're hiring a Backend Engineer at Kite Labs (Bengaluru · Hybrid · Full-time)." in d["email_body"]
    eng = _rich_job()
    eng.public_title = "Engineering Manager"
    body = distribution.share_drafts(job=eng, organization_name=None, app_url="x")["email_body"]
    assert "We're hiring an Engineering Manager" in body
    # LinkedIn Jobs (free job post): paste-ready description ending in the tracked apply link.
    assert d["linkedin_job_description"].rstrip().endswith(f"{link}?src=linkedin")
    assert "Fifth bullet never shown" in d["linkedin_job_description"]  # the full description there


def test_share_links_carry_the_drafted_text() -> None:
    from urllib.parse import parse_qs, urlparse

    links = distribution.channel_links(job=_rich_job(), organization_name="Kite Labs", app_url="https://app.example.com")
    drafts = distribution.share_drafts(job=_rich_job(), organization_name="Kite Labs", app_url="https://app.example.com")
    li = urlparse(links["linkedin_share"])
    assert li.netloc == "www.linkedin.com" and parse_qs(li.query)["text"] == [drafts["linkedin_post"]]
    wa = urlparse(links["whatsapp_share"])
    assert wa.netloc == "api.whatsapp.com" and parse_qs(wa.query)["text"] == [drafts["whatsapp"]]
    mail = parse_qs(urlparse(links["email_share"]).query)
    assert mail["subject"] == [drafts["email_subject"]] and mail["body"] == [drafts["email_body"]]
