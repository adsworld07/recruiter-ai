"""B-01: for every candidate, where they are, who it waits on and what is next.
One pure rule, so Home, the role page, the digest and the Twin cannot disagree."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from recruiter_ai.domain.next_step import Attention, Facts, InterviewFacts, MessageFacts, Step, in_turn, loose_ends, next_step

NOW = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)  # a Wednesday


def ago(**kw):
    return NOW - timedelta(**kw)


def interview(**kw) -> InterviewFacts:
    base = dict(id="i1", status="confirmed", interview_type="Technical", interviewer="Dev", interviewer_email="dev@example.com",
                start=ago(days=1), end=ago(days=1) + timedelta(minutes=45), when="Tue 15 Dec", last_slot=ago(days=1),
                candidate_note=None, invitation="sent", invitation_at=ago(days=3), created_at=ago(days=4), feedback_in=False)
    return InterviewFacts(**{**base, **kw})


def facts(**kw) -> Facts:
    return Facts(**{**dict(now=NOW, created_at=ago(days=5), has_resume=True), **kw})


FUTURE = dict(start=NOW + timedelta(days=2), end=NOW + timedelta(days=2, minutes=45), when="Fri 18 Dec")
PROPOSED = dict(status="proposed", start=None, end=None, when=None, last_slot=NOW + timedelta(days=2))

CASES = [
    # (what, facts, phase, who, kind)
    ("just arrived", facts(reading=True), "new", "twin", "reading"),
    ("recommended and undecided", facts(twin_lane="1"), "new", "you", "decide"),
    ("twin is unsure", facts(twin_lane="4"), "new", "you", "decide"),
    ("twin holds, undecided", facts(twin_lane="5"), "new", "you", "decide"),
    ("twin says no: never urgent, never automatic", facts(twin_lane="3"), "new", "nobody", "confirm_no"),
    ("question waiting for approval", facts(twin_lane="2", attention=Attention("screening_approval", None, ago(hours=1))), "new", "you", "screening_approval"),
    ("question sent", facts(twin_lane="2", awaiting_answer=True), "new", "candidate", "answer_question"),
    ("unclear and nothing under way", facts(twin_lane="2"), "new", "you", "decide"),
    ("could not be read", facts(read_failed=True), "new", "you", "read_failed"),
    ("nothing to read", facts(has_resume=False), "new", "you", "add_resume"),
    ("shortlisted, nothing arranged", facts(action="advance", action_at=ago(days=2), twin_lane="1"), "shortlisted", "you", "schedule"),
    ("invitation drafted", facts(action="advance", interviews=[interview(**{**PROPOSED, "status": "draft"}, invitation="draft")]), "shortlisted", "you", "send_invitation"),
    ("agreed by phone, not recorded", facts(action="advance", interviews=[interview(**{**PROPOSED, "status": "draft"}, invitation=None)]), "interviewing", "you", "record_time"),
    ("candidate is choosing", facts(action="advance", interviews=[interview(**PROPOSED, invitation_at=ago(days=1))]), "interviewing", "candidate", "choose_time"),
    ("candidate has gone quiet", facts(action="advance", interviews=[interview(**PROPOSED, invitation_at=ago(days=4))]), "interviewing", "you", "no_reply"),
    ("every offered time has passed", facts(action="advance", interviews=[interview(**{**PROPOSED, "last_slot": ago(hours=1)}, invitation_at=ago(days=1))]), "interviewing", "you", "new_times"),
    ("candidate asked for other times", facts(action="advance", interviews=[interview(**PROPOSED, candidate_note="Evenings")]), "interviewing", "you", "new_times"),
    ("interview booked", facts(action="advance", interviews=[interview(**FUTURE)]), "interviewing", "nobody", "interview_booked"),
    ("interview under way", facts(action="advance", interviews=[interview(start=ago(minutes=10), end=NOW + timedelta(minutes=35))]), "interviewing", "nobody", "interview_booked"),
    ("feedback due", facts(action="advance", interviews=[interview()]), "interviewing", "interviewer", "feedback_due"),
    ("feedback late", facts(action="advance", interviews=[interview(start=ago(days=3), end=ago(days=3))]), "interviewing", "you", "feedback_late"),
    ("one round done, next booked", facts(action="advance", interviews=[interview(feedback_in=True), interview(id="i2", **FUTURE)]), "interviewing", "nobody", "interview_booked"),
    ("everything is in", facts(action="advance", interviews=[interview(feedback_in=True)]), "deciding", "you", "decide_after_interviews"),
    ("feedback with no interview recorded", facts(action="advance", loose_feedback=1), "deciding", "you", "decide_after_interviews"),
    ("offer out", facts(action="offer_made", action_at=ago(days=1), interviews=[interview(feedback_in=True)]), "offer", "candidate", "offer_answer"),
    ("offer unanswered", facts(action="offer_made", action_at=ago(days=6)), "offer", "you", "offer_quiet"),
    ("offer accepted", facts(action="offer_accepted", action_at=ago(days=30)), "offer", "nobody", "joining"),
    ("hired", facts(action="hired"), "hired", "nobody", "done"),
    ("on hold", facts(action="hold"), "on_hold", "nobody", "on_hold"),
    ("not progressing, told", facts(action="reject", has_email=True, told=True), "not_progressing", "nobody", "done"),
    ("not progressing, not told", facts(action="reject", has_email=True), "not_progressing", "nobody", "not_told"),
    ("withdrew", facts(action="withdrew"), "withdrew", "nobody", "done"),
    ("offer declined", facts(action="offer_declined"), "offer_declined", "nobody", "done"),
    ("withdrew with an interview booked", facts(action="withdrew", interviews=[interview(**FUTURE)]), "withdrew", "you", "cancel_interview"),
    ("hired with an interview still booked", facts(action="hired", interviews=[interview(**FUTURE)]), "hired", "you", "cancel_interview"),
    ("an email did not go out", facts(action="reject", has_email=True, message=MessageFacts("rejection email", "not_sent", ago(hours=2))), "not_progressing", "you", "message_failed"),
    ("an email may not have gone out", facts(action="advance", message=MessageFacts("interview invitation", "unconfirmed", ago(hours=2))), "shortlisted", "you", "message_unconfirmed"),
    ("an email is waiting for approval", facts(action="reject", has_email=True, message=MessageFacts("rejection email", "draft", ago(hours=2))), "not_progressing", "you", "message_draft"),
    ("found, not invited", facts(applied=False, invitation="not_invited"), "not_applied", "nobody", "not_invited"),
    ("invitation to apply drafted", facts(applied=False, invitation="draft"), "not_applied", "you", "message_draft"),
    ("invited to apply", facts(applied=False, invitation="sent"), "not_applied", "candidate", "invited"),
    ("invitation to apply failed", facts(applied=False, invitation="not_sent"), "not_applied", "you", "message_failed"),
]


@pytest.mark.parametrize(("what", "f", "phase", "who", "kind"), CASES, ids=[c[0] for c in CASES])
def test_every_state_has_one_next_step(what, f, phase, who, kind) -> None:
    step = next_step(f)
    assert (step.phase, step.who, step.kind) == (phase, who, kind)
    assert step.label and step.phase_label
    # Anything that waits on the recruiter names what to do about it.
    assert bool(step.action) == (who == "you")


def test_a_closed_role_asks_for_nothing_by_itself() -> None:
    step = next_step(facts(twin_lane="1", role_open=False))
    assert step.who == "nobody" and step.phase == "new"


def test_a_closed_role_still_surfaces_what_was_left_hanging() -> None:
    failed = facts(action="reject", role_open=False, message=MessageFacts("rejection email", "not_sent", NOW))
    assert next_step(failed).kind == "message_failed"
    assert next_step(facts(action="advance", role_open=False, interviews=[interview(**FUTURE)])).kind == "cancel_interview"


def test_the_most_urgent_interview_wins() -> None:
    late = interview(id="late", start=ago(days=4), end=ago(days=4))
    step = next_step(facts(action="advance", interviews=[interview(id="next", **FUTURE), late]))
    assert step.kind == "feedback_late" and "Dev" in step.label


def test_weekends_do_not_make_feedback_late() -> None:
    monday = datetime(2026, 12, 14, 4, 0, tzinfo=UTC)
    friday = datetime(2026, 12, 11, 11, 0, tzinfo=UTC)
    step = next_step(facts(now=monday, action="advance", interviews=[interview(start=friday, end=friday)]))
    assert step.kind == "feedback_due"


@pytest.mark.parametrize(("f", "kinds"), [
    (facts(twin_lane="3"), {"undecided"}),
    (facts(action="advance"), {"undecided"}),
    (facts(action="hold"), {"undecided"}),
    (facts(action="advance", interviews=[interview(**FUTURE)]), {"undecided", "interview_open"}),
    (facts(action="reject", has_email=True), {"not_told"}),
    (facts(action="reject", has_email=True, told=True), set()),
    (facts(action="reject", has_email=False), set()),
    (facts(action="withdrew"), set()),
    (facts(action="hired"), set()),
    (facts(action="offer_made"), {"offer_open"}),
    (facts(action="reject", told=True, has_email=True, message=MessageFacts("message", "not_sent", NOW)), {"message_open"}),
    (facts(twin_lane="2", awaiting_answer=True), {"undecided", "question_open"}),
    (facts(applied=False, invitation="not_invited"), set()),
])
def test_loose_ends_before_closing(f, kinds) -> None:
    assert set(loose_ends(f)) == kinds


# D42: one order for "Needs you" — a client's answer first, then people waiting
# for the same kind of step together (the longest wait first), strongest first inside.


def _step(kind="decide", who="you", since=None, client=False) -> Step:
    return Step(phase="new", phase_label="New", who=who, kind=kind, label="", since=since, client_replied=client)


def test_people_waiting_for_the_same_thing_go_strongest_first():
    # Arrived within a second of each other: the bulk upload's millisecond order must not decide.
    people = [("weak", _step(since=ago(seconds=2)), NOW, "g"), ("strong", _step(since=ago(seconds=1)), NOW, "g")]
    assert in_turn(people, {"strong": (0, 0), "weak": (0, 2)}) == ["strong", "weak"]


def test_a_client_answer_still_comes_first_and_the_longest_wait_leads_between_kinds():
    people = [
        ("decide_new", _step(since=ago(hours=1)), NOW, "g"),
        ("schedule_old", _step(kind="schedule", since=ago(days=3)), NOW, "g"),
        ("client", _step(kind="reviewer_question", since=ago(minutes=5), client=True), NOW, "g"),
        ("decide_strong_newest", _step(since=ago(minutes=1)), NOW, "g"),
        ("waiting_on_candidate", _step(kind="choose_time", who="candidate", since=ago(days=9)), NOW, "g"),
    ]
    strength = {"decide_new": (0, 3), "decide_strong_newest": (0, 0), "schedule_old": (0, 1)}
    assert in_turn(people, strength) == ["client", "schedule_old", "decide_strong_newest", "decide_new", "waiting_on_candidate"]


def test_the_same_kind_on_two_roles_is_two_groups():
    people = [("a2", _step(since=ago(hours=1)), NOW, "role-a"), ("b", _step(since=ago(hours=5)), NOW, "role-b"),
              ("a1", _step(since=ago(hours=9)), NOW, "role-a")]
    # Strength is only compared within a role; role-a waited longest (9h), so it leads.
    assert in_turn(people, {"a2": (0, 0), "a1": (0, 4), "b": (0, 0)}) == ["a2", "a1", "b"]


# Between groups the longest wait still decides (D42): a group that has waited four hours
# comes before one that has waited one.
def test_without_a_reading_the_longest_wait_decides_between_groups():
    people = [("new", _step(since=ago(hours=1)), NOW, "g1"), ("old", _step(since=ago(hours=4)), NOW, "g2")]
    assert in_turn(people) == ["old", "new"]


# Inside one group the list's own order decides (D52), so the role's "Needs you" box, its
# candidate list and Home name the same person first: strongest, then whoever was added
# first, then the id. How long each has waited for this step no longer reorders them.
def test_inside_a_group_the_list_order_decides_not_the_wait():
    people = [
        ("waited-longer", _step(since=ago(hours=4)), ago(minutes=10), "g"),
        ("added-first", _step(since=ago(hours=1)), ago(minutes=50), "g"),
    ]
    assert in_turn(people) == ["added-first", "waited-longer"]
    strength = {"waited-longer": (0, 0), "added-first": (1, 0)}
    assert in_turn(people, strength) == ["waited-longer", "added-first"]


# Two people equally strong, waiting for the same step since the same instant (a bulk
# upload read in one millisecond), must come out in one order however they arrive:
# earliest added first, then the id itself. Without it, the database decided.
def test_equal_people_keep_one_order_whatever_order_they_arrive_in():
    from itertools import permutations

    same = ago(hours=2)
    people = [
        ("b-later", _step(since=same), ago(minutes=30), "g"),
        ("c-first", _step(since=same), ago(minutes=50), "g"),
        ("a-later", _step(since=same), ago(minutes=30), "g"),
    ]
    strength = {pid: (0, 0) for pid, *_ in people}
    expected = ["c-first", "a-later", "b-later"]  # earliest added, then id
    for arrangement in permutations(people):
        assert in_turn(list(arrangement), strength) == expected
        assert in_turn(list(arrangement), dict(reversed(list(strength.items())))) == expected


def test_equal_steps_that_are_not_the_recruiters_also_keep_one_order():
    from itertools import permutations

    same = ago(days=1)
    people = [(pid, _step(kind="choose_time", who="candidate", since=same), ago(days=2), "g") for pid in ("z", "m", "a")]
    for arrangement in permutations(people):
        assert in_turn(list(arrangement)) == ["a", "m", "z"]


def test_the_tiebreak_never_overrides_strength_or_the_wait():
    same = ago(hours=2)
    people = [
        ("added-first-but-weaker", _step(since=same), ago(days=3), "g"),
        ("added-last-but-stronger", _step(since=same), ago(minutes=1), "g"),
    ]
    assert in_turn(people, {"added-first-but-weaker": (0, 1), "added-last-but-stronger": (0, 0)}) == [
        "added-last-but-stronger", "added-first-but-weaker"]


def test_someone_with_no_resume_is_read_from_their_profile() -> None:
    """A spreadsheet row or a sourced profile has no resume: the line says what is being read."""
    assert next_step(facts(reading=True)).label == "I'm reading their resume."
    assert next_step(facts(reading=True, has_resume=False)).label == "I'm reading their profile."
    assert next_step(facts(twin_lane="2", has_resume=False, read_at=NOW)).label == "The profile leaves something open. Your call."
    assert next_step(facts(twin_lane="2", read_at=NOW)).label == "The resume leaves something open. Your call."


def test_a_read_made_after_the_interview_says_so() -> None:
    """G1: when the Twin's read changed after an interview, the step does not credit the resume alone."""
    assert next_step(facts(twin_lane="1", read_at=NOW, after_interview=True)).label == (
        "Meets every must-have, read again after the interview. Shortlist?")
    assert next_step(facts(twin_lane="2", read_at=NOW, after_interview=True)).label == (
        "The resume and the interview leave something open. Your call.")
    assert next_step(facts(twin_lane="1", read_at=NOW)).label == "Meets every must-have. Shortlist?"


def test_after_a_shortlist_the_interview_comes_before_an_unsent_screening_question() -> None:
    """D57 (simulation 2026-12-20): shortlisting someone with a drafted question left "approve the question" as the next step."""
    waiting = Attention("screening_approval", "Screening question awaiting approval", ago(hours=3))
    s = next_step(facts(action="advance", action_at=ago(hours=1), attention=waiting))
    assert (s.who, s.kind, s.action) == ("you", "schedule", "Schedule interview")
    assert "screening question" in s.label and "unsent" in s.label
    # Before a decision, the question is still the step.
    assert next_step(facts(twin_lane="2", read_at=ago(hours=4), attention=waiting)).kind == "screening_approval"
