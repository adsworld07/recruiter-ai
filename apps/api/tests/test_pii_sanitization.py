import pytest
from recruiter_ai.twin.runtime import sanitize_trace
from recruiter_ai.llm.schemas import ContentTrust

def test_sanitize_trace_strips_pii():
    trace_dict = {
        "task": "EXTRACT",
        "model": "gemini-3.5-flash",
        "provider": "google",
        "latency_ms": 1500,
        "tokens": 4200,
        "messages": [
            {
                "trust": ContentTrust.UNTRUSTED_CANDIDATE.value,
                "text": "My name is John Doe (johndoe@example.com). I am a Backend Engineer."
            }
        ],
        "output": {
            "candidate_name": "John Doe",
            "candidate_email": "johndoe@example.com",
            "candidate_name_source_span": "My name is John Doe",
            "candidate_function": "Backend Engineer",
            "evidence_spans": [
                {
                    "requirement_name": "Python Experience",
                    "proposed_state": "SUPPORTED",
                    "verbatim_text": "I used Python for 5 years."
                }
            ],
            "judgments": [
                {
                    "requirement_name": "Python Experience",
                    "state": "SUPPORTED",
                    "confidence": "HIGH",
                    "reasoning": "Candidate states 'I used Python for 5 years.'"
                }
            ]
        }
    }

    sanitized = sanitize_trace(trace_dict)

    # Assert PII is removed
    assert "messages" not in sanitized
    assert "candidate_name" not in sanitized.get("output", {})
    assert "candidate_email" not in sanitized.get("output", {})
    assert "candidate_name_source_span" not in sanitized.get("output", {})
    
    # Assert verbatim text is removed from evidence spans
    spans = sanitized["output"]["evidence_spans"]
    assert len(spans) == 1
    assert "verbatim_text" not in spans[0]
    assert spans[0]["requirement_name"] == "Python Experience"
    
    # Assert safe fields are retained
    assert sanitized["task"] == "EXTRACT"
    assert sanitized["tokens"] == 4200
    assert sanitized["output"]["candidate_function"] == "Backend Engineer"
    
    # Assert judgments are retained
    judgments = sanitized["output"]["judgments"]
    assert len(judgments) == 1
    assert judgments[0]["state"] == "SUPPORTED"
    assert judgments[0]["reasoning"] == "Candidate states 'I used Python for 5 years.'"
