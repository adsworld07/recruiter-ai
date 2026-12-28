"""S1 / D19: rediscovery of people the workspace already holds.

Pins: proposed terms are cleaned; quotes are verbatim and contain a term; people
already on the search, anonymized people and other workspaces are excluded;
adding copies (never moves) and HOLDS the person as "Not yet applied" (D35):
nothing is read and nobody is contacted until a recruiter-approved invitation
goes out and they apply, with the resume on file or a newer one; a rediscovered
person who never applied gets no screening question, one who applied does.
"""

from __future__ import annotations

import io
import json
import re
import secrets
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from tests.conftest import register_user
from recruiter_ai.communication import message_tasks
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import ResumeArtifact, ResumeDocument
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
from recruiter_ai.domain.models.investigation import InvestigationCommunication
from recruiter_ai.domain.models.journey import CandidateMessage
from recruiter_ai.domain.models.public_job import PublicJob
from recruiter_ai.domain.models.sourcing import SourcingCandidateLink, SourcingRun
from recruiter_ai.domain.models.twin_run import TwinRun
from recruiter_ai.http.deps import get_llm
from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
from recruiter_ai.llm.gateway import build_gateway
from recruiter_ai.llm.providers.fake import FakeProvider
from recruiter_ai.sourcing.rediscovery import MAX_ADD, clean_terms, find_quote

PLANTED = [
    "Owned the payments API; ran PostgreSQL in production and was on-call for incidents.",
    "Migrated PostgreSQL clusters to AWS and led the on-call rotation.",
    "Built reporting on PostgreSQL for the finance team.",
    "Primary on-call engineer for the checkout service.",
    "Tuned PostgreSQL queries and indexes for a high-traffic marketplace.",
    "Wrote runbooks and handled on-call escalations for the core platform.",
]
UNRELATED = [
    "Brand marketing lead; ran campaigns across social channels.",
    "Graphic designer focused on packaging and print.",
    "Good communicator, managed vendor relationships in procurement.",
    "Sales executive covering enterprise accounts in the north region.",
]


# ── Unit ─────────────────────────────────────────────────────────────────


def test_clean_terms_drops_long_duplicate_and_protected_terms() -> None:
    raw = [
        "PostgreSQL",
        "postgresql",
        "on-call",
        "a b c d",
        "x",
        "under 30",
        '"AWS"',
        "!!",
        "Kafka",
        "Redis",
        "Go",
        "Rust",
    ]
    assert clean_terms(raw) == ["PostgreSQL", "on-call", "AWS", "Kafka", "Redis", "Go"]


def test_find_quote_matches_whole_words_and_returns_verbatim_text() -> None:
    text = "A good engineer. Shipped services in Go and Python."
    term, quote = find_quote(text, ["go"])
    assert term == "go" and "in Go and" in quote and quote.replace("…", "") in text
    assert find_quote("A good engineer", ["go"]) is None


# ── Fixtures ─────────────────────────────────────────────────────────────


async def _goal(client, session_factory, title: str) -> UUID:
    goal_id = UUID((await client.post("/v1/hiring-goals", json={"title": title, "description_raw": "R."})).json()["id"])
    async with session_factory() as session:
        (await session.get(HiringGoal, goal_id)).status = "published"
        await session.commit()
    return goal_id


async def _person(
    session_factory, org_id: UUID, goal_id: UUID, name: str, text: str | None, *, cleared: bool = False
) -> UUID:
    from datetime import UTC, datetime

    async with session_factory() as session:
        cand = Candidate(
            id=uuid4(),
            organization_id=org_id,
            name=name,
            source="manual",
            pii_cleared_at=datetime.now(UTC) if cleared else None,
        )
        session.add(cand)
        await session.flush()
        app = CandidateApplication(
            id=uuid4(), organization_id=org_id, candidate_id=cand.id, hiring_goal_id=goal_id, source="manual"
        )
        session.add(app)
        await session.flush()
        if text is not None:
            art = ResumeArtifact(
                id=uuid4(),
                organization_id=org_id,
                candidate_id=cand.id,
                application_id=app.id,
                s3_key=f"{org_id}/{uuid4().hex}",
                content_sha256=uuid4().hex,
                file_name="cv.pdf",
                mime_type="application/pdf",
                parse_status="success",
                extracted_text=text,
            )
            session.add(art)
            await session.flush()
            session.add(
                ResumeDocument(
                    organization_id=org_id,
                    hiring_goal_id=goal_id,
                    candidate_id=cand.id,
                    application_id=app.id,
                    resume_artifact_id=art.id,
                    text=text,
                )
            )
        await session.commit()
        return cand.id


def _use_terms(app, terms_by_requirement: dict[str, list[str]]) -> None:
    payload = {"requirements": [{"requirement_id": rid, "terms": ts} for rid, ts in terms_by_requirement.items()]}
    gateway = build_gateway(app.state.settings, {"gemini": FakeProvider("gemini", payload)})
    app.dependency_overrides[get_llm] = lambda: gateway


async def _seed(app, client, session_factory, org: str) -> dict:
    user = await register_user(client, email=f"r@{org}.example.com", organization_name=org)
    org_id = UUID(user["organization_id"])
    old_goal = await _goal(client, session_factory, "Old search")
    target = await _goal(client, session_factory, "Backend Engineer")
    async with session_factory() as session:
        req = Requirement(
            id=uuid4(),
            organization_id=org_id,
            hiring_goal_id=target,
            name="Production ownership",
            description="Runs services in production.",
            importance="must_have",
            version=1,
            type="experience",
            source="recruiter",
            confirmation_state="confirmed",
        )
        session.add(req)
        await session.commit()
    planted = [await _person(session_factory, org_id, old_goal, f"Planted {i}", t) for i, t in enumerate(PLANTED)]
    unrelated = [await _person(session_factory, org_id, old_goal, f"Other {i}", t) for i, t in enumerate(UNRELATED)]
    on_target = await _person(session_factory, org_id, target, "Already Here", PLANTED[0])
    cleared = await _person(session_factory, org_id, old_goal, "Erased", PLANTED[1], cleared=True)
    await _person(session_factory, org_id, old_goal, "No Resume", None)
    _use_terms(app, {str(req.id): ["PostgreSQL", "on-call", "married", "PostgreSQL"], "not-a-requirement": ["x"]})
    app.state.arq_pool = AsyncMock()
    return {
        "org_id": org_id,
        "old_goal": old_goal,
        "target": target,
        "planted": planted,
        "unrelated": unrelated,
        "on_target": on_target,
        "cleared": cleared,
    }


def _url(s: dict, tail: str = "preview") -> str:
    return f"/v1/hiring-goals/{s['target']}/sourcing/rediscovery/{tail}"


# ── Preview ──────────────────────────────────────────────────────────────


async def test_preview_finds_planted_people_with_verbatim_quotes(app, client, session_factory) -> None:
    s = await _seed(app, client, session_factory, "redisc")
    res = await client.post(_url(s))
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["terms"][0]["terms"] == ["PostgreSQL", "on-call"]  # protected + duplicate terms dropped
    found = {UUID(p["candidate_id"]) for p in body["people"]}
    assert set(s["planted"]) <= found
    assert not found & set(s["unrelated"])
    assert s["on_target"] not in found and s["cleared"] not in found
    assert body["unreadable_count"] == 1

    for person in body["people"]:
        assert person["other_searches"][0]["title"] == "Old search"
        for m in person["matches"]:
            assert m["term"].casefold() in m["quote"].casefold()
            assert any(m["quote"].replace("…", "") in t for t in PLANTED)
        assert "score" not in json.dumps(person)

    async with session_factory() as session:
        run = await session.get(SourcingRun, UUID(body["run_id"]))
        assert run.status == "draft" and set(run.plan_snapshot["shown"]) == {str(c) for c in found}
        assert (
            await session.execute(
                select(func.count())
                .select_from(CandidateApplication)
                .where(CandidateApplication.hiring_goal_id == s["target"])
            )
        ).scalar_one() == 1  # preview adds nobody


async def test_preview_requires_a_published_search(app, client, session_factory) -> None:
    s = await _seed(app, client, session_factory, "rediscdraft")
    async with session_factory() as session:
        (await session.get(HiringGoal, s["target"])).status = "evaluation_confirmed"
        await session.commit()
    res = await client.post(_url(s))
    assert res.status_code == 409 and res.json()["error"]["code"] == "goal_not_published"


async def test_preview_and_add_are_tenant_scoped(app, client, session_factory) -> None:
    s = await _seed(app, client, session_factory, "rediscowner")
    run_id = (await client.post(_url(s))).json()["run_id"]
    other = await register_user(client, email="r@rediscintruder.example.com", organization_name="rediscintruder")
    assert (await client.post(_url(s))).status_code == 404
    assert (
        await client.post(_url(s, f"{run_id}/add"), json={"candidate_ids": [str(s["planted"][0])]})
    ).status_code == 404

    # The intruder's own search never sees the owner's people.
    own_goal = await _goal(client, session_factory, "Intruder search")
    async with session_factory() as session:
        session.add(
            Requirement(
                id=uuid4(),
                organization_id=UUID(other["organization_id"]),
                hiring_goal_id=own_goal,
                name="Production ownership",
                description="d",
                importance="must_have",
                version=1,
                type="experience",
                source="recruiter",
                confirmation_state="confirmed",
            )
        )
        await session.commit()
    res = await client.post(f"/v1/hiring-goals/{own_goal}/sourcing/rediscovery/preview")
    assert res.status_code == 200 and res.json()["people"] == []


# ── Add ──────────────────────────────────────────────────────────────────


async def test_add_holds_people_until_they_apply(app, client, session_factory) -> None:
    s = await _seed(app, client, session_factory, "rediscadd")
    run_id = (await client.post(_url(s))).json()["run_id"]
    chosen = [str(c) for c in s["planted"][:3]]

    res = await client.post(_url(s, f"{run_id}/add"), json={"candidate_ids": chosen})
    assert res.status_code == 201, res.text
    body = res.json()
    assert len(body["added"]) == 3 and body["skipped"] == [] and body["replay"] is False
    app.state.arq_pool.enqueue_job.assert_not_awaited()  # nothing is read before they apply

    async with session_factory() as session:
        new_apps = (
            (
                await session.execute(
                    select(CandidateApplication).where(
                        CandidateApplication.hiring_goal_id == s["target"], CandidateApplication.source == "rediscovery"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert {str(a.candidate_id) for a in new_apps} == set(chosen)
        assert {a.stage for a in new_apps} == {"sourced"}
        originals = (
            (
                await session.execute(
                    select(CandidateApplication).where(CandidateApplication.hiring_goal_id == s["old_goal"])
                )
            )
            .scalars()
            .all()
        )
        assert len(originals) == len(PLANTED) + len(UNRELATED) + 2  # nothing moved
        new_ids = [a.id for a in new_apps]
        for model in (CandidateProcessingJob, ResumeArtifact, AttentionItem):
            rows = await session.scalar(
                select(func.count()).select_from(model).where(model.application_id.in_(new_ids))
            )
            assert rows == 0, model.__name__  # not read, not judged, not in anyone's queue
        assert (await session.execute(select(CandidateMessage))).scalars().all() == []  # nobody contacted
        links = (
            (
                await session.execute(
                    select(SourcingCandidateLink).where(SourcingCandidateLink.sourcing_run_id == UUID(run_id))
                )
            )
            .scalars()
            .all()
        )
        assert len(links) == 3 and {link.source_platform for link in links} == {"internal"}
        assert (await session.get(SourcingRun, UUID(run_id))).status == "completed"

    listed = (await client.get(f"/v1/hiring-goals/{s['target']}/applications")).json()
    added_ids = {a["application_id"] for a in body["added"]}
    rows = [r for r in listed if r["application_id"] in added_ids]
    assert len(rows) == 3
    assert all(r["stage_label"] == "Not yet applied" and r["lane"] is None and r["judgment"] is None for r in rows)
    assert {r["invitation_state"] for r in rows} == {"not_invited"}

    replay = await client.post(_url(s, f"{run_id}/add"), json={"candidate_ids": chosen})
    assert replay.status_code == 201 and replay.json()["replay"] is True and len(replay.json()["added"]) == 3


async def test_add_validates_the_selection(app, client, session_factory) -> None:
    s = await _seed(app, client, session_factory, "rediscsel")
    run_id = (await client.post(_url(s))).json()["run_id"]
    add = _url(s, f"{run_id}/add")
    assert (await client.post(add, json={"candidate_ids": [str(s["unrelated"][0])]})).status_code == 422  # not shown
    assert (await client.post(add, json={"candidate_ids": []})).status_code == 422
    too_many = [str(uuid4()) for _ in range(MAX_ADD + 1)]
    assert (await client.post(add, json={"candidate_ids": too_many})).status_code == 422


async def test_add_skips_someone_added_to_the_search_meanwhile(app, client, session_factory) -> None:
    s = await _seed(app, client, session_factory, "rediscrace")
    run_id = (await client.post(_url(s))).json()["run_id"]
    late = s["planted"][0]
    async with session_factory() as session:
        session.add(
            CandidateApplication(
                id=uuid4(), organization_id=s["org_id"], candidate_id=late, hiring_goal_id=s["target"], source="manual"
            )
        )
        await session.commit()
    body = (
        await client.post(_url(s, f"{run_id}/add"), json={"candidate_ids": [str(late), str(s["planted"][1])]})
    ).json()
    assert body["skipped"] == [{"candidate_id": str(late), "reason": "already_on_search"}]
    assert len(body["added"]) == 1


# ── No screening question for a rediscovered person ──────────────────────


@pytest.mark.parametrize("applied", [False, True], ids=["never_applied", "applied_through_invitation"])
async def test_screening_question_only_once_they_applied_themselves(app, client, session_factory, applied) -> None:
    from recruiter_ai.worker import process_candidate

    s = await _seed(app, client, session_factory, f"rediscscreen{int(applied)}")
    async with session_factory() as session:
        cand_id = s["planted"][0]
        app_row = CandidateApplication(
            id=uuid4(),
            organization_id=s["org_id"],
            candidate_id=cand_id,
            hiring_goal_id=s["target"],
            source="rediscovery",
            stage="applied",
            # `mark_applied` records the channel; no channel = added before D35, never applied.
            channel="direct" if applied else None,
        )
        session.add(app_row)
        run = TwinRun(
            id=uuid4(),
            organization_id=s["org_id"],
            application_id=app_row.id,
            status="running",
            runtime_version="v1",
            model_config_version="v1",
            prompt_version="v1",
            context_snapshot={},
            steps=[],
        )
        session.add(run)
        await session.flush()
        art = ResumeArtifact(
            id=uuid4(),
            organization_id=s["org_id"],
            candidate_id=cand_id,
            application_id=app_row.id,
            s3_key="s3://fake/x.pdf",
            content_sha256=uuid4().hex,
            mime_type="application/pdf",
            parse_status="completed",
            extracted_text="Resume text",
        )
        session.add(art)
        await session.flush()
        job = CandidateProcessingJob(
            id=uuid4(),
            organization_id=s["org_id"],
            application_id=app_row.id,
            resume_artifact_id=art.id,
            hiring_goal_id=s["target"],
            status="queued",
            current_stage="verifying",
            twin_run_id=run.id,
        )
        session.add(job)
        await session.commit()
        app_id, job_id = app_row.id, job.id

    asked: list[str] = []

    class Scenario(FakeProvider):
        async def complete_json(self, *, model, system, messages, json_schema, schema_name):
            asked.append(schema_name)
            if schema_name == "JudgeResult":
                return json.dumps(
                    {
                        "candidate_function": "Software Engineering",
                        "target_function": "Software Engineering",
                        "function_match": "known_match",
                        "function_reason": "Clear",
                        "judgments": [
                            {
                                "requirement_name": "Production ownership",
                                "state": "unknown",
                                "reason": "missing",
                                "unknowns": ["all"],
                                "contradictions": [],
                            }
                        ],
                    }
                )
            if schema_name == "SynthesizeResult":
                return json.dumps({"decision_type": "needs_investigation", "reason": "t", "next_action": "t"})
            if schema_name == "PlanScreeningResult":
                return json.dumps({"purpose": "p", "first_question": "Can you elaborate?", "reason": "r"})
            return json.dumps({})

    gateway = build_gateway(app.state.settings, {"gemini": Scenario("gemini", {})})
    ctx = {
        "session_factory": session_factory,
        "llm_gateway": gateway,
        "embedding_gateway": EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"),
        "redis": AsyncMock(),
    }
    await process_candidate(ctx, job_id)

    assert "JudgeResult" in asked, asked  # the pipeline really reached judging
    if applied:
        assert "PlanScreeningResult" in asked  # an applicant like any other
        return
    assert "PlanScreeningResult" not in asked
    async with session_factory() as session:
        assert (await session.execute(select(InvestigationCommunication))).scalars().first() is None
        items = (
            (await session.execute(select(AttentionItem).where(AttentionItem.application_id == app_id))).scalars().all()
        )
        assert any("did not apply for this one" in (i.context or {}).get("description", "") for i in items)


# ── Invitation to apply (D35) ────────────────────────────────────────────


async def _publish_page(session_factory, s: dict, *, published: bool = True) -> str:
    slug = f"backend-{secrets.token_hex(3)}"
    async with session_factory() as session:
        session.add(
            PublicJob(
                organization_id=s["org_id"], hiring_goal_id=s["target"], slug=slug, public_token=secrets.token_hex(16),
                public_title="Backend Engineer", public_description="Run services.",
                status="published" if published else "draft",
            )
        )
        await session.commit()
    return slug


async def _give_email(session_factory, candidate_id: UUID, email: str) -> None:
    from recruiter_ai.domain.candidates import email_hash, normalize_email

    async with session_factory() as session:
        cand = await session.get(Candidate, candidate_id)
        cand.email = normalize_email(email)
        cand.email_hash = email_hash(cand.email)
        await session.commit()


async def _add(client, s: dict, people: list[UUID]) -> list[str]:
    run_id = (await client.post(_url(s))).json()["run_id"]
    added = (await client.post(_url(s, f"{run_id}/add"), json={"candidate_ids": [str(p) for p in people]})).json()
    return [a["application_id"] for a in added["added"]]


async def _invite_and_send(client, session_factory, s: dict, app_ids: list[str]) -> dict[str, str]:
    """Draft, approve and send; returns {application_id: invite token}."""
    batch = (
        await client.post(f"/v1/hiring-goals/{s['target']}/invitations/drafts", json={"application_ids": app_ids})
    ).json()
    items = [
        {"message_id": d["id"], "recipient_email": d["recipient_email"], "content_hash": d["content_hash"]}
        for d in batch["drafts"]
    ]
    approved = await client.post("/v1/messages/approve", json={"items": items})
    assert approved.status_code == 200, approved.text
    tokens = {}
    for d in batch["drafts"]:
        provider = SimpleNamespace(send_email=AsyncMock())
        await message_tasks.send_candidate_message(
            {"session_factory": session_factory, "email_provider": provider}, UUID(d["id"])
        )
        text = provider.send_email.call_args.kwargs["text"]
        tokens[d["application_id"]] = re.search(r"invite=([0-9a-f]+)", text).group(1)
    return tokens


async def test_invitations_say_they_applied_before_and_need_approval(app, client, session_factory) -> None:
    s = await _seed(app, client, session_factory, "rediscinv")
    await _publish_page(session_factory, s)
    with_email, without = s["planted"][0], s["planted"][1]
    await _give_email(session_factory, with_email, "planted0@example.com")
    app_ids = await _add(client, s, [with_email, without])

    view = (await client.get(f"/v1/applications/{app_ids[0]}/invitation")).json()
    assert view["held"] and view["found_via"] == "earlier_application"
    assert "You applied to a role with us before" in view["preview"]["body"]
    assert "LinkedIn" not in view["preview"]["body"] and "you applied to" in view["preview"]["fixed_block"]

    batch = (
        await client.post(f"/v1/hiring-goals/{s['target']}/invitations/drafts", json={"application_ids": app_ids})
    ).json()
    assert [d["recipient_email"] for d in batch["drafts"]] == ["planted0@example.com"]
    assert batch["drafts"][0]["status"] == "draft" and batch["drafts"][0]["kind"] == "apply_invitation"
    assert len(batch["skipped"]) == 1 and batch["skipped"][0]["needs_email"] is True

    # A draft is never sent without approval.
    provider = SimpleNamespace(send_email=AsyncMock())
    await message_tasks.send_candidate_message(
        {"session_factory": session_factory, "email_provider": provider}, UUID(batch["drafts"][0]["id"])
    )
    provider.send_email.assert_not_called()


async def test_no_invitation_while_the_job_page_is_unpublished(app, client, session_factory) -> None:
    s = await _seed(app, client, session_factory, "rediscunpub")
    await _publish_page(session_factory, s, published=False)
    await _give_email(session_factory, s["planted"][0], "planted0@example.com")
    app_ids = await _add(client, s, [s["planted"][0]])
    batch = (
        await client.post(f"/v1/hiring-goals/{s['target']}/invitations/drafts", json={"application_ids": app_ids})
    ).json()
    assert batch["drafts"] == [] and "Publish the job first" in batch["skipped"][0]["reason"]


async def test_applying_through_the_invitation_with_the_resume_on_file(app, client, session_factory) -> None:
    from recruiter_ai.domain.models.evidence import ResumeChunk
    from recruiter_ai.twin.runtime import _stage_parsing

    s = await _seed(app, client, session_factory, "rediscapply")
    slug = await _publish_page(session_factory, s)
    chosen = s["planted"][0]
    await _give_email(session_factory, chosen, "planted0@example.com")
    [app_id] = await _add(client, s, [chosen])
    token = (await _invite_and_send(client, session_factory, s, [app_id]))[app_id]

    seen = (await client.get(f"/v1/public/jobs/{slug}/invitation/{token}")).json()
    assert seen["resume_on_file"] is True and seen["resume_file_name"] == "cv.pdf"

    form = {"name": "Planted 0", "email": "planted0@example.com", "invite": token}
    res = await client.post(f"/v1/public/jobs/{slug}/apply", data=form)
    assert res.status_code == 201, res.text
    async with session_factory() as session:
        application = await session.get(CandidateApplication, UUID(app_id))
        assert application.stage == "applied" and application.channel == "direct"
        job = (
            await session.execute(
                select(CandidateProcessingJob).where(CandidateProcessingJob.application_id == application.id)
            )
        ).scalar_one()
        job_id = job.id
        copy = await session.get(ResumeArtifact, job.resume_artifact_id)
        assert copy.extracted_text == PLANTED[0] and copy.file_name == "cv.pdf"  # the resume they sent before
    # A second click does nothing more, and the link no longer offers the old resume.
    await client.post(f"/v1/public/jobs/{slug}/apply", data=form)
    async with session_factory() as session:
        jobs = await session.scalar(
            select(func.count())
            .select_from(CandidateProcessingJob)
            .where(CandidateProcessingJob.application_id == UUID(app_id))
        )
        assert jobs == 1
    assert (await client.get(f"/v1/public/jobs/{slug}/invitation/{token}")).json()["resume_on_file"] is False

    # The carried text is read without the file (the seeded s3_key points at nothing).
    embeddings = EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake")
    assert await _stage_parsing(session_factory, None, embeddings, job_id) is True
    async with session_factory() as session:
        doc = (
            await session.execute(select(ResumeDocument).where(ResumeDocument.application_id == UUID(app_id)))
        ).scalar_one()
        assert doc.text == PLANTED[0]
        chunks = (await session.execute(select(ResumeChunk).where(ResumeChunk.document_id == doc.id))).scalars().all()
        assert chunks and all(doc.text[c.source_start : c.source_end] == c.source_text for c in chunks)


async def test_applying_through_the_invitation_with_a_newer_resume(app, client, session_factory) -> None:
    s = await _seed(app, client, session_factory, "rediscnewer")
    slug = await _publish_page(session_factory, s)
    chosen = s["planted"][0]
    await _give_email(session_factory, chosen, "planted0@example.com")
    [app_id] = await _add(client, s, [chosen])
    token = (await _invite_and_send(client, session_factory, s, [app_id]))[app_id]

    res = await client.post(
        f"/v1/public/jobs/{slug}/apply",
        data={"name": "Planted 0", "email": "planted0@example.com", "invite": token},
        files={"resume": ("new-cv.pdf", io.BytesIO(b"%PDF-1.4 newer"), "application/pdf")},
    )
    assert res.status_code == 201, res.text
    async with session_factory() as session:
        job = (
            await session.execute(
                select(CandidateProcessingJob).where(CandidateProcessingJob.application_id == UUID(app_id))
            )
        ).scalar_one()
        copy = await session.get(ResumeArtifact, job.resume_artifact_id)
        assert copy.file_name == "new-cv.pdf" and copy.extracted_text is None  # read fresh from the new file


async def test_the_resume_on_file_needs_the_invitation_link(app, client, session_factory) -> None:
    s = await _seed(app, client, session_factory, "rediscnolink")
    slug = await _publish_page(session_factory, s)
    chosen = s["planted"][0]
    await _give_email(session_factory, chosen, "planted0@example.com")
    [app_id] = await _add(client, s, [chosen])
    await _invite_and_send(client, session_factory, s, [app_id])

    # The plain job page with the same email, or a made-up token, still needs a resume.
    for extra in ({}, {"invite": "f" * 32}):
        res = await client.post(
            f"/v1/public/jobs/{slug}/apply", data={"name": "Planted 0", "email": "planted0@example.com", **extra}
        )
        assert res.status_code == 422, res.text
    assert (await client.get(f"/v1/public/jobs/{slug}/invitation/{'f' * 32}")).json() == {
        "resume_on_file": False, "resume_file_name": None, "resume_added_at": None,
    }
    async with session_factory() as session:
        assert (await session.get(CandidateApplication, UUID(app_id))).stage == "sourced"  # still waiting
