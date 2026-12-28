"""S3 (D21): the workspace's published roles as a LinkedIn job feed.

LinkedIn reads a company's jobs from an XML feed in its job-feed format and
lists them on the company page. This builds that feed from published, open
roles only. Candidates apply on Recruiter AI's own job page (applyUrl), so the
candidate notice, the screening gate and erasure all apply as usual.

Registering the feed URL with LinkedIn needs LinkedIn's approval of the
company, which is an account action outside Recruiter AI.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from html import escape

WORKPLACE = {"remote": "Remote", "hybrid": "Hybrid", "onsite": "On-site", "on_site": "On-site", "on-site": "On-site"}
JOB_TYPE = {
    "full_time": "FULL_TIME", "full-time": "FULL_TIME",
    "part_time": "PART_TIME", "part-time": "PART_TIME",
    "contract": "CONTRACT", "contractor": "CONTRACT",
    "internship": "INTERNSHIP", "temporary": "TEMPORARY", "volunteer": "VOLUNTEER",
}


def description_html(text: str) -> str:
    """The public description as simple HTML (paragraphs and bullet lists), escaped."""
    blocks: list[str] = []
    bullets: list[str] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        bullet = re.match(r"^[•*-]\s+(.*)$", line)
        if bullet:
            bullets.append(f"<li>{escape(bullet.group(1))}</li>")
            continue
        if bullets:
            blocks.append("<ul>" + "".join(bullets) + "</ul>")
            bullets = []
        if line:
            heading = re.match(r"^#+\s*(.*)$", line)
            blocks.append(f"<p><strong>{escape(heading.group(1))}</strong></p>" if heading else f"<p>{escape(line)}</p>")
    if bullets:
        blocks.append("<ul>" + "".join(bullets) + "</ul>")
    return "".join(blocks)


def build(
    *, organization_name: str, linkedin_company_id: str | None, app_url: str, jobs: list, companies: dict[str, str] | None = None
) -> bytes:
    """`jobs`: published, open PublicJob rows. `companies`: the named client of a job
    (by job slug), where that isn't the workspace. Returns UTF-8 XML."""
    base = app_url.rstrip("/")
    root = ET.Element("source")
    ET.SubElement(root, "lastBuildDate").text = datetime.now(UTC).strftime("%a, %d %b %Y %H:%M:%S GMT")
    ET.SubElement(root, "publisherUrl").text = base
    ET.SubElement(root, "publisher").text = organization_name
    ET.SubElement(root, "expectedJobCount").text = str(len(jobs))
    for job in jobs:
        el = ET.SubElement(root, "job")
        ET.SubElement(el, "partnerJobId").text = str(job.id)
        client = (companies or {}).get(job.slug)
        ET.SubElement(el, "company").text = client or organization_name
        if linkedin_company_id and not client:  # the page is the workspace's, not the client's
            ET.SubElement(el, "companyId").text = linkedin_company_id
        ET.SubElement(el, "title").text = job.public_title
        ET.SubElement(el, "description").text = description_html(job.public_description)
        ET.SubElement(el, "applyUrl").text = f"{base}/jobs/{job.slug}?src=linkedin"
        if job.location:
            ET.SubElement(el, "location").text = job.location
        workplace = WORKPLACE.get((job.work_mode or "").strip().lower())
        if workplace:
            ET.SubElement(el, "workplaceTypes").text = workplace
        job_type = JOB_TYPE.get((job.employment_type or "").strip().lower())
        if job_type:
            ET.SubElement(el, "jobtype").text = job_type
        if job.published_at:
            ET.SubElement(el, "listDate").text = job.published_at.astimezone(UTC).strftime("%Y-%m-%d")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
