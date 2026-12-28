"""D72 / audit G11 (fair-v3): the judging model never sees a phone number.

`mask_for_judgment` withholds phone numbers as "[phone]", as it withholds
email addresses as "[email]". It must not touch any other number: a year, a
date range, a metric, money, a version, an IP, an ISBN, an order ID, a postal
code or an Aadhaar-like identifier (Aadhaar is not a phone number; whether to
withhold it is a separate, pending decision, D74).

The original text is never changed: evidence is verified against it, so a
quote that carries "[phone]" can never be located, and so can never become
verified evidence.
"""

from __future__ import annotations

import pytest

from recruiter_ai.intelligence.fairness import FAIRNESS_VERSION, mask_for_judgment, mask_protected
from recruiter_ai.intelligence.verifier import verify_span

PHONE = "[phone]"


# ------------------------------------------------------------------ masked

MASKED = [
    # India
    ("+91 98765 43210", PHONE),
    ("+91-98765-43210", PHONE),
    ("+919876543210", PHONE),
    ("098765-43210", PHONE),
    ("09876543210", PHONE),
    ("9876543210", PHONE),
    ("98765 43210", PHONE),
    ("987-654-3210", PHONE),
    ("98 7654 3210", PHONE),
    ("(+91) 22 0000 0000", PHONE),
    ("+91 80 0000 0001", PHONE),
    ("022 0000 0000", PHONE),
    ("080-00000000", PHONE),
    ("wa.me/919876543210", "wa.me/" + PHONE),
    # US / UK / EU / elsewhere
    ("+1 (415) 555-0100", PHONE),
    ("+1-415-555-0100", PHONE),
    ("(415) 555-0100", PHONE),
    ("415-555-0100", PHONE),
    ("415.555.0100", PHONE),
    ("1-800-555-0100", PHONE),
    ("+44 20 7946 0958", PHONE),
    ("+44 (0)20 7946 0958", PHONE),
    ("020 7946 0958", PHONE),
    ("+49 30 23125 001", PHONE),
    ("0049 30 23125 001", PHONE),
    ("+33 1 99 00 12 34", PHONE),
    ("+971 50 123 4567", PHONE),
    ("+65 6123 4567", PHONE),
    # After a label, even a short local number
    ("Phone: 2345 6789", "Phone: " + PHONE),
    ("Mobile: 98765 43210", "Mobile: " + PHONE),
    ("Mobile No.: 98765-43210", "Mobile No.: " + PHONE),
    ("Tel: 2345678", "Tel: " + PHONE),
    ("Tel.: 044 0000 0000", "Tel.: " + PHONE),
    ("WhatsApp: +91 98765 43210", "WhatsApp: " + PHONE),
    ("Ph: 9876543210", "Ph: " + PHONE),
    ("Cell - 555 0100", "Cell - " + PHONE),
    ("tel:+919876543210", "tel:" + PHONE),
    # Split across separators
    ("+91 98 76 54 32 10", PHONE),
    ("+91.98765.43210", PHONE),
    ("98765.43210", PHONE),
    ("+1 415 555 0100", PHONE),
]


@pytest.mark.parametrize("text,expected", MASKED, ids=[t for t, _ in MASKED])
def test_a_phone_number_is_withheld(text: str, expected: str) -> None:
    out = mask_for_judgment(text)
    assert out.text == expected
    assert out.masked == 1


def test_phone_numbers_in_a_resume_header_are_withheld_and_counted() -> None:
    header = "Priya Sampleton\npriya.sampleton@example.com | +91 98765 43210 | Alt: 022 0000 0000\nBengaluru 560001"
    out = mask_for_judgment(header, candidate_name="Priya Sampleton")
    assert out.text == "[Candidate]\n[email] | [phone] | Alt: [phone]\nBengaluru 560001"
    assert out.masked == 4  # name, email, two phone numbers


def test_two_numbers_on_one_line_are_both_withheld() -> None:
    out = mask_for_judgment("Phone: +91 98765 43210 / +91 98765 43211")
    assert out.text == "Phone: [phone] / [phone]"
    assert out.masked == 2


def test_a_name_part_on_a_phone_line_is_still_withheld() -> None:
    """The contact-line rule for single name parts used to see the digits;
    it must still see the line once the number reads [phone]."""
    out = mask_for_judgment("Call Ruby: +91 98765 43210", candidate_name="Ruby Sharma")
    assert out.text == "Call [Candidate]: [phone]"


# ------------------------------------------------------------------ untouched

UNTOUCHED = [
    # years and date ranges
    "2018–2022",
    "2018 - 2022",
    "2018-2022",
    "Jan 2018 – Dec 2022",
    "03/2019 - 11/2021",
    "03/2019 – 11/2021",
    "01-02-2019 - 03/2021",
    "01.02.2019",
    "2019 - 2021 2021 - 2023",
    "Senior Engineer, Acme (2020 - present)",
    # metrics and money
    "Scaled to 1,000,000 users",
    "CTC ₹12,50,000",
    "Grew to $2.4M ARR",
    "Cut costs by 45%",
    "Handled 10000000 requests a day",
    "Raised 1500000 in seed funding",
    "+20% conversion, +5 years of growth",
    "p95 latency from 1200 ms to 300 ms",
    # versions and IPs
    "Python 3.12",
    "PostgreSQL 14.10.2",
    "Served on 10.0.0.1",
    "Load balancer at 192.168.100.200",
    # ISBNs, order IDs, postal codes
    "ISBN 978-3-16-148410-0",
    "ISBN 0-306-40615-2",
    "ISBN 9783161484100",
    "ISBN: 9306406152",
    "Order ID: ORD-2023-000145",
    "Order #4500012345",
    "Invoice no. 9876543210",
    "Bengaluru 560001",
    "PIN 400 001",
    "London SW1A 1AA",
    "Berlin 10115",
    # Aadhaar-like 12-digit runs (not a phone; D74 decides separately)
    "Aadhaar: 2345 6789 0123",
    "Aadhaar 9876 5432 1098",
    "234567890123",
    "2345-6789-0123",
    # other identifiers that are not phone numbers
    "Employee ID 00012345",
    "Roll No. 20190012345",
    "Ticket JIRA-12345",
    # a phone label word in ordinary work text
    "Mobile Developer (2019-2022)",
    "Contact center lead, 2016 - 2020",
    "Cell biology research 2015 - 2019",
    "Hotel 1234567 rooms booked",
    "Telangana 500081",
    "PhD 2014-2018",
]


@pytest.mark.parametrize("text", UNTOUCHED)
def test_a_number_that_is_not_a_phone_is_kept(text: str) -> None:
    out = mask_for_judgment(text)
    assert out.text == text
    assert out.masked == 0


def test_a_work_history_keeps_every_number() -> None:
    work = (
        "Senior Engineer, Northwind (03/2019 - 11/2021)\n"
        "Scaled the API to 1,000,000 users; p95 down 45%; Python 3.12 on 10.0.0.1.\n"
        "Owned a ₹12,50,000 budget and $2.4M ARR (2018–2022)."
    )
    assert mask_for_judgment(work, candidate_name="Priya Sampleton").text == work


# ------------------------------------------------------------------ evidence


RESUME = (
    "Priya Sampleton\n"
    "priya.sampleton@example.com | +91 98765 43210\n"
    "Built payment APIs in Python serving 1,000,000 users (2019 - 2022).\n"
)


def test_the_original_text_is_not_changed_by_masking() -> None:
    before = str(RESUME)
    mask_for_judgment(RESUME, candidate_name="Priya Sampleton")
    assert RESUME == before


def test_a_real_quote_beside_a_phone_number_still_verifies() -> None:
    judged = mask_for_judgment(RESUME, candidate_name="Priya Sampleton").text
    quote = "Built payment APIs in Python serving 1,000,000 users (2019 - 2022)."
    assert quote in judged  # the judge reads it unchanged
    assert verify_span(quote, RESUME)  # and it is located in the original


def test_a_quote_carrying_the_masked_number_never_verifies() -> None:
    judged = mask_for_judgment(RESUME, candidate_name="Priya Sampleton").text
    line = judged.splitlines()[1]
    assert line == "[email] | [phone]"
    for quote in (line, "[phone]", "| [phone]"):
        assert not verify_span(quote, RESUME), quote


def test_a_phone_number_in_a_verified_quote_is_withheld_from_the_judge() -> None:
    """Extraction still reads the number (G10). If it quotes it, the quote is
    located in the original, but the copy the judge reads withholds it."""
    evidence = "Requirement R1:\nSource: resume\nQuote: Reachable on +91 98765 43210 for on-call\n"
    assert verify_span("Reachable on +91 98765 43210 for on-call", RESUME + "Reachable on +91 98765 43210 for on-call")
    out = mask_for_judgment(evidence, candidate_name="Priya Sampleton").text
    assert "98765" not in out and "Quote: Reachable on [phone] for on-call" in out


def test_two_candidates_differing_only_in_phone_country_read_the_same() -> None:
    a = mask_for_judgment("Priya Sampleton\n+91 98765 43210\nBuilt APIs (2019 - 2022).", candidate_name="Priya Sampleton").text
    b = mask_for_judgment("John Smith\n+1 (415) 555-0100\nBuilt APIs (2019 - 2022).", candidate_name="John Smith").text
    assert a == b


# ------------------------------------------------------------------ scope


def test_extraction_still_reads_the_phone_number() -> None:
    """G10 is out of scope: extraction records contact details, unchanged."""
    assert "+91 98765 43210" in mask_protected(RESUME).text


def test_the_fairness_version_names_the_change() -> None:
    assert FAIRNESS_VERSION == "fair-v3"
