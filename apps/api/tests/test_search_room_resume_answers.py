"""Questions about one resume in the Search Room (chat audit 0.1, 2026-12-13).

Before: the chat sent resume chunks to the model unmasked (protected details,
name and email included), chose them by top-k search across every resume the
person ever uploaded, and showed the model's "quotes" and conclusion without
checking either. Now the model reads this application's whole resume, masked
like the judging pipeline's copy; every quote is checked against the stored
text, and the conclusion is shown only when it does not overstate the record.
"""

from __future__ import annotations

import json
import uuid

import pytest

from recruiter_ai.http.deps import get_llm, get_principal
from recruiter_ai.http.principal import Principal
from recruiter_ai.llm.gateway import build_gateway
from recruiter_ai.llm.providers.fake import FakeProvider

RESUME = (
    "Ruby Sharma\n"
    "ruby.sharma@example.com | +91 98765 43210\n"
    "Date of Birth: 01/01/1990 | Religion: Hindu | Marital Status: Married\n"
    "Experience\n"
    "Built Ruby on Rails services at Acme for 4 years.\n"
    "Migrated billing to PostgreSQL 14.\n"
)


def _classify(intent, names=None):
    return json.dumps({
        "intent": intent, "candidate_names": names or [], "candidate_ids": [], "characteristic_names": [],
        "characteristic_states": {}, "filters": [], "evidence_request": False,
    })


def _rag(spans, conclusion):
    return json.dumps({
        "spans": [{"verbatim_text": s, "relevance_explanation": "", "supports_query": True} for s in spans],
        "conclusion": conclusion,
    })


class Recorder(FakeProvider):
    """Answers by schema and keeps every prompt the model was sent."""

    def __init__(self) -> None:
        super().__init__("gemini", {})
        self.by_schema: dict[str, str] = {}
        self.calls: list[tuple[str, str, list[dict[str, str]]]] = []

    async def complete_json(self, *, model, system, messages, json_schema, schema_name):
        self.calls.append((schema_name, system, messages))
        return self.by_schema[schema_name]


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
        req = Requirement(id=uuid.uuid4(), stable_id=uuid.uuid4(), organization_id=org_id, hiring_goal_id=goal_id,
                          version=1, name="Python", description="Python", importance="must_have", type="skill",
                          source="recruiter", confirmation_state="confirmed")
        run = TwinRun(id=uuid.uuid4(), organization_id=org_id, hiring_goal_id=goal_id, status="completed",
                      runtime_version="v1", model_config_version="v1", prompt_version="v1", context_snapshot={})
        s.add_all([req, run])
        await s.flush()
        ids = {}
        for name, resume in (("Ruby Sharma", RESUME), ("Arjun Mehta", None)):
            cid, aid = uuid.uuid4(), uuid.uuid4()
            s.add(Candidate(id=cid, organization_id=org_id, name=name, source="import"))
            await s.flush()
            s.add(CandidateApplication(id=aid, organization_id=org_id, candidate_id=cid, hiring_goal_id=goal_id,
                                       source="import", current_lane="2"))
            await s.flush()
            s.add(RequirementJudgment(organization_id=org_id, application_id=aid, twin_run_id=run.id,
                                      requirement_id=req.id, state="unknown", reason="r", evidence_ids=[]))
            if resume:
                s.add(ResumeArtifact(organization_id=org_id, candidate_id=cid, application_id=aid, s3_key="k",
                                     content_sha256="x", parse_status="parsed", extracted_text=resume))
            ids[name] = aid
        await s.commit()

    async def principal():
        return Principal(user_id=user.id, organization_id=org_id, email=user.email, name="R",
                         membership_role="admin", email_verified=True)

    app.dependency_overrides[get_principal] = principal
    yield goal_id, provider, ids
    app.dependency_overrides.clear()


async def _ask(client, goal_id, content):
    r = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat", json={"content": content})
    assert r.status_code == 200, r.text
    msg = r.json()["message"]
    rag = next((b for b in msg["blocks"] if b["type"] == "rag_answer"), None)
    return msg, rag


@pytest.mark.asyncio
async def test_the_model_reads_a_masked_resume_after_the_question(client, room):
    goal_id, provider, _ = room
    provider.by_schema = {
        "ClassificationResult": _classify("ad_hoc_candidate_query", ["Ruby Sharma"]),
        "DynamicRagResult": _rag(["Built Ruby on Rails services at Acme for 4 years."], "Yes, four years of Rails."),
    }
    await _ask(client, goal_id, "Has Ruby Sharma used Rails in production?")
    _, system, messages = next(c for c in provider.calls if c[0] == "DynamicRagResult")
    sent = system + "\n".join(m["content"] for m in messages)
    for leaked in ("1990", "Hindu", "Married", "ruby.sharma@example.com", "Ruby Sharma"):
        assert leaked not in sent, leaked
    assert "Ruby on Rails" in sent  # a skill that shares a name part survives (fair-v2)
    assert sent.index("Has [Candidate] used Rails in production?") < sent.index("Migrated billing")


@pytest.mark.asyncio
async def test_a_quote_that_is_not_in_the_resume_is_never_shown(client, room):
    goal_id, provider, _ = room
    provider.by_schema = {
        "ClassificationResult": _classify("ad_hoc_candidate_query", ["Ruby Sharma"]),
        "DynamicRagResult": _rag(
            ["Led a team of 12 engineers.", "Migrated   billing to PostgreSQL 14."],
            "Ruby migrated billing to PostgreSQL.",
        ),
    }
    _, rag = await _ask(client, goal_id, "Has Ruby Sharma worked with PostgreSQL?")
    assert rag["spans"] == ["Migrated   billing to PostgreSQL 14."]
    assert rag["conclusion"] == "Ruby migrated billing to PostgreSQL."


@pytest.mark.asyncio
async def test_with_no_verified_quote_the_twin_never_says_the_candidate_lacks_it(client, room):
    goal_id, provider, _ = room
    provider.by_schema = {
        "ClassificationResult": _classify("ad_hoc_candidate_query", ["Ruby Sharma"]),
        "DynamicRagResult": _rag(["Managed Kubernetes clusters."], "Ruby has no Kubernetes experience."),
    }
    _, rag = await _ask(client, goal_id, "Does Ruby Sharma know Kubernetes?")
    assert rag["spans"] == []
    assert "no Kubernetes experience" not in rag["conclusion"]
    assert "couldn't find anything in Ruby Sharma's resume" in rag["conclusion"]


@pytest.mark.asyncio
async def test_a_conclusion_that_overstates_the_evaluation_is_replaced(client, room):
    goal_id, provider, _ = room
    provider.by_schema = {
        "ClassificationResult": _classify("ad_hoc_candidate_query", ["Ruby Sharma"]),
        # Python is "not established" for Ruby, so calling it missing overstates the record.
        "DynamicRagResult": _rag(["Built Ruby on Rails services at Acme for 4 years."],
                                 "Ruby works in Rails but lacks Python, a red flag."),
    }
    _, rag = await _ask(client, goal_id, "What does Ruby Sharma build with?")
    assert "red flag" not in rag["conclusion"]
    assert rag["conclusion"] == "Here is what Ruby Sharma's resume says about this."
    assert rag["spans"] == ["Built Ruby on Rails services at Acme for 4 years."]


@pytest.mark.asyncio
async def test_no_readable_resume_is_said_plainly(client, room):
    goal_id, provider, _ = room
    provider.by_schema = {"ClassificationResult": _classify("ad_hoc_candidate_query", ["Arjun Mehta"])}
    msg, rag = await _ask(client, goal_id, "Does Arjun Mehta know Go?")
    assert rag is None
    assert "don't have a readable resume for Arjun Mehta" in msg["content"]
    assert not any(c[0] == "DynamicRagResult" for c in provider.calls)


# ── D72 (fair-v3): a recruiter asking for the phone number ────────────────

PHONE_QUESTIONS = [
    "What is Ruby Sharma's phone number?",
    "Ruby Sharma mobile number",
    "Give me Ruby Sharma's contact number",
    "whatsapp number for Ruby Sharma",
    "Ruby Sharma phone no",
    "What's Ruby Sharma's phone?",
    "How do I call Ruby Sharma?",
    "What's Ruby Sharma's number?",
    "How can I reach Ruby Sharma?",
    "Ruby Sharma's mobile",
]


@pytest.mark.asyncio
@pytest.mark.parametrize("question", PHONE_QUESTIONS)
async def test_asked_for_a_phone_number_the_twin_points_to_where_it_is_shown(client, room, question):
    """The judge and the chat model never see the number, so the Twin must
    neither invent one nor say there is none: it says where the recruiter
    can see it, as it does for every contact detail."""
    goal_id, provider, _ = room
    provider.by_schema = {
        "ClassificationResult": _classify("ad_hoc_candidate_query", ["Ruby Sharma"]),
        # If a question ever reached the resume model, this is what a model
        # reading "[phone]" would plausibly say. It must never be shown.
        "DynamicRagResult": _rag([], "The resume does not mention a phone number."),
    }
    msg, rag = await _ask(client, goal_id, question)
    text = " ".join(b.get("content") or "" for b in msg["blocks"]) + json.dumps(rag or {})
    assert "candidate page" in text, text
    for wrong in ("98765", "43210", "[phone]", "does not mention", "couldn't find", "no phone", "doesn't have"):
        assert wrong not in text, (wrong, text)
    assert not any(c[0] == "DynamicRagResult" for c in provider.calls)


@pytest.mark.parametrize("question", PHONE_QUESTIONS)
def test_every_phone_question_is_read_as_a_contact_question(question):
    from recruiter_ai.twin.search_room import routing

    assert routing.asks_for_contact_details(question)


@pytest.mark.parametrize("question", [
    "Has Ruby Sharma done mobile development?",
    "Has Ruby Sharma built phone apps?",
    "What is Ruby Sharma's number of years in Python?",
    "Ruby Sharma's mobile engineering experience",
    "contact Ruby Sharma",
    "Did Ruby Sharma work on call center software?",
    "How do I rank Ruby Sharma against the others?",
])
def test_a_question_about_work_is_not_a_contact_question(question):
    from recruiter_ai.twin.search_room import routing

    assert not routing.asks_for_contact_details(question)
