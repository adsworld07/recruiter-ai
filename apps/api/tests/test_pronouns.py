"""F-25: the Twin never guesses someone's pronouns."""

import pytest

from recruiter_ai.intelligence.pronouns import neutral


@pytest.mark.parametrize("wrote, shown", [
    ("He has five years of Python.", "They have five years of Python."),
    ("She's led his team and she also runs on-call.", "They've led their team and they also run on-call."),
    ("She is strong; he doesn't mention Go.", "They are strong; they don't mention Go."),
    ("His resume shows it. Ask him about Kafka.", "Their resume shows it. Ask them about Kafka."),
    ("Her role carries weight. Interviewers liked her.", "Their role carries weight. Interviewers liked them."),
    ("He built it himself, and the idea was his.", "They built it themselves, and the idea was theirs."),
    ("He carries the pager, fixes it and was on call.", "They carry the pager, fixes it and was on call."),
    ("He/she owns it.", "They own it."),
    ("Asha ran the service in Sheffield; the others helped.", "Asha ran the service in Sheffield; the others helped."),
    # Someone's own words are never rewritten.
    ('The reference said "he runs the team" of them.', 'The reference said "he runs the team" of them.'),
    ("The resume says “managed his team”. He led it.", "The resume says “managed his team”. They led it."),
    ("", ""),
    (None, None),
])
def test_neutral(wrote, shown) -> None:
    assert neutral(wrote) == shown


def test_what_the_model_writes_is_neutral_before_it_is_kept() -> None:
    from recruiter_ai.intelligence.explanation import explain

    out = explain(lane="1", eligibility_reason="", must_haves=[("Python", "supported")], function_state={},
                  model_note="He has run Python services in production.")
    assert out.note_kept and "They have run Python services" in out.text
