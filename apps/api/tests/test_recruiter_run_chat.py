"""The Twin chat, as a recruiter used it on 23 December 2026 (recruiter run).

Two people with the same name, several names in one request, requests to ask a
candidate something, and money questions asked "over" instead of "within".
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace as NS

import pytest

from recruiter_ai.http.deps import get_llm, get_principal
from recruiter_ai.http.principal import Principal
from recruiter_ai.llm.gateway import build_gateway
from recruiter_ai.llm.providers.fake import FakeProvider
from recruiter_ai.twin.search_room import references, routing

P = references.Candidate
PEOPLE = [
    P("o1", "Olivia Bennett", "olivia-cv.pdf"), P("o2", "Olivia Bennett", "Olivia_Bennett_2.docx"),
    P("j1", "James Okafor", "james.pdf"), P("j2", "James Okafor", "james (2).pdf"),
    P("g1", "Grace Adeyemi", "grace.pdf"), P("r1", "Ruth Goldberg", "ruth.pdf"),
]


# ── references ───────────────────────────────────────────────────────────

def test_a_full_name_two_people_share_is_asked_about_not_dropped():
    r = references.resolve("shortlist olivia bennett, grace adeyemi and ruth goldberg", PEOPLE)
    assert r.candidate_ids == ["g1", "r1"]
    [(said, matches)] = r.ambiguous
    assert said == "olivia bennett" and [m.candidate_id for m in matches] == ["o1", "o2"]


def test_people_who_share_a_name_get_different_labels():
    labels = references.labels(PEOPLE)
    assert labels["o1"] == "Olivia Bennett (olivia-cv.pdf)" and labels["o2"] == "Olivia Bennett (Olivia_Bennett_2.docx)"
    assert labels["g1"] == "Grace Adeyemi"
    same_file = references.labels([P("a", "Asha Rao", "cv.pdf"), P("b", "Asha Rao", "cv.pdf"), P("c", "Asha Rao")])
    assert len(set(same_file.values())) == 3 and all(v.startswith("Asha Rao (") for v in same_file.values())


def test_a_label_picks_that_person_and_leaves_plain_words():
    plain, chosen = references.pick("shortlist Olivia Bennett (olivia-cv.pdf), grace adeyemi and ruth goldberg", PEOPLE)
    assert plain == "shortlist Olivia Bennett, grace adeyemi and ruth goldberg" and chosen == ["o1"]
    r = references.resolve(plain, PEOPLE, chosen=chosen)
    assert r.candidate_ids == ["o1", "g1", "r1"] and not r.ambiguous


def test_the_person_whose_page_is_open_is_the_one_meant():
    r = references.resolve("shortlist olivia bennett", PEOPLE, selected_candidate_id="o2")
    assert r.candidate_ids == ["o2"] and not r.ambiguous


def test_each_choice_is_the_whole_question_again_about_that_person():
    q = "compare olivia, james and grace for me"
    r = references.resolve(q, PEOPLE, classifier_names=["olivia", "james", "grace"])
    assert [said for said, _ in r.ambiguous] == ["olivia", "james"]
    choices = references.choices(q, r.ambiguous[0], PEOPLE)
    assert choices[0] == ("Olivia Bennett (olivia-cv.pdf)", "compare Olivia Bennett (olivia-cv.pdf), james and grace for me")


# ── what the request asks for ────────────────────────────────────────────

@pytest.mark.parametrize(("q", "reason"), [
    ("shortlist olivia bennett, grace adeyemi and ruth goldberg", ""),
    ("shortlist grace, she closed the biggest deals", "she closed the biggest deals"),
    ("reject Asha Rao because the notice period is too long", "the notice period is too long"),
    ("put Asha on hold: waiting for the client", "waiting for the client"),
    ("Hold Kunal - client wants fintech first", "client wants fintech first"),
])
def test_the_reason_on_record_is_the_reason_not_the_command(q, reason):
    assert routing.decision_reason(q, ["Olivia Bennett", "Grace Adeyemi", "Ruth Goldberg", "Asha Rao", "Kunal Shah"]) == reason


@pytest.mark.parametrize(("q", "question"), [
    ("ask samuel what percent of target he hit last year", "what percent of target he hit last year"),
    ("ask arjun if he lives in bangalore and can come in 3 days", "if he lives in bangalore and can come in 3 days"),
    ("can you ask Priya Nair about her notice period?", "about her notice period"),
    ("ask her when she can start", "when she can start"),
])
def test_asking_a_candidate_something_is_read_as_that(q, question):
    assert routing.question_for_them(q) == question


@pytest.mark.parametrize("q", ["what should I ask Samuel?", "who asked for more pay?", "give me questions to ask Priya", "ask me tomorrow"])
def test_other_uses_of_ask_are_left_alone(q):
    assert routing.question_for_them(q) is None


@pytest.mark.parametrize(("q", "note"), [
    ("arjun replied: he lives in JP Nagar, notice 60 days", "he lives in JP Nagar, notice 60 days"),
    ("Priya called, she can start in March", "she can start in March"),
    ("arjun told me that he has another offer", "he has another offer"),
])
def test_what_a_candidate_said_is_offered_as_a_note(q, note):
    assert routing.reported_words(q, ["Arjun Nair", "Priya Nair"]) == note


@pytest.mark.parametrize("q", ["did arjun reply?", "has Priya called?", "Priya replied?", "who replied: anyone?"])
def test_a_question_about_a_reply_is_not_a_note(q):
    assert routing.reported_words(q, ["Arjun Nair", "Priya Nair"]) is None


# ── end to end ───────────────────────────────────────────────────────────

def _classify(intent, names=None):
    return json.dumps({"intent": intent, "candidate_names": names or [], "candidate_ids": [], "characteristic_names": [],
                       "characteristic_states": [], "filters": [], "evidence_request": False})


@pytest.fixture
async def room(app, session_factory):
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
    from recruiter_ai.domain.models.evidence import RequirementJudgment, ResumeArtifact
    from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.domain.models.twin_run import TwinRun
    from recruiter_ai.domain.models.user import User

    org_id, goal_id = uuid.uuid4(), uuid.uuid4()
    provider = FakeProvider("gemini", {})
    app.dependency_overrides[get_llm] = lambda: build_gateway(app.state.settings, {"gemini": provider})
    ids: dict[str, uuid.UUID] = {}
    async with session_factory() as s:
        user = User(id=uuid.uuid4(), email=f"r{uuid.uuid4().hex[:6]}@ex.example", password_hash="h", name="R")
        s.add_all([Organization(id=org_id, name="Org"), user])
        await s.flush()
        s.add(HiringGoal(id=goal_id, organization_id=org_id, title="Account Executive", description_raw="d",
                         created_by=user.id, status="published"))
        s.add(Role(organization_id=org_id, hiring_goal_id=goal_id, function_label="Sales"))
        req = Requirement(id=uuid.uuid4(), stable_id=uuid.uuid4(), organization_id=org_id, hiring_goal_id=goal_id,
                          version=1, name="Quota attainment", description="d", importance="must_have", type="skill",
                          source="recruiter", confirmation_state="confirmed")
        run = TwinRun(id=uuid.uuid4(), organization_id=org_id, hiring_goal_id=goal_id, status="completed",
                      runtime_version="v1", model_config_version="v1", prompt_version="v1", context_snapshot={})
        s.add_all([req, run])
        await s.flush()
        pay = {"o1": "£68k", "g1": "38 LPA", "r1": "30 LPA", "j1": "52 LPA"}
        for p in PEOPLE:
            cid, aid = uuid.uuid4(), uuid.uuid4()
            held = {"expected_ctc": {"text": pay[p.candidate_id], "source": "resume"}} if p.candidate_id in pay else {}
            s.add(Candidate(id=cid, organization_id=org_id, name=p.name, source="import", pay=held))
            await s.flush()
            s.add(CandidateApplication(id=aid, organization_id=org_id, candidate_id=cid, hiring_goal_id=goal_id,
                                       source="import", current_lane="1"))
            await s.flush()
            s.add_all([
                ResumeArtifact(organization_id=org_id, candidate_id=cid, application_id=aid, s3_key="k", content_sha256=p.candidate_id,
                               file_name=p.file_name, parse_status="parsed"),
                RequirementJudgment(organization_id=org_id, application_id=aid, twin_run_id=run.id, requirement_id=req.id,
                                    state="supported", reason="r", evidence_ids=[]),
            ])
            ids[p.candidate_id] = aid
        await s.commit()

    async def principal():
        return Principal(user_id=user.id, organization_id=org_id, email=user.email, name="R", membership_role="admin", email_verified=True)

    app.dependency_overrides[get_principal] = principal
    yield NS(goal=goal_id, provider=provider, ids=ids, client_convo=None)
    app.dependency_overrides.clear()


async def _ask(client, room, content, *responses, selected=None):
    room.provider.responses = list(responses)
    body = {"content": content}
    if room.client_convo:
        body["conversation_id"] = room.client_convo
    if selected:
        body["selected_candidate_id"] = str(selected)
    r = await client.post(f"/v1/hiring-goals/{room.goal}/search-room/twin/chat", json=body)
    assert r.status_code == 200, r.text
    room.client_convo = r.json()["conversation_id"]
    return r.json()["message"]


def _block(msg, kind):
    return [b for b in msg["blocks"] if b["type"] == kind]


async def test_shortlisting_three_asks_which_olivia_then_prepares_all_three(client, room):
    names = ["olivia bennett", "grace adeyemi", "ruth goldberg"]
    msg = await _ask(client, room, "shortlist olivia bennett, grace adeyemi and ruth goldberg", _classify("action_update_stage", names))
    [ask] = _block(msg, "clarification")
    assert not _block(msg, "action_confirmation")
    assert "2 people here are called Olivia Bennett" in ask["message"]
    assert sorted(ask["suggestions"]) == ["Olivia Bennett (Olivia_Bennett_2.docx)", "Olivia Bennett (olivia-cv.pdf)"]

    # Typing the choice does the same as pressing it.
    msg = await _ask(client, room, "olivia bennett (olivia-cv.pdf)", _classify("action_update_stage", names))
    cards = _block(msg, "action_confirmation")
    assert [c["application_id"] for c in cards] == [str(room.ids[k]) for k in ("o1", "g1", "r1")]
    assert all(c["action_payload"]["action"] == "advance" and not c["action_payload"]["reason"] for c in cards)


@pytest.mark.parametrize("q, starts", [
    ("is grace adeyemi over the budget of 35 LPA?", "Above 35 LPA:\n• Grace Adeyemi: expected pay 38 LPA"),
    ("is ruth over the budget of 35 LPA?", "Within 35 LPA (expected pay):\n• Ruth Goldberg: expected pay 30 LPA"),
])
async def test_a_budget_question_about_one_person_is_answered_about_them(client, room, q, starts):
    msg = await _ask(client, room, q, _classify("candidate_search", ["grace adeyemi" if "grace" in q else "ruth"]))
    text = "\n".join(b.get("content") or "" for b in msg["blocks"])
    assert text.startswith(starts) and "no one" not in text.lower()


@pytest.mark.parametrize("q", ["undo that", "undo grace's hold", "take that back", "revert the decision on grace adeyemi"])
async def test_asked_to_undo_it_says_where_undo_is(client, room, q):
    """Recruiter run 2026-12-24: "undo that" was answered with three new decisions to choose from."""
    msg = await _ask(client, room, q, _classify("action_update_stage", ["grace adeyemi"]))
    assert not _block(msg, "clarification") and not _block(msg, "action_confirmation")
    text = " ".join(b.get("content") or "" for b in msg["blocks"])
    assert text.startswith("I don't undo decisions from here. Open Grace Adeyemi's page: Undo is beside your decision for 72 hours.")


async def test_a_decision_to_choose_uses_the_words_on_the_buttons(client, room):
    msg = await _ask(client, room, "update grace adeyemi", _classify("action_update_stage", ["grace adeyemi"]))
    assert _block(msg, "clarification")[0]["suggestions"] == ["Shortlist Grace Adeyemi", "Put Grace Adeyemi on hold", "Not progressing: Grace Adeyemi"]


async def test_an_entry_closed_as_a_duplicate_is_not_offered_as_a_choice(client, room, session_factory):
    """Recruiter run 2026-12-24: one Nandita was closed as the other's duplicate, and the Twin still asked which one."""
    from sqlalchemy import select, update

    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication

    async with session_factory() as s:
        both = select(CandidateApplication.candidate_id).where(CandidateApplication.id.in_([room.ids["o1"], room.ids["o2"]]))
        await s.execute(update(Candidate).where(Candidate.id.in_(both)).values(email="olivia@example.com"))
        await s.commit()
    res = await client.post(f"/v1/applications/{room.ids['o2']}/decisions", json={"action": "reject", "reason": "Duplicate entry"})
    assert res.status_code == 201, res.text
    msg = await _ask(client, room, "shortlist olivia bennett", _classify("action_update_stage", ["olivia bennett"]))
    assert not _block(msg, "clarification")
    assert [c["application_id"] for c in _block(msg, "action_confirmation")] == [str(room.ids["o1"])]


async def test_comparing_three_never_loses_one(client, room):
    msg = await _ask(client, room, "compare grace adeyemi and james okafor", _classify("candidate_comparison"))
    [ask] = _block(msg, "clarification")
    assert "James Okafor" in ask["message"]
    pressed = ask["sends"][0]
    assert pressed.startswith("compare grace adeyemi and James Okafor (")
    msg = await _ask(client, room, pressed, json.dumps({"text": "t", "key_insight": None}))
    assert [c["name"] for c in _block(msg, "comparison_table")[0]["columns"]] == ["Grace Adeyemi", "James Okafor"]


async def test_asking_someone_a_question_points_to_where_it_can_be_sent(client, room):
    msg = await _ask(client, room, "ask ruth what percent of target she hit last year", _classify("interview_questions", ["ruth"]))
    text = " ".join(b.get("content") or b.get("message") or "" for b in msg["blocks"])
    assert "Ruth Goldberg" in text and "what percent of target she hit last year" in text
    assert "Write an email" in text


async def test_over_a_figure_lists_people_above_it(client, room):
    msg = await _ask(client, room, "who is over 35 lakhs?")
    text = "\n".join(b.get("content") or "" for b in msg["blocks"])
    first = text.split("\n")[0]
    assert "Above 35 lakhs" in first
    above = text.split("Not stated")[0]
    assert "Grace Adeyemi" in above and "James Okafor" in above
    # People who said nothing are counted together, not listed one by one.
    assert text.count("not stated") <= 2


async def test_what_a_candidate_told_me_is_offered_as_a_note(client, room):
    msg = await _ask(client, room, "ruth replied: she can start in 30 days", _classify("clarification", ["ruth"]))
    [card] = _block(msg, "action_confirmation")
    assert card["action_type"] == "add_note" and card["action_payload"] == {"note": "she can start in 30 days"}


async def test_over_a_figure_nobody_stated_says_so_the_right_way_round(client, room):
    msg = await _ask(client, room, "who is over 90 lakhs?")
    text = "\n".join(b.get("content") or "" for b in msg["blocks"])
    assert text.startswith("No one has stated more than 90 lakhs.")


async def test_names_to_pitch_get_a_line_each(client, room):
    msg = await _ask(client, room, "give me 3 names to pitch and one line why each", _classify("search_question"))
    text = "\n".join(b.get("content") or "" for b in msg["blocks"])
    assert msg["intent"] == "candidate_search"
    assert all(f"\n{n}. " in text for n in (1, 2, 3)) and "\n4. " not in text


@pytest.mark.parametrize("q", [
    "What's the salary range for this role?", "ctc kya hai is role ka", "What's the notice period we can accept?",
    "what does this job pay, salary wise?", "remind me of the compensation for the position"])
def test_what_the_role_pays_is_not_read_from_candidates(q):
    """Found by the chat evaluation: each of these listed what every candidate earns."""
    from recruiter_ai.twin.search_room import journey

    found = journey.match(q)
    assert found is None or found.kind != "pay"


@pytest.mark.parametrize("q", [
    "who has a salary above the budget for this role?", "expected ctc of everyone on this role", "what salary does Asha expect for this role?",
    "whose notice period fits this role?", "salaries of the people in this role", "what is her current ctc?", "notice periods for this role's shortlist"])
def test_what_candidates_earn_still_is(q):
    from recruiter_ai.twin.search_room import journey

    assert journey.match(q).kind == "pay"


@pytest.mark.parametrize("said", ["yes", "Yes please.", "ok go ahead", "confirm", "do it"])
async def test_yes_typed_to_a_card_points_to_its_confirm_button(client, room, said):
    """The card asks for confirmation, so "yes" is a natural answer. Only the click records it."""
    await _ask(client, room, "put grace adeyemi on hold", _classify("action_update_stage", ["grace adeyemi"]))
    msg = await _ask(client, room, said, _classify("clarification"))
    [text] = _block(msg, "text")
    assert text["content"] == "Press Confirm on the card above to put Grace Adeyemi on hold. Nothing has changed yet."
    assert not _block(msg, "clarification") and not _block(msg, "action_confirmation")


async def test_no_typed_to_a_card_says_nothing_changed(client, room):
    await _ask(client, room, "shortlist grace adeyemi", _classify("action_update_stage", ["grace adeyemi"]))
    msg = await _ask(client, room, "no, leave it", _classify("clarification"))
    [text] = _block(msg, "text")
    assert text["content"] == "Nothing has changed for Grace Adeyemi."


async def test_yes_with_no_card_waiting_is_not_about_a_card(client, room):
    msg = await _ask(client, room, "yes", _classify("clarification"))
    assert "Press Confirm" not in str(msg["blocks"])


# ── who of my shortlist can join first (fourth live run, 24 December) ─────

async def _say(client, room, question):
    msg = await _ask(client, room, question, _classify("search_question"))
    return "\n".join(b.get("content") or "" for b in msg["blocks"])


async def _decide(client, room, who, action):
    res = await client.post(f"/v1/applications/{room.ids[who]}/decisions", json={"action": action, "reason": "for the test"})
    assert res.status_code == 201, res.text


async def _notice(session_factory, room, **days):
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication

    async with session_factory() as s:
        for who, words in days.items():
            person = await s.get(Candidate, (await s.get(CandidateApplication, room.ids[who])).candidate_id)
            person.pay = {**person.pay, "notice_period": {"text": words, "source": "resume"}}
        await s.commit()


async def test_who_of_my_shortlist_can_join_first_and_is_anyone_over(client, room, session_factory):
    """It listed all 13 people, turned down ones too, and never said who was over."""
    await _notice(session_factory, room, g1="60 days", r1="15 days")
    for who in ("g1", "r1", "o1"):
        await _decide(client, room, who, "advance")
    said = await _say(client, room, "client needs someone in feb. who of my shortlist can join first and is anyone over 35 lakhs?")
    assert "James" not in said
    assert said.startswith("Soonest first, by the notice period stated:\n• Ruth Goldberg: 15 days\n• Grace Adeyemi: 60 days")
    assert "Notice period not stated: Olivia Bennett." in said
    assert "Above 35 lakhs:\n• Grace Adeyemi: expected pay 38 LPA" in said


async def test_people_i_turned_down_are_left_out_and_it_says_so(client, room, session_factory):
    await _notice(session_factory, room, g1="60 days", r1="15 days")
    await _decide(client, room, "g1", "reject")
    said = await _say(client, room, "who can join soonest?")
    assert "Grace" not in said and "I left out 1 person you marked not progressing." in said
    assert "Grace" in await _say(client, room, "expected ctc of everyone on this role")


async def test_an_empty_shortlist_is_said(client, room):
    assert await _say(client, room, "notice periods for my shortlist") == "You haven't shortlisted anyone on this role yet."


async def test_nobody_has_said_when_they_can_join(client, room):
    said = await _say(client, room, "who can join soonest?")
    assert said.startswith("Nobody has stated a notice period yet.")
