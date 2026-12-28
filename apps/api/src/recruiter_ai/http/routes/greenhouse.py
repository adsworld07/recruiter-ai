"""D31: bring a job's candidates in from the partner's own Greenhouse.

Admin: connect (Client ID + Secret of Harvest V3 OAuth credentials; checked
before saving, sealed, never returned) and disconnect.
Recruiter: pick a Greenhouse job, preview its active candidates, import the
chosen ones into a Recruiter AI search. A resume on file is read like any upload; a
person without one is read from a self-reported profile (S2). Deduplicated by
email like every other door. Nobody is contacted and nothing is written back.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from recruiter_ai.domain.candidates import CreateCandidateInput, create_candidate_application, normalize_email
from recruiter_ai.domain.enums import CandidateSource, ProcessingJobStage, ProcessingJobStatus
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.sourcing import AtsConnection
from recruiter_ai.domain.repositories import ConflictError, DomainError
from recruiter_ai.http.deps import ArqDep, DbDep, PrincipalDep, RepoDep, SettingsDep
from recruiter_ai.http.routes.candidate_import import _published_goal
from recruiter_ai.infra.jobs import commit_then_enqueue
from recruiter_ai.infra.storage import store_file
from recruiter_ai.infra.uploads import UploadRejected, validate_resume_bytes
from recruiter_ai.sourcing import greenhouse
from recruiter_ai.sourcing.profile_document import queue_for_reading

router = APIRouter(tags=["greenhouse"])

SOURCE_LABEL = "Greenhouse"
MAX_IMPORT = 200

# Tests replace this to drive the client with recorded responses.
transport_factory = lambda: None  # noqa: E731


class ConnectIn(BaseModel):
    client_id: str = Field(min_length=4, max_length=200)
    client_secret: str = Field(min_length=4, max_length=500)


class ImportIn(BaseModel):
    greenhouse_job_id: int
    application_ids: list[int] = Field(min_length=1, max_length=MAX_IMPORT)


def _admin(principal) -> None:
    if principal.membership_role != "admin":
        raise HTTPException(status_code=403, detail="Only a workspace admin can do this.")


async def _connection(db, organization_id) -> AtsConnection | None:
    return (
        await db.execute(
            select(AtsConnection).where(
                AtsConnection.organization_id == organization_id, AtsConnection.provider == "greenhouse"
            )
        )
    ).scalar_one_or_none()


def _status(conn: AtsConnection | None, principal) -> dict[str, Any]:
    return {
        "connected": conn is not None,
        "client_id_hint": conn.secret_hint if conn else None,
        "connected_at": conn.created_at.isoformat() if conn else None,
        "last_used_at": conn.last_used_at.isoformat() if conn and conn.last_used_at else None,
        "last_error": conn.last_error if conn else None,
        "can_manage": principal.membership_role == "admin",
    }


async def _client(db, principal, settings) -> tuple[greenhouse.GreenhouseClient, AtsConnection]:
    conn = await _connection(db, principal.organization_id)
    if conn is None:
        raise DomainError(
            "greenhouse_not_connected",
            "Greenhouse isn't connected. An admin can connect it in Settings → Integrations.",
            409,
        )
    try:
        client_id, secret = greenhouse.unseal(conn.sealed_secret, settings)
    except Exception as exc:  # a key rotation or a damaged row
        raise DomainError(
            "greenhouse_credentials_unreadable",
            "The saved Greenhouse credentials can't be read. An admin needs to connect Greenhouse again.",
            409,
        ) from exc
    return greenhouse.GreenhouseClient(client_id, secret, transport=transport_factory()), conn


async def _call(db, conn: AtsConnection, coro):
    try:
        result = await coro
    except greenhouse.GreenhouseError as exc:
        conn.last_error = str(exc)
        await db.commit()
        raise DomainError("greenhouse_error", str(exc), 502) from exc
    conn.last_used_at, conn.last_error = datetime.now(UTC), None
    return result


@router.get("/v1/integrations/greenhouse")
async def greenhouse_status(db: DbDep, principal: PrincipalDep) -> dict[str, Any]:
    return _status(await _connection(db, principal.organization_id), principal)


@router.put("/v1/integrations/greenhouse")
async def connect_greenhouse(payload: ConnectIn, db: DbDep, principal: PrincipalDep, settings: SettingsDep) -> dict[str, Any]:
    _admin(principal)
    client = greenhouse.GreenhouseClient(
        payload.client_id.strip(), payload.client_secret.strip(), transport=transport_factory()
    )
    try:
        await client.check()
    except greenhouse.GreenhouseError as exc:
        raise DomainError("greenhouse_rejected", str(exc), 422) from exc
    conn = await _connection(db, principal.organization_id)
    sealed = greenhouse.seal(payload.client_id.strip(), payload.client_secret.strip(), settings)
    if conn is None:
        conn = AtsConnection(
            id=uuid4(), organization_id=principal.organization_id, provider="greenhouse", sealed_secret=sealed,
            secret_hint=greenhouse.hint(payload.client_id), created_by_user_id=principal.user_id,
        )
        db.add(conn)
    else:
        conn.sealed_secret, conn.secret_hint = sealed, greenhouse.hint(payload.client_id)
        conn.created_by_user_id, conn.created_at, conn.last_error = principal.user_id, datetime.now(UTC), None
    conn.last_used_at = datetime.now(UTC)
    await db.commit()
    return _status(conn, principal)


@router.delete("/v1/integrations/greenhouse")
async def disconnect_greenhouse(db: DbDep, principal: PrincipalDep) -> dict[str, Any]:
    _admin(principal)
    conn = await _connection(db, principal.organization_id)
    if conn is not None:
        await db.delete(conn)
        await db.commit()
    return _status(None, principal)


@router.get("/v1/integrations/greenhouse/jobs")
async def greenhouse_jobs(db: DbDep, principal: PrincipalDep, settings: SettingsDep) -> list[dict[str, Any]]:
    client, conn = await _client(db, principal, settings)
    jobs = await _call(db, conn, client.open_jobs())
    await db.commit()
    return jobs


async def _emails_on_role(db, repo, hiring_goal_id: UUID) -> set[str]:
    rows = await db.execute(
        repo.scoped(
            select(Candidate.email)
            .join(CandidateApplication, CandidateApplication.candidate_id == Candidate.id)
            .where(CandidateApplication.hiring_goal_id == hiring_goal_id, Candidate.email.is_not(None)),
            CandidateApplication.organization_id,
        )
    )
    return {normalize_email(e) for (e,) in rows.all() if e}


async def _pipeline(client: greenhouse.GreenhouseClient, job_id: int) -> list[dict[str, Any]]:
    apps = await client.applications(job_id)
    people = await client.candidates(sorted({int(a["candidate_id"]) for a in apps if a.get("candidate_id")}))
    resumes = await client.resumes([int(a["id"]) for a in apps])
    out = []
    for a in apps:
        c = people.get(int(a.get("candidate_id") or 0))
        if c is None:
            continue
        p = greenhouse.person(c)
        if not p["name"] and not p["email"]:
            continue
        out.append({
            "application_id": int(a["id"]),
            "stage": a.get("stage_name"),
            "has_resume": int(a["id"]) in resumes,
            "resume": resumes.get(int(a["id"])),
            **p,
        })
    return out


@router.get("/v1/hiring-goals/{hiring_goal_id}/import/greenhouse/{greenhouse_job_id}")
async def preview_greenhouse(
    hiring_goal_id: UUID, greenhouse_job_id: int, db: DbDep, repo: RepoDep, principal: PrincipalDep, settings: SettingsDep
) -> dict[str, Any]:
    """Nothing is written: the job's active candidates and who is already here."""
    await _published_goal(repo, hiring_goal_id)
    client, conn = await _client(db, principal, settings)
    people = await _call(db, conn, _pipeline(client, greenhouse_job_id))
    await db.commit()
    here = await _emails_on_role(db, repo, hiring_goal_id)
    return {
        "candidates": [
            {k: v for k, v in p.items() if k not in ("resume", "phone", "linkedin_url")}
            | {"already_on_role": bool(p["email"] and normalize_email(p["email"]) in here)}
            for p in people
        ],
        "max_import": MAX_IMPORT,
    }


async def _attach_resume(db, repo, *, application, data: bytes, filename: str, mime: str) -> Any:
    sha = hashlib.sha256(data).hexdigest()
    key = await store_file(sha, data, organization_id=repo.organization_id)
    artifact = ResumeArtifact(
        id=uuid4(), organization_id=repo.organization_id, candidate_id=application.candidate_id,
        application_id=application.id, s3_key=key, content_sha256=sha, file_name=filename, mime_type=mime,
        parse_status="pending",
    )
    db.add(artifact)
    await db.flush()
    job = CandidateProcessingJob(
        id=uuid4(), organization_id=repo.organization_id, hiring_goal_id=application.hiring_goal_id,
        application_id=application.id, resume_artifact_id=artifact.id, status=ProcessingJobStatus.QUEUED.value,
        current_stage=ProcessingJobStage.RECEIVED.value,
    )
    db.add(job)
    await db.flush()
    return job.id


@router.post("/v1/hiring-goals/{hiring_goal_id}/import/greenhouse", status_code=201)
async def import_greenhouse(
    hiring_goal_id: UUID,
    payload: ImportIn,
    db: DbDep,
    repo: RepoDep,
    principal: PrincipalDep,
    settings: SettingsDep,
    arq_pool: ArqDep,
) -> dict[str, Any]:
    await _published_goal(repo, hiring_goal_id)
    client, conn = await _client(db, principal, settings)
    chosen = set(payload.application_ids)
    people = [p for p in await _call(db, conn, _pipeline(client, payload.greenhouse_job_id)) if p["application_id"] in chosen]
    imported = already = with_resume = from_profile = needs_resume = 0
    errors: list[dict[str, Any]] = []
    jobs: list[Any] = []
    for p in people:
        label = p["name"] or p["email"]
        resume_bytes = resume_name = resume_mime = None
        if p["resume"] and p["resume"].get("url"):
            try:
                data = await client.download(p["resume"]["url"])
                validated = validate_resume_bytes(data, p["resume"].get("filename") or "resume.pdf")
                resume_bytes, resume_name, resume_mime = validated.content, validated.filename, validated.mime_type
            except (greenhouse.GreenhouseError, UploadRejected) as exc:
                # Read from the profile instead, and say why.
                errors.append({"name": label, "reason": f"Resume not used: {getattr(exc, 'message', None) or exc}"})
        profile = {
            "title": p["title"], "company": p["company"], "location": p["location"], "phone": p["phone"],
            "linkedin_url": p["linkedin_url"], "skills": [], "summary": None, "source_platform": "greenhouse",
            "greenhouse_application_id": p["application_id"], "raw": {},
        }
        try:
            async with db.begin_nested():
                created = await create_candidate_application(
                    db, repo, hiring_goal_id=hiring_goal_id,
                    data=CreateCandidateInput(
                        name=p["name"], email=p["email"], source=CandidateSource.GREENHOUSE_IMPORT,
                        normalized_profile={k: v for k, v in profile.items() if v is not None},
                    ),
                )
                application = await repo.get_application(created.application_id)
                if resume_bytes is not None:
                    jobs.append(await _attach_resume(
                        db, repo, application=application, data=resume_bytes, filename=resume_name, mime=resume_mime,
                    ))
                    with_resume += 1
                else:
                    candidate = await repo.get_candidate(created.candidate_id)
                    queued = await queue_for_reading(
                        db, repo, candidate=candidate, application=application, hiring_goal_id=hiring_goal_id,
                        source=SOURCE_LABEL,
                    )
                    if queued is not None:
                        jobs.append(queued[1])
                        from_profile += 1
                    else:
                        # Nothing to read but a name: a "Needs you" item asks for a resume.
                        needs_resume += 1
        except ConflictError:
            already += 1
            continue
        imported += 1
    missing = len(chosen) - len(people)
    if missing > 0:
        errors.append({"name": None, "reason": f"{missing} chosen candidate(s) are no longer active on that Greenhouse job."})
    await commit_then_enqueue(db, arq_pool, jobs)
    return {
        "imported": imported, "already_on_role": already, "with_resume": with_resume, "from_profile": from_profile,
        "needs_resume": needs_resume, "errors": errors,
    }
