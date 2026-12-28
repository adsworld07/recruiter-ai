"""D31: post a job once and let it reach every free place candidates look.

Everything here is pure (no I/O) so it is tested directly.

- `normalize_channel`: the `?src=` an applicant arrived with, allow-listed.
- `job_posting_jsonld`: schema.org/JobPosting for the public job page. Google
  for Jobs and Indeed read it; nothing is listed without it.
- `indeed_feed`: the workspace's open jobs in Indeed's XML format, which most
  aggregators (Jooble, Adzuna, Careerjet, Talent.com ...) also accept.
- `channel_links`: the tracked link and ready-made share links for one job.

Naukri posting is paid and has no public API, so Recruiter AI prepares the text and a
tracked link for the recruiter to paste; it never claims to have posted there.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

from recruiter_ai.domain.clients import OUR_CLIENT
from recruiter_ai.sourcing.job_feed import description_html

# The sites an applicant can arrive from. Anything else is "other".
CHANNELS: dict[str, str] = {
    "direct": "Your job link",
    "linkedin": "LinkedIn",
    "indeed": "Indeed",
    "google": "Google for Jobs",
    "naukri": "Naukri",
    "whatsapp": "WhatsApp",
    "email": "Email",
    "referral": "Referral",
    "careers": "Your careers page",
    "aggregator": "Other job sites",
    "other": "Somewhere else",
}

# A posting stays valid this long after it is published (Google requires an end date
# to show a job as current; the role being closed removes it sooner). A job still open
# past that keeps rolling forward RENEW_DAYS at a time, so Google and Indeed never
# drop a live job as expired: a closed job leaves the page data and feeds at once.
VALID_DAYS = 60
RENEW_DAYS = 30

_EMPLOYMENT = {
    "full_time": "FULL_TIME", "full-time": "FULL_TIME",
    "part_time": "PART_TIME", "part-time": "PART_TIME",
    "contract": "CONTRACTOR", "contractor": "CONTRACTOR",
    "internship": "INTERN", "temporary": "TEMPORARY", "volunteer": "VOLUNTEER",
}
_INDEED_JOBTYPE = {
    "FULL_TIME": "fulltime", "PART_TIME": "parttime", "CONTRACTOR": "contract",
    "INTERN": "internship", "TEMPORARY": "temporary", "VOLUNTEER": "volunteer",
}

# Country names a recruiter is likely to type, to ISO 3166-1 alpha-2.
_COUNTRIES = {
    "india": "IN", "united states": "US", "usa": "US", "us": "US", "united kingdom": "GB", "uk": "GB",
    "singapore": "SG", "united arab emirates": "AE", "uae": "AE", "germany": "DE", "canada": "CA",
    "australia": "AU", "netherlands": "NL", "ireland": "IE", "france": "FR", "spain": "ES",
}
# Indian cities partners hire in most; a bare city name means India.
_INDIAN_CITIES = {
    "bengaluru", "bangalore", "mumbai", "pune", "hyderabad", "chennai", "delhi", "new delhi", "gurugram",
    "gurgaon", "noida", "kolkata", "ahmedabad", "jaipur", "kochi", "chandigarh", "indore", "coimbatore",
    "thiruvananthapuram", "trivandrum", "nagpur", "lucknow", "bhubaneswar", "mysuru", "mysore", "vadodara",
}


def normalize_channel(value: str | None) -> str:
    """The channel to store for an application that came through the job page."""
    v = (value or "").strip().lower()
    if not v:
        return "direct"
    v = re.sub(r"[^a-z]", "", v)
    return v if v in CHANNELS else "other"


def _location_parts(location: str | None) -> dict[str, str]:
    """Best effort: "Bengaluru, Karnataka, India" -> locality, region, country.
    Anything not recognisable is left out rather than guessed."""
    parts = [p.strip() for p in (location or "").split(",") if p.strip()]
    if not parts:
        return {}
    out: dict[str, str] = {"addressLocality": parts[0]}
    country = _COUNTRIES.get(parts[-1].lower()) if len(parts) > 1 else None
    if country:
        out["addressCountry"] = country
        if len(parts) > 2:
            out["addressRegion"] = parts[1]
    elif len(parts) > 1:
        out["addressRegion"] = parts[1]
    if "addressCountry" not in out and parts[0].lower() in _INDIAN_CITIES:
        out["addressCountry"] = "IN"
    return out


def job_url(app_url: str, slug: str, channel: str | None = None) -> str:
    base = f"{app_url.rstrip('/')}/jobs/{quote(slug)}"
    return f"{base}?src={channel}" if channel else base


def valid_through(published_at: datetime | None, now: datetime | None = None) -> datetime | None:
    """When an OPEN job's listing expires. Only ever asked of open jobs (closed ones
    carry no page data and leave the feeds), so it never lapses while the job is live."""
    if published_at is None:
        return None
    now = now or datetime.now(UTC)
    return max(published_at.astimezone(UTC) + timedelta(days=VALID_DAYS), now + timedelta(days=RENEW_DAYS))


def job_posting_jsonld(
    *, job: Any, organization_name: str | None, app_url: str, company: str | None = None, confidential: bool = False
) -> dict[str, Any] | None:
    """schema.org/JobPosting for an open, published job; None otherwise. An employer
    who isn't named is given as "confidential", the value Google asks for."""
    if getattr(job, "status", None) != "published" or not organization_name:
        return None
    published = job.published_at or job.created_at
    data: dict[str, Any] = {
        "@context": "https://schema.org/",
        "@type": "JobPosting",
        "title": job.public_title,
        "description": description_html(job.public_description),
        "identifier": {"@type": "PropertyValue", "name": organization_name, "value": job.slug},
        "datePosted": published.astimezone(UTC).date().isoformat(),
        "validThrough": valid_through(published).isoformat(),  # type: ignore[union-attr]
        "hiringOrganization": "confidential" if confidential else {"@type": "Organization", "name": company or organization_name},
        "directApply": True,
        "url": job_url(app_url, job.slug),
    }
    employment = _EMPLOYMENT.get((job.employment_type or "").strip().lower())
    if employment:
        data["employmentType"] = employment
    address = _location_parts(job.location)
    remote = (job.work_mode or "").strip().lower() == "remote"
    if remote:
        data["jobLocationType"] = "TELECOMMUTE"
        country = address.get("addressCountry")
        # Google requires where a remote job can be done from; leave it out only if unknown.
        if country:
            data["applicantLocationRequirements"] = {"@type": "Country", "name": country}
    if address:
        data["jobLocation"] = {"@type": "Place", "address": {"@type": "PostalAddress", **address}}
    return data


def _text(parent: ET.Element, tag: str, value: str | None) -> None:
    ET.SubElement(parent, tag).text = value or ""


def indeed_feed(*, organization_name: str, app_url: str, jobs: list, companies: dict[str, str] | None = None) -> bytes:
    """Indeed's XML job feed. `jobs`: published, open PublicJob rows. `companies`: the
    named client of a job (by job slug), where that isn't the workspace."""
    base = app_url.rstrip("/")
    root = ET.Element("source")
    _text(root, "publisher", organization_name)
    _text(root, "publisherurl", base)
    _text(root, "lastBuildDate", datetime.now(UTC).strftime("%a, %d %b %Y %H:%M:%S GMT"))
    for job in jobs:
        el = ET.SubElement(root, "job")
        published = (job.published_at or job.created_at).astimezone(UTC)
        _text(el, "title", job.public_title)
        _text(el, "date", published.strftime("%a, %d %b %Y %H:%M:%S GMT"))
        _text(el, "referencenumber", job.slug)
        _text(el, "url", job_url(base, job.slug, "indeed"))
        _text(el, "company", (companies or {}).get(job.slug, organization_name))
        address = _location_parts(job.location)
        _text(el, "city", address.get("addressLocality"))
        _text(el, "state", address.get("addressRegion"))
        _text(el, "country", address.get("addressCountry"))
        _text(el, "description", description_html(job.public_description))
        employment = _EMPLOYMENT.get((job.employment_type or "").strip().lower())
        if employment:
            _text(el, "jobtype", _INDEED_JOBTYPE[employment])
        if (job.work_mode or "").strip().lower() == "remote":
            _text(el, "remotetype", "Fully remote")
        elif (job.work_mode or "").strip().lower() == "hybrid":
            _text(el, "remotetype", "Hybrid remote")
        _text(el, "expirationdate", valid_through(published).strftime("%Y-%m-%d"))  # type: ignore[union-attr]
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def naukri_text(*, job: Any, organization_name: str | None, app_url: str) -> str:
    """Plain text a recruiter can paste into Naukri's job form, ending with the
    tracked apply link so Naukri applicants land in this search."""
    lines = [job.public_title]
    where = organization_name[:1].upper() + organization_name[1:] if organization_name == OUR_CLIENT else organization_name
    facts = [x for x in (where, job.location, (job.work_mode or "").replace("_", " ").title() or None) if x]
    if facts:
        lines.append(" · ".join(facts))
    lines += ["", (job.public_description or "").strip(), "", f"Apply here: {job_url(app_url, job.slug, 'naukri')}"]
    return "\n".join(lines)


_BULLET = re.compile(r"^\s*(?:[•\-*]|\d+[.)])\s+(.+?)\s*$")
# Markdown emphasis and line prefixes only: "<", ">" and lone "*" inside the
# recruiter's words ("<payment> services", "5 > 3") are their text, kept as written.
_EMPHASIS = re.compile(r"\*\*|__|`")
_PREFIX = re.compile(r"^\s*(?:#{1,6}|>)\s*")
HIGHLIGHTS = 4


def _plain(line: str) -> str:
    return _EMPHASIS.sub("", _PREFIX.sub("", line)).strip()


def _highlights(description: str | None) -> list[str]:
    """The first few bullet points of the description, or its opening sentence
    when it has none. Taken from the recruiter's own text, never invented."""
    lines = (description or "").splitlines()
    bullets = [_plain(m.group(1)) for line in lines if (m := _BULLET.match(line))]
    bullets = [b for b in bullets if b]
    if bullets:
        return bullets[:HIGHLIGHTS]
    prose = " ".join(_plain(line) for line in lines if _plain(line))
    first = re.split(r"(?<=[.!?])\s", prose, maxsplit=1)[0] if prose else ""
    return [first[:200]] if first else []


def _facts(job: Any) -> str:
    """"Bengaluru · Hybrid · Full-time": only what the recruiter set."""
    work = (job.work_mode or "").replace("_", " ").replace("-", " ").strip().title() or None
    employment = (job.employment_type or "").replace("_", "-").strip().capitalize() or None
    return " · ".join(x for x in (job.location, work, employment) if x)


def share_drafts(*, job: Any, organization_name: str | None, app_url: str) -> dict[str, str]:
    """Ready-to-send text for each place the recruiter shares the job, each ending
    in that channel's tracked link. The recruiter edits and sends it themselves;
    nothing is posted on their behalf."""
    at = f" at {organization_name}" if organization_name else ""
    facts = _facts(job)
    points = _highlights(job.public_description)
    bullets = "\n".join(f"• {p}" for p in points)

    def link(src: str) -> str:
        return job_url(app_url, job.slug, src)

    linkedin_post = "\n".join(
        x for x in (
            f"We're hiring: {job.public_title}{at} 🚀",
            f"📍 {facts}" if facts else None,
            "",
            "What you'll do:" if bullets else None,
            bullets or None,
            "" if bullets else None,
            f"Apply here: {link('linkedin')}",
            "",
            "Know someone who'd be a great fit? Please share or tag them.",
        ) if x is not None
    )
    whatsapp = "\n".join(
        x for x in (
            f"*We're hiring: {job.public_title}{at}*",
            facts or None,
            "",
            bullets or None,
            "" if bullets else None,
            f"Apply: {link('whatsapp')}",
            "Please forward to anyone who'd be a good fit 🙏",
        ) if x is not None
    )
    email_body = "\n".join(
        x for x in (
            "Hi,",
            "",
            f"We're hiring {'an' if job.public_title[:1].lower() in 'aeiou' else 'a'} {job.public_title}{at}"
            + (f" ({facts})." if facts else "."),
            "",
            "What the role involves:" if bullets else None,
            bullets or None,
            "" if bullets else None,
            f"You can read more and apply here: {link('email')}",
            "",
            "If you know someone who'd be a good fit, please pass this on.",
            "",
            "Thanks!",
        ) if x is not None
    )
    linkedin_job_description = "\n".join(
        [(job.public_description or "").strip(), "", f"Apply here: {link('linkedin')}"]
    )
    return {
        "linkedin_post": linkedin_post,
        "whatsapp": whatsapp,
        "email_subject": f"We're hiring: {job.public_title}{at}",
        "email_body": email_body,
        "linkedin_job_title": job.public_title,
        "linkedin_job_description": linkedin_job_description,
    }


def linkedin_share_url(text: str) -> str:
    """LinkedIn's composer, opened with the post already written. LinkedIn's
    official share link (share-offsite) takes only a URL and opens empty."""
    return f"https://www.linkedin.com/feed/?shareActive=true&text={quote(text, safe='')}"


def whatsapp_share_url(text: str) -> str:
    return f"https://api.whatsapp.com/send?text={quote(text, safe='')}"


def email_share_url(subject: str, body: str) -> str:
    return f"mailto:?subject={quote(subject, safe='')}&body={quote(body, safe='')}"


def channel_links(*, job: Any, organization_name: str | None, app_url: str) -> dict[str, str]:
    """Tracked links and share links for one job. Share links open the site's own
    composer with the drafted text; nothing is posted on the recruiter's behalf."""
    drafts = share_drafts(job=job, organization_name=organization_name, app_url=app_url)
    return {
        "direct": job_url(app_url, job.slug),
        "linkedin": job_url(app_url, job.slug, "linkedin"),
        "naukri": job_url(app_url, job.slug, "naukri"),
        "referral": job_url(app_url, job.slug, "referral"),
        "careers": job_url(app_url, job.slug, "careers"),
        "linkedin_share": linkedin_share_url(drafts["linkedin_post"]),
        "whatsapp_share": whatsapp_share_url(drafts["whatsapp"]),
        "email_share": email_share_url(drafts["email_subject"], drafts["email_body"]),
    }
