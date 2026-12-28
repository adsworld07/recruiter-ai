"""Prepare a run's report for upload to the deployed staff view (D73).

    python -m evals.benchmark.publish evals/reports/benchmark/<run>.json
    -> evals/reports/benchmark/<run>.upload.json

Reports written before the runner stored each record's label get it here,
from the dataset, exactly as the runner now does after judging. The result is
checked with the same rules the server applies on upload (identity stripped,
no contact details), so what you upload is what gets stored. Upload it on
/admin/benchmark as a Recruiter AI owner, or send it from here (D79):

    RECRUITER_AI_SESSION=<owner session cookie> \
      python -m evals.benchmark.publish evals/reports/benchmark/<run>.json --upload https://app.recruiter-ai.example

--upload posts the prepared report to the site's own upload endpoint, so the
server runs exactly the checks the page's upload runs (owner only, identity
stripped, contact details refused, the same run never stored twice). The
credential is read only from the environment: RECRUITER_AI_SESSION (the value of an
owner's recruiter_ai_session cookie) or RECRUITER_AI_TOKEN (an owner's access token, sent
as a Bearer header). It is never printed, logged or written to a file.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import httpx
from recruiter_ai.platform.benchmark import clean_report

from evals.benchmark.compare import _with_labels
from evals.benchmark.inputs import DATASET_DIR
from evals.benchmark.labels import load_labels
from evals.benchmark.rubric import load_rubrics


def prepare(report: dict, dataset: Path = DATASET_DIR) -> dict:
    labelled = _with_labels(report, load_labels(dataset), load_rubrics(), report["mode"])
    return clean_report(labelled)


UPLOAD_PATH = "/api/v1/platform/benchmark/reports"
SESSION_ENV, TOKEN_ENV = "RECRUITER_AI_SESSION", "RECRUITER_AI_TOKEN"


class UploadFailed(SystemExit):
    pass


def upload(body: bytes, site: str, *, env: dict[str, str] | None = None, client: httpx.Client | None = None) -> dict:
    """POST a prepared report to the site as an owner. Raises UploadFailed with the server's reason."""
    env = os.environ if env is None else env
    session, token = env.get(SESSION_ENV), env.get(TOKEN_ENV)
    if not session and not token:
        raise UploadFailed(
            f"--upload needs an owner's credential in the environment: {SESSION_ENV} (the recruiter_ai_session cookie) "
            f"or {TOKEN_ENV}. Nothing was sent."
        )
    if not site.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise UploadFailed("--upload needs an https:// site address (plain http only for localhost). Nothing was sent.")
    headers = {"Content-Type": "application/json"}
    cookies = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    else:
        cookies["recruiter_ai_session"] = session
    own = client is None
    client = client or httpx.Client(timeout=120)
    try:
        r = client.post(site.rstrip("/") + UPLOAD_PATH, content=body, headers=headers, cookies=cookies)
    except httpx.HTTPError as exc:
        raise UploadFailed(f"Could not reach {site}: {type(exc).__name__}. Nothing was stored.") from None
    finally:
        if own:
            client.close()
    if r.status_code == 201:
        return r.json()
    try:
        payload = r.json()
        reason = (payload.get("error") or {}).get("message") or payload.get("detail") or ""
    except ValueError:
        reason = ""
    if r.status_code in (401, 404):
        reason = "the credential is not a signed-in Recruiter AI owner's (or it has expired)"
    elif r.status_code == 403:
        reason = reason or "only a Recruiter AI owner can upload a report"
    elif r.status_code == 413:
        reason = reason or "the report is larger than the site accepts"
    raise UploadFailed(f"Upload refused ({r.status_code}): {(reason or 'no reason given').rstrip('.')}.")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("report")
    p.add_argument("--out")
    p.add_argument("--upload", metavar="SITE_URL", help="also upload it to this site as an owner (credential from env)")
    args = p.parse_args()
    src = Path(args.report)
    ready = prepare(json.loads(src.read_text()))
    out = Path(args.out) if args.out else src.with_name(src.stem + ".upload.json")
    out.write_text(json.dumps(ready))
    if not args.upload:
        size = out.stat().st_size // 1024
        print(f"{out} ({len(ready['records'])} candidates, {size} KB): upload it on /admin/benchmark")
        return
    stored = upload(out.read_bytes(), args.upload)
    print(f"{out}: uploaded {stored['run_id']} ({stored['candidates']} candidates) to {args.upload}/admin/benchmark")


if __name__ == "__main__":
    main()
