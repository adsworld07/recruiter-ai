"""Questions across the pool, routing, and comparisons (chat audit 0.2–0.4).

Before: "Who has Python experience?" ranked everyone; "How many have Python?"
gave the pool totals; questions the router missed went to a planner that let
the model name candidates from a sample of resume chunks; "devs" was routed
as a comparison ("vs") and "Does Priya have a LinkedIn?" to a sourcing plan;
"compare priya and rahul" silently compared two other people.
"""

from __future__ import annotations

import json
import uuid

import pytest

from recruiter_ai.http.deps import get_llm, get_principal
from recruiter_ai.http.principal import Principal
from recruiter_ai.llm.gateway import build_gateway
from recruiter_ai.llm.providers.fake import FakeProvider
from recruiter_ai.twin.search_room import criteria
from recruiter_ai.twin.search_room.classifier import QueryIntent, _keyword_classify


def _classify(intent, names=None, chars=None):
    return json.dumps({
        "intent": intent, "candidate_names": names or [], "candidate_ids": [], "characteristic_names": chars or [],
        "characteristic_states": {}, "filters": [], "evidence_request": False,
    })


class Recorder(FakeProvider):
    def __init__(self) -> None:
        super().__init__("gemini", {})
        self.by_schema: dict[str, str] = {}
        self.calls: list[str] = []

    async def complete_json(self, *, model, system, messages, json_schema, schema_name):
        self.calls.append(schema_name)
        return self.by_schema[schema_name]


# name, lane, {requirement: state}, resume text (None: no readable resume)
PEOPLE = [
    ("Priya Sampleton", "1", {"Python": "supported", "PostgreSQL": "supported"},
     "Senior engineer.\nBuilt Python services on PostgreSQL.\nRust side projects (CLI tools).\n"),
    ("Rahul Verma", "2", {"Python": "partially_supported", "PostgreSQL": "unknown"},
     "Wrote Python scripts for data cleanup.\nShipped a Rust ingestion daemon.\n"),
    ("Meera Iyer", "3", {"Python": "contradicted", "PostgreSQL": "supported"},
     "Java developer on Google Cloud.\nNo Python in production.\n"),
    ("Arjun Mockley", None, {}, None),
]


@pytest.fixture
async def room(app, session_factory):
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
    from recruiter_ai.domain.models.evidence import RequirementJudgment, ResumeArtifact
    from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.domain.models.twin_run import TwinRun
    from recruiter_ai.domain.models.user import User

    org_id, goal_id = uuid.uuid4(), uuid.uuid4()
    provider = Recorder()
    app.dependency_overrides[get_llm] = lambda: build_gateway(app.state.settings, {"gemini": provider})
    async with session_factory() as s:
        user = User(id=uuid.uuid4(), email=f"r{uuid.uuid4().hex[:6]}@ex.example", password_hash="h", name="R")
        s.add_all([Organization(id=org_id, name="Org"), user])
        await s.flush()
        s.add(HiringGoal(id=goal_id, organization_id=org_id, title="Backend Engineer", description_raw="d",
                         created_by=user.id, status="published"))
        s.add(Role(organization_id=org_id, hiring_goal_id=goal_id, function_label="Software Engineering"))
        reqs = {}
        for name, importance in (("Python", "must_have"), ("PostgreSQL", "must_have"), ("Kubernetes", "preferred")):
            reqs[name] = Requirement(
                id=uuid.uuid4(), stable_id=uuid.uuid4(), organization_id=org_id, hiring_goal_id=goal_id, version=1,
                name=name, description=name, importance=importance, type="skill", source="recruiter",
                confirmation_state="confirmed",
            )
        run = TwinRun(id=uuid.uuid4(), organization_id=org_id, hiring_goal_id=goal_id, status="completed",
                      runtime_version="v1", model_config_version="v1", prompt_version="v1", context_snapshot={})
        s.add_all([*reqs.values(), run])
        await s.flush()
        for name, lane, states, resume in PEOPLE:
            cid, aid = uuid.uuid4(), uuid.uuid4()
            s.add(Candidate(id=cid, organization_id=org_id, name=name, source="import"))
            await s.flush()
            s.add(CandidateApplication(id=aid, organization_id=org_id, candidate_id=cid, hiring_goal_id=goal_id,
                                       source="import", current_lane=lane))
            await s.flush()
            for req_name, state in states.items():
                s.add(RequirementJudgment(organization_id=org_id, application_id=aid, twin_run_id=run.id,
                                          requirement_id=reqs[req_name].id, state=state, reason="r", evidence_ids=[]))
            if resume:
                s.add(ResumeArtifact(organization_id=org_id, candidate_id=cid, application_id=aid, s3_key="k",
                                     content_sha256="x", parse_status="parsed", extracted_text=resume))
        await s.commit()

    async def principal():
        return Principal(user_id=user.id, organization_id=org_id, email=user.email, name="R",
                         membership_role="admin", email_verified=True)

    app.dependency_overrides[get_principal] = principal
    yield goal_id, provider
    app.dependency_overrides.clear()


async def _ask(client, goal_id, content):
    r = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat", json={"content": content})
    assert r.status_code == 200, r.text
    msg = r.json()["message"]
    text = "\n".join(b.get("content") or b.get("message") or "" for b in msg["blocks"])
    return msg, text


# ── 0.2: who has X, from the record ──────────────────────────────────────

@pytest.mark.asyncio
async def test_who_has_a_requirement_is_answered_from_the_judgments(client, room):
    goal_id, provider = room
    msg, text = await _ask(client, goal_id, "Who has Python experience?")
    assert provider.calls == []  # no model reads, names or ranks anyone
    assert "Python is a must-have for this role. Across all 4 candidates:" in text
    assert "- Shown: 1: Priya Sampleton" in text
    assert "- Partly shown: 1: Rahul Verma" in text
    assert "- Judged absent or contradicted: 1: Meera Iyer" in text
    assert "- Not read yet: 1" in text
    cards = next(b for b in msg["blocks"] if b["type"] == "candidate_list")["candidates"]
    assert [c["name"] for c in cards] == ["Priya Sampleton", "Rahul Verma"]


@pytest.mark.asyncio
async def test_asked_who_is_missing_it_the_cards_are_those_people(client, room):
    msg, text = await _ask(client, room[0], "Who is missing Python?")
    assert "- Judged absent or contradicted: 1: Meera Iyer" in text
    cards = next(b for b in msg["blocks"] if b["type"] == "candidate_list")["candidates"]
    assert [c["name"] for c in cards] == ["Meera Iyer", "Rahul Verma"]


@pytest.mark.asyncio
async def test_how_many_counts_only_shown(client, room):
    goal_id, _ = room
    _, text = await _ask(client, goal_id, "How many candidates have Python?")
    assert text.startswith("1 of 4 shows Python in their resume.")
    _, text = await _ask(client, goal_id, "how many have postgres")
    assert text.startswith("2 of 4 show PostgreSQL in their resume.")


@pytest.mark.asyncio
async def test_a_skill_that_is_not_a_requirement_is_quoted_never_judged(client, room):
    goal_id, provider = room
    _, text = await _ask(client, goal_id, "Who knows Rust?")
    assert provider.calls == []
    assert "isn't one of this role's requirements, so no one was judged on it" in text
    assert '- Priya Sampleton: "Rust side projects (CLI tools)."' in text
    assert '- Rahul Verma: "Shipped a Rust ingestion daemon."' in text
    assert "Meera" not in text
    assert "1 candidate has no readable resume." in text


@pytest.mark.asyncio
async def test_go_never_matches_google(client, room):
    goal_id, _ = room
    _, text = await _ask(client, goal_id, "Who has Go experience?")
    assert "None of the 3 resumes I can read mention it" in text


@pytest.mark.asyncio
async def test_a_years_qualifier_is_named_not_silently_dropped(client, room):
    goal_id, _ = room
    _, text = await _ask(client, goal_id, "Candidates with 5+ years of Python")
    assert "I can't filter by years from here" in text


@pytest.mark.asyncio
async def test_the_classifiers_subject_is_answered_from_the_record_too(client, room):
    goal_id, provider = room
    provider.by_schema = {"ClassificationResult": _classify("candidate_search", chars=["PostgreSQL experience"])}
    _, text = await _ask(client, goal_id, "Show me people good on databases like PostgreSQL")
    assert "- Shown: 2: Priya Sampleton, Meera Iyer" in text


# ── 0.3: whole-word routing ──────────────────────────────────────────────

@pytest.mark.parametrize(
    ("query", "not_expected"),
    [
        ("Who are the senior devs?", QueryIntent.CANDIDATE_COMPARISON),
        ("Does Priya have a LinkedIn?", QueryIntent.EXTERNAL_SOURCING),
        ("What is the source for that?", QueryIntent.EXTERNAL_SOURCING),
        ("How does Priya look for this role?", QueryIntent.CANDIDATE_COMPARISON),
        ("Is Rahul totally qualified?", QueryIntent.STATISTICAL_QUERY),
        ("Any accountants in the pool?", QueryIntent.STATISTICAL_QUERY),
        ("Show me the top candidates", QueryIntent.EVIDENCE_QUERY),
    ],
)
def test_substrings_no_longer_misroute(query, not_expected) -> None:
    assert _keyword_classify(query) != not_expected


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("Find more candidates on LinkedIn", QueryIntent.EXTERNAL_SOURCING),
        ("sourcing status", QueryIntent.EXTERNAL_SOURCING),
        ("Alice vs. Bob", QueryIntent.CANDIDATE_COMPARISON),
        ("How many candidates applied?", QueryIntent.STATISTICAL_QUERY),
    ],
)
def test_real_phrases_still_route(query, expected) -> None:
    assert _keyword_classify(query) == expected


@pytest.mark.parametrize(
    ("query", "subject"),
    [
        ("Who has Python experience?", "python"),
        ("Which candidates have worked with Kubernetes?", "kubernetes"),
        ("Anyone with a startup background?", "startup"),
        ("Who knows C++?", "c++"),
        ("Who are the strongest candidates?", None),
        ("Who has been contacted?", None),
        ("Does Priya know Python?", None),
    ],
)
def test_reading_the_subject(query, subject) -> None:
    pq = criteria.read(query)
    assert (pq.subject if pq else None) == subject


# ── 0.4: comparisons never substitute people ─────────────────────────────

@pytest.mark.asyncio
async def test_lower_case_names_are_compared_not_replaced(client, room):
    goal_id, provider = room
    provider.by_schema = {
        "ClassificationResult": _classify("candidate_comparison", names=["priya", "rahul"]),
        "LLMSynthesisResult": json.dumps({"text": "", "key_insight": None}),
    }
    msg, _ = await _ask(client, goal_id, "compare priya and rahul")
    table = next(b for b in msg["blocks"] if b["type"] == "comparison_table")
    assert {c["name"] for c in table["columns"]} == {"Priya Sampleton", "Rahul Verma"}


@pytest.mark.asyncio
async def test_unknown_names_get_a_question_not_other_people(client, room):
    goal_id, provider = room
    provider.by_schema = {"ClassificationResult": _classify("candidate_comparison", names=["sanjay", "vikram"])}
    msg, text = await _ask(client, goal_id, "compare sanjay and vikram")
    assert msg["intent"] == "clarification"
    assert not any(b["type"] == "comparison_table" for b in msg["blocks"])
    assert "couldn't match the names" in text


@pytest.mark.asyncio
async def test_one_resolved_name_asks_who_to_compare_with(client, room):
    goal_id, _ = room
    msg, text = await _ask(client, goal_id, "Compare Meera Iyer")
    assert msg["intent"] == "clarification"
    assert "Who should I compare Meera Iyer with?" in text


@pytest.mark.asyncio
async def test_asking_for_the_strongest_two_says_so(client, room):
    goal_id, provider = room
    provider.by_schema = {"LLMSynthesisResult": json.dumps({"text": "", "key_insight": None})}
    msg, text = await _ask(client, goal_id, "Compare my top candidates")
    assert text.startswith("Comparing your two strongest candidates:")
    table = next(b for b in msg["blocks"] if b["type"] == "comparison_table")
    assert [c["name"] for c in table["columns"]] == ["Priya Sampleton", "Rahul Verma"]


# ── 0.5: counts in the product's terms ───────────────────────────────────

@pytest.mark.asyncio
async def test_counts_use_lanes_not_pipeline_stages(client, room):
    goal_id, _ = room
    _, text = await _ask(client, goal_id, "How many candidates are shortlisted?")
    assert text.startswith("1 of 4 is a strong match (this includes anyone you shortlisted yourself).")
    assert "- needs a question answered: 1" in text
    assert "- not a match: 1" in text
    assert "- not read yet: 1" in text
    for stage_word in ("Processing Evidence", "Ready For Shortlisting", "Applied"):
        assert stage_word not in text


@pytest.mark.asyncio
async def test_the_classifier_context_sees_real_lane_counts(room, session_factory):
    from recruiter_ai.domain.repositories import TenantRepository
    from recruiter_ai.domain.models.hiring import HiringGoal
    from recruiter_ai.twin.search_room.context import build_search_room_context

    goal_id, _ = room
    async with session_factory() as s:
        goal = await s.get(HiringGoal, goal_id)
        ctx = await build_search_room_context(TenantRepository(s, goal.organization_id), goal_id)
    pool = ctx.candidate_pool
    assert (pool.promising, pool.needs_review, pool.not_a_match, pool.processing) == (1, 1, 1, 1)
