"""Recruiter label review (design 2026-12-21, approved 2026-12-22; D82-D84 approved 2026-12-22).

Public: `/v1/public/label-review/{token}`, no sign-in, as the hiring-manager
(`/r/`) and interviewer (`/f/`) links: only a hash of the token is kept, a
rate limit per token, 404 for an unknown, revoked or expired link, and every
answer is checked against the invite's candidates and the role's rubric.

THE BLIND LOCK. Claude's draft for an item is returned only once that item's
blind answer is stored, and a stored blind answer is never changed. The
survey state carries `claude: null` for every item not yet answered, and the
draft endpoint answers 409 until the answer exists.

Nothing public ever returns the reviewer's name or email. Nothing here calls
a model. Only the synthetic benchmark dataset is read.

Staff: `/v1/platform/label-reviews`, behind the D30 gate (404 for anyone who
is not staff, 401 signed out). Operators read; owners create, revoke, extend
and erase. A new link is shown once.
"""

from __future__ import annotations

import hashlib
import secrets
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from recruiter_ai.domain.models.label_review import LabelReviewAnswer, LabelReviewInvite
from recruiter_ai.domain.repositories import DomainError, NotFoundError
from recruiter_ai.http.deps import DbDep, PlatformOwnerDep, PlatformStaffDep, SettingsDep
from recruiter_ai.infra import ratelimit
from recruiter_ai.platform import access
from recruiter_ai.platform import label_review as lr

public_router = APIRouter(prefix="/v1/public/label-review", tags=["label-review-public"])
router = APIRouter(prefix="/v1/platform/label-reviews", tags=["platform"])

LIFETIME = timedelta(days=14)
EXTEND_BY = timedelta(days=7)
ROLE_TYPES_MAX = 12


def _hash(token: str) -> str:
    return hashlib.sha256(token.strip().encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _dataset() -> lr.Dataset:
    ds = lr.load_dataset()
    if ds is None:
        raise DomainError("dataset_unavailable", "The benchmark dataset is not on this server.", 503)
    return ds


def _status(inv: LabelReviewInvite, now: datetime | None = None) -> str:
    now = now or _now()
    if inv.status == "revoked":
        return "revoked"
    if inv.completed_at is not None:
        return "done"
    if inv.expires_at <= now:
        return "expired"
    return "not_opened" if inv.opened_at is None else "in_progress"


async def _answers(db, invite_ids: list[UUID]) -> dict[UUID, dict[str, dict[str, LabelReviewAnswer]]]:
    out: dict[UUID, dict[str, dict[str, LabelReviewAnswer]]] = defaultdict(lambda: defaultdict(dict))
    if not invite_ids:
        return out
    rows = (await db.execute(select(LabelReviewAnswer).where(LabelReviewAnswer.invite_id.in_(invite_ids)))).scalars()
    for a in rows:
        out[a.invite_id][a.candidate_id][a.item] = a
    return out


# ═════════════════════════════════════════════════════════════════ public survey


async def _by_token(db, request: Request, token: str, *, lock: bool = False) -> LabelReviewInvite:
    await ratelimit.enforce(request, ratelimit.LABEL_REVIEW_PER_TOKEN, token[:64])
    q = select(LabelReviewInvite).where(LabelReviewInvite.token_hash == _hash(token))
    if lock:
        q = q.with_for_update()
    inv = (await db.execute(q)).scalar_one_or_none()
    if inv is None or _status(inv) in ("revoked", "expired"):
        raise NotFoundError("Link not found")
    return inv


def _open_for_answers(inv: LabelReviewInvite) -> None:
    if inv.completed_at is not None:
        raise DomainError("review_done", "You've already finished this review. Thank you.", 409)
    if inv.consent_at is None:
        raise DomainError("about_you_first", "Tell us about yourself first.", 409)


def _item_out(ds: lr.Dataset, cid: str, item: lr.Item, a: LabelReviewAnswer | None) -> dict[str, Any]:
    locked = a is not None and a.locked_at is not None
    return {
        "key": item.key, "kind": item.kind, "name": item.name, "description": item.description, "level": item.level,
        "answer": None if not locked else {
            "choice": a.function_view if item.kind == "function" else _choice_of(a),
            "words": lr.answer_words(a), "evidence": list(a.evidence_refs or []),
        },
        # The blind lock: Claude's draft only after this item's own answer is stored.
        "claude": lr.claude_view(ds, cid, item.key) if locked and item.kind == "competency" else None,
        "verdict": None if not locked or a.verdict is None else {"verdict": a.verdict, "reason": a.reason},
    }  # fmt: skip


def _choice_of(a: LabelReviewAnswer) -> str | None:
    return next((k for k, v in lr.CHOICES.items() if v == (a.rating, a.na_reason)), None)


def _survey(ds: lr.Dataset, inv: LabelReviewInvite, answers: dict[str, dict[str, LabelReviewAnswer]]) -> dict[str, Any]:
    role = ds.roles[inv.role_code]
    people = []
    for cid in inv.candidate_ids:
        mine = answers.get(cid, {})
        overall = mine.get(lr.OVERALL_ITEM)
        people.append({
            "id": cid,
            "lines": [{"n": i, "text": t} for i, t in enumerate(ds.candidates[cid]["lines"])],
            "items": [_item_out(ds, cid, item, mine.get(item.key)) for item in role.items],
            "overall": None if overall is None else {"advance": overall.advance, "reason": overall.reason},
            "complete": lr.candidate_complete(role, mine),
        })  # fmt: skip
    return {
        "status": "open",
        "role": {"code": role.code, "title": role.title},
        "about_done": inv.consent_at is not None,
        "expires_at": _iso(inv.expires_at),
        "candidates": people,
        "progress": {"done": sum(1 for p in people if p["complete"]), "of": len(people)},
    }


def _answer_count(answers: dict[str, dict[str, LabelReviewAnswer]]) -> int:
    return sum(1 for by_item in answers.values() for a in by_item.values() if a.locked_at or a.advance)


@public_router.get("/{token}")
async def survey(token: str, request: Request, db: DbDep) -> dict[str, Any]:
    inv = await _by_token(db, request, token)
    answers = (await _answers(db, [inv.id]))[inv.id]
    if inv.completed_at is not None:
        return {"status": "done", "answers": _answer_count(answers)}
    ds = _dataset()
    now = _now()
    inv.opened_at = inv.opened_at or now
    await db.commit()
    return _survey(ds, inv, answers)


class AboutIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=320)
    years: int = Field(ge=0, le=60)
    role_types: list[str] = Field(min_length=1, max_length=ROLE_TYPES_MAX)
    consent: bool


@public_router.post("/{token}/about")
async def about_you(token: str, payload: AboutIn, request: Request, db: DbDep) -> dict[str, bool]:
    inv = await _by_token(db, request, token, lock=True)
    if inv.completed_at is not None:
        raise DomainError("review_done", "You've already finished this review. Thank you.", 409)
    if inv.consent_at is not None:
        raise DomainError("about_done", "We already have your details.", 409)
    if not payload.consent:
        raise HTTPException(status_code=422, detail="Tick the consent line to start.")
    try:
        email = validate_email(payload.email.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError as exc:
        raise DomainError("invalid_email", "Enter a valid email address.", 422) from exc
    types = [t.strip()[:80] for t in payload.role_types if t.strip()]
    if not types:
        raise HTTPException(status_code=422, detail="Say which kinds of roles you hire for.")
    now = _now()
    inv.reviewer_name, inv.reviewer_email = payload.name.strip(), email
    inv.reviewer_years, inv.reviewer_role_types = payload.years, types
    inv.consent_at = inv.last_activity_at = now
    await db.commit()
    return {"about_done": True}


class AnswerIn(BaseModel):
    candidate_id: str = Field(max_length=32)
    item: str = Field(max_length=64)
    # The job-type question: same | related | mixed | different | cant_tell.
    job_type: str | None = None
    # A competency: shown | partly | not_shown_absent | not_shown_unknown | says_otherwise.
    choice: str | None = None
    lines: list[int] = Field(default_factory=list, max_length=40)


def _candidate_of(ds: lr.Dataset, inv: LabelReviewInvite, candidate_id: str) -> lr.Role:
    if candidate_id not in inv.candidate_ids:
        raise NotFoundError("That person isn't part of this review")
    return ds.roles[inv.role_code]


def _item_of(role: lr.Role, key: str) -> lr.Item:
    item = next((i for i in role.items if i.key == key), None)
    if item is None:
        raise NotFoundError("That question isn't part of this role")
    return item


@public_router.post("/{token}/answers", status_code=201)
async def answer(token: str, payload: AnswerIn, request: Request, db: DbDep) -> dict[str, Any]:
    """Store one blind answer and lock it. The response carries Claude's draft, now that it may be seen."""
    inv = await _by_token(db, request, token, lock=True)
    _open_for_answers(inv)
    ds = _dataset()
    role = _candidate_of(ds, inv, payload.candidate_id)
    item = _item_of(role, payload.item)
    existing = (await db.execute(select(LabelReviewAnswer).where(
        LabelReviewAnswer.invite_id == inv.id, LabelReviewAnswer.candidate_id == payload.candidate_id,
        LabelReviewAnswer.item == item.key))).scalar_one_or_none()  # fmt: skip
    if existing is not None and existing.locked_at is not None:
        raise DomainError("answer_locked", "This answer is saved and can't be changed.", 409)
    now = _now()
    a = existing or LabelReviewAnswer(id=uuid4(), invite_id=inv.id, candidate_id=payload.candidate_id, item=item.key,
                                      created_at=now)  # fmt: skip
    if item.kind == "function":
        view = lr.FUNCTION_CHOICES.get(payload.job_type or "")
        if view is None or payload.choice is not None:
            raise HTTPException(status_code=422, detail="Choose how close this person's background is to the role.")
        a.source, a.function_view, a.evidence_refs = "function", view, []
    else:
        mapped = lr.CHOICES.get(payload.choice or "")
        if mapped is None or payload.job_type is not None:
            raise HTTPException(status_code=422, detail="Choose an answer for this question.")
        rating, na_reason = mapped
        try:
            refs = lr.evidence_from_lines(ds, payload.candidate_id, payload.lines)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if rating != "NA" and not refs:
            raise HTTPException(status_code=422, detail="Click at least one resume line your answer rests on.")
        a.source, a.rating, a.na_reason = "resume", rating, na_reason
        a.evidence_refs = refs if rating != "NA" else []
    a.locked_at = a.updated_at = inv.last_activity_at = now
    if existing is None:
        db.add(a)
    await db.commit()
    return _item_out(ds, payload.candidate_id, item, a)


@public_router.get("/{token}/candidates/{candidate_id}/items/{item}/claude")
async def claude_draft(token: str, candidate_id: str, item: str, request: Request, db: DbDep) -> dict[str, Any]:
    """Claude's draft for one item: refused until this reviewer's blind answer for it is stored."""
    inv = await _by_token(db, request, token)
    ds = _dataset()
    role = _candidate_of(ds, inv, candidate_id)
    it = _item_of(role, item)
    if it.kind != "competency":
        raise NotFoundError("There is no draft to show for this question")
    a = (await db.execute(select(LabelReviewAnswer).where(
        LabelReviewAnswer.invite_id == inv.id, LabelReviewAnswer.candidate_id == candidate_id,
        LabelReviewAnswer.item == it.key))).scalar_one_or_none()  # fmt: skip
    if a is None or a.locked_at is None:
        raise DomainError("answer_first", "Give your own answer first. Claude's is shown after yours is saved.", 409)
    return lr.claude_view(ds, candidate_id, it.key) or {}


class VerdictIn(BaseModel):
    candidate_id: str = Field(max_length=32)
    item: str = Field(max_length=64)
    verdict: Literal["agree", "disagree"]
    reason: str = Field(default="", max_length=lr.REASON_MAX)


@public_router.post("/{token}/verdicts")
async def verdict(token: str, payload: VerdictIn, request: Request, db: DbDep) -> dict[str, Any]:
    """Agree or Disagree with Claude's draft, after the reveal. The blind answer beside it never changes."""
    inv = await _by_token(db, request, token, lock=True)
    _open_for_answers(inv)
    ds = _dataset()
    role = _candidate_of(ds, inv, payload.candidate_id)
    item = _item_of(role, payload.item)
    if item.kind != "competency":
        raise NotFoundError("There is no draft to agree or disagree with for this question")
    a = (await db.execute(select(LabelReviewAnswer).where(
        LabelReviewAnswer.invite_id == inv.id, LabelReviewAnswer.candidate_id == payload.candidate_id,
        LabelReviewAnswer.item == item.key))).scalar_one_or_none()  # fmt: skip
    if a is None or a.locked_at is None:
        raise DomainError("answer_first", "Give your own answer first.", 409)
    now = _now()
    a.verdict, a.reason = payload.verdict, payload.reason.strip() or None
    a.updated_at = inv.last_activity_at = now
    await db.commit()
    return _item_out(ds, payload.candidate_id, item, a)


class OverallIn(BaseModel):
    candidate_id: str = Field(max_length=32)
    advance: Literal["yes", "maybe", "no"]
    reason: str = Field(default="", max_length=lr.REASON_MAX)


@public_router.post("/{token}/overall")
async def overall(token: str, payload: OverallIn, request: Request, db: DbDep) -> dict[str, Any]:
    """Would they advance this person to a first interview? Asked once every question above is done."""
    inv = await _by_token(db, request, token, lock=True)
    _open_for_answers(inv)
    ds = _dataset()
    role = _candidate_of(ds, inv, payload.candidate_id)
    answers = (await _answers(db, [inv.id]))[inv.id]
    mine = answers.get(payload.candidate_id, {})
    if not lr.blind_complete(role, mine) or any(mine[i.key].verdict is None for i in role.competencies):
        raise DomainError("questions_first", "Answer every question about this person first.", 409)
    now = _now()
    a = mine.get(lr.OVERALL_ITEM)
    if a is None:
        a = LabelReviewAnswer(id=uuid4(), invite_id=inv.id, candidate_id=payload.candidate_id, item=lr.OVERALL_ITEM,
                              source="overall", evidence_refs=[], created_at=now)  # fmt: skip
        db.add(a)
        mine[lr.OVERALL_ITEM] = a
    a.advance, a.reason, a.updated_at = payload.advance, payload.reason.strip() or None, now
    inv.last_activity_at = now
    if all(lr.candidate_complete(role, answers.get(cid, {})) for cid in inv.candidate_ids):
        inv.completed_at = now
    await db.commit()
    return {"advance": a.advance, "reason": a.reason, "review_done": inv.completed_at is not None}


# ═════════════════════════════════════════════════════════════════ staff


def _invite_out(
    inv: LabelReviewInvite, answers: dict[str, dict[str, LabelReviewAnswer]], role: lr.Role | None
) -> dict[str, Any]:
    done = sum(1 for cid in inv.candidate_ids if role and lr.candidate_complete(role, answers.get(cid, {})))
    return {
        "id": str(inv.id), "pseudonym": lr.pseudonym(inv.id), "role_code": inv.role_code,
        "candidate_ids": list(inv.candidate_ids), "status": _status(inv), "created_at": _iso(inv.created_at),
        "expires_at": _iso(inv.expires_at), "opened_at": _iso(inv.opened_at),
        "last_activity_at": _iso(inv.last_activity_at), "completed_at": _iso(inv.completed_at),
        "candidates_done": done, "answers": _answer_count(answers), "erased": inv.erased_at is not None,
        # Staff-only: the reviewer's own record. Never in a public response.
        "reviewer": None if inv.consent_at is None and inv.erased_at is None else {
            "name": inv.reviewer_name, "email": inv.reviewer_email, "years": inv.reviewer_years,
            "role_types": inv.reviewer_role_types or [], "consented_at": _iso(inv.consent_at),
        },
    }  # fmt: skip


async def _invites(db, role_code: str | None = None) -> list[LabelReviewInvite]:
    q = select(LabelReviewInvite).order_by(LabelReviewInvite.created_at.desc())
    if role_code:
        q = q.where(LabelReviewInvite.role_code == role_code)
    return list((await db.execute(q)).scalars())


async def _reviews(db, role_code: str) -> list[tuple[LabelReviewInvite, dict[str, dict[str, LabelReviewAnswer]]]]:
    invites = await _invites(db, role_code)
    answers = await _answers(db, [i.id for i in invites])
    return [(i, answers[i.id]) for i in sorted(invites, key=lambda i: i.created_at)]


def _role(ds: lr.Dataset, role_code: str) -> lr.Role:
    role = ds.roles.get(role_code)
    if role is None:
        raise NotFoundError("Role not found")
    return role


def _coverage(role: lr.Role, reviews) -> tuple[dict[str, int], dict[str, int]]:
    """(completed blind reviews, still-open assignments) per candidate."""
    completed: dict[str, int] = defaultdict(int)
    pending: dict[str, int] = defaultdict(int)
    for cid, placed in lr.slots(role, reviews).items():
        completed[cid] = len({lr._person(inv) for _s, inv, _a in placed})
    for inv, answers in reviews:
        if _status(inv) in ("not_opened", "in_progress"):
            for cid in inv.candidate_ids:
                if lr.completed_at(role, answers.get(cid, {})) is None:
                    pending[cid] += 1
    return completed, pending


@router.get("")
async def overview(db: DbDep, staff: PlatformStaffDep) -> dict[str, Any]:
    ds = lr.load_dataset()
    invites = await _invites(db)
    answers = await _answers(db, [i.id for i in invites])
    roles = []
    if ds is not None:
        for code, role in sorted(ds.roles.items()):
            reviews = [(i, answers[i.id]) for i in sorted(invites, key=lambda i: i.created_at) if i.role_code == code]
            completed, pending = _coverage(role, reviews)
            ids = lr.role_candidates(ds, code)
            roles.append({
                "role_code": code, "title": role.title, "candidates": len(ids),
                # For choosing by hand: how many completed blind reviews each synthetic candidate has.
                "candidate_reviews": [
                    {"id": c, "completed": completed.get(c, 0), "pending": pending.get(c, 0)} for c in ids
                ],
            })  # fmt: skip
    return {
        "available": ds is not None,
        "dataset_version": ds.version if ds else None,
        "invite_size": lr.INVITE_SIZE,
        "lifetime_days": LIFETIME.days,
        "roles": roles,
        "invites": [_invite_out(i, answers[i.id], ds.roles.get(i.role_code) if ds else None) for i in invites],
    }


class InviteIn(BaseModel):
    role_code: str = Field(min_length=2, max_length=8)
    # Left out: the system picks the candidates with the fewest completed blind reviews.
    candidate_ids: list[str] | None = Field(default=None, min_length=1, max_length=lr.INVITE_SIZE)


@router.post("/invites", status_code=201)
async def create_invite(payload: InviteIn, db: DbDep, owner: PlatformOwnerDep, settings: SettingsDep) -> dict[str, Any]:
    ds = _dataset()
    role = _role(ds, payload.role_code)
    ids = lr.role_candidates(ds, role.code)
    if payload.candidate_ids is not None:
        chosen = list(dict.fromkeys(payload.candidate_ids))
        if len(chosen) != len(payload.candidate_ids) or any(c not in ids for c in chosen):
            raise DomainError("bad_candidates", f"Choose candidates of {role.title}, each once.", 422)
        how = "chosen"
    else:
        completed, pending = _coverage(role, await _reviews(db, role.code))
        chosen, how = lr.assign(ids, completed, pending), "fewest_reviews"
    token = secrets.token_urlsafe(32)
    now = _now()
    inv = LabelReviewInvite(id=uuid4(), role_code=role.code, candidate_ids=chosen, token_hash=_hash(token),
                            expires_at=now + LIFETIME, created_by_user_id=owner.user_id, created_at=now)  # fmt: skip
    db.add(inv)
    await db.flush()
    details = {"invite_id": str(inv.id), "role_code": role.code, "candidates": chosen, "how": how}
    await access.record(db, actor_user_id=owner.user_id, action="label_review.invite_created", details=details)
    await db.commit()
    return {
        **_invite_out(inv, {}, role),
        # Shown once: only the hash is kept.
        "url": f"{settings.app_url.rstrip('/')}/review/{token}",
        "how": how,
    }


async def _invite_or_404(db, invite_id: UUID) -> LabelReviewInvite:
    inv = (
        await db.execute(select(LabelReviewInvite).where(LabelReviewInvite.id == invite_id).with_for_update())
    ).scalar_one_or_none()
    if inv is None:
        raise NotFoundError("Invite not found")
    return inv


async def _out_one(db, inv: LabelReviewInvite) -> dict[str, Any]:
    ds = lr.load_dataset()
    return _invite_out(inv, (await _answers(db, [inv.id]))[inv.id], ds.roles.get(inv.role_code) if ds else None)


@router.post("/invites/{invite_id}/revoke")
async def revoke_invite(invite_id: UUID, db: DbDep, owner: PlatformOwnerDep) -> dict[str, Any]:
    inv = await _invite_or_404(db, invite_id)
    inv.status = "revoked"
    await access.record(
        db, actor_user_id=owner.user_id, action="label_review.invite_revoked", details={"invite_id": str(inv.id)}
    )
    await db.commit()
    return await _out_one(db, inv)


class ExtendIn(BaseModel):
    days: int = Field(default=EXTEND_BY.days, ge=1, le=30)


@router.post("/invites/{invite_id}/extend")
async def extend_invite(invite_id: UUID, payload: ExtendIn, db: DbDep, owner: PlatformOwnerDep) -> dict[str, Any]:
    inv = await _invite_or_404(db, invite_id)
    if inv.status == "revoked":
        raise DomainError("revoked", "This link was revoked. Create a new invite instead.", 409)
    inv.expires_at = max(inv.expires_at, _now()) + timedelta(days=payload.days)
    await access.record(db, actor_user_id=owner.user_id, action="label_review.invite_extended",
                        details={"invite_id": str(inv.id), "days": payload.days})  # fmt: skip
    await db.commit()
    return await _out_one(db, inv)


class EraseIn(BaseModel):
    # Also delete their answers. Without it the answers stay, under the invite's pseudonym only.
    with_answers: bool = False
    reason: str = Field(min_length=1, max_length=500)


@router.post("/invites/{invite_id}/erase")
async def erase_reviewer(invite_id: UUID, payload: EraseIn, db: DbDep, owner: PlatformOwnerDep) -> dict[str, Any]:
    """A reviewer asked to be forgotten: their name, email, years and role types are cleared."""
    inv = await _invite_or_404(db, invite_id)
    inv.reviewer_name = inv.reviewer_email = None
    inv.reviewer_years, inv.reviewer_role_types = None, None
    inv.erased_at, inv.status = _now(), "revoked"
    if payload.with_answers:
        await db.execute(delete(LabelReviewAnswer).where(LabelReviewAnswer.invite_id == inv.id))
    await access.record(db, actor_user_id=owner.user_id, action="label_review.reviewer_erased", reason=payload.reason,
                        details={"invite_id": str(inv.id), "with_answers": payload.with_answers})  # fmt: skip
    await db.commit()
    return await _out_one(db, inv)


@router.get("/roles/{role_code}/results")
async def role_results(role_code: str, db: DbDep, staff: PlatformStaffDep) -> dict[str, Any]:
    ds = _dataset()
    role = _role(ds, role_code)
    return lr.results(ds, role, await _reviews(db, role.code))


@router.get("/roles/{role_code}/export")
async def role_export(role_code: str, db: DbDep, staff: PlatformStaffDep) -> Response:
    """The blind answers as a `ground_truth` review sheet: `finalize` reads it unchanged."""
    ds = _dataset()
    role = _role(ds, role_code)
    body = lr.export_csv(role, await _reviews(db, role.code))
    name = f"label-review-{role.code.lower()}-{_now().strftime('%Y%m%d')}.csv"
    return Response(body, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})
