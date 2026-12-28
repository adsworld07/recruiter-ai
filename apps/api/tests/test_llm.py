import pytest
from pydantic import ValidationError

from recruiter_ai.infra.settings import Settings
from recruiter_ai.llm.config import load_model_config
from recruiter_ai.llm.gateway import LLMGateway, ProviderError
from recruiter_ai.llm.providers.fake import FakeProvider
from recruiter_ai.llm.schemas import (
    ContentTrust,
    EnvelopeMessage,
    ExtractResult,
    JudgeResult,
    LLMTask,
    SynthesizeResult,
    UnderstandResult,
)


def _gateway(payload: dict) -> LLMGateway:
    settings = Settings(llm_model_config_version="llm-config-v1", llm_default_provider="anthropic")
    config = load_model_config(settings)
    fake = FakeProvider("anthropic", payload)
    return LLMGateway(config=config, providers={"anthropic": fake, "openai": fake})


async def test_understand_structured_output() -> None:
    payload = {
        "title": "Senior Backend Engineer",
        "function_label": "Backend Engineering",
        "seniority": "senior",
        "location": "Bangalore",
        "summary": "Production backend ownership with Node.js and PostgreSQL.",
        "requirements": [
            {
                "name": "Node.js",
                "description": "Production Node.js services",
                "importance": "preferred",
                "type": "skill",
                "confirmation_state": "proposed",
            }
        ],
    }
    result = await _gateway(payload).complete_structured(
        task=LLMTask.UNDERSTAND,
        messages=[
            EnvelopeMessage(trust=ContentTrust.RECRUITER_INTENT, text="Hire a senior backend engineer.")
        ],
    )
    assert isinstance(result.output, UnderstandResult)
    assert result.trace.model_config_version == "llm-config-v1"
    assert result.trace.output_schema == "UnderstandResult"
    assert "resume" not in result.trace.model_dump()
    assert result.output.requirements[0].confirmation_state == "proposed"


async def test_extract_judge_synthesize_schemas() -> None:
    extract = await _gateway({"spans": []}).complete_structured(
        task=LLMTask.EXTRACT,
        messages=[EnvelopeMessage(trust=ContentTrust.UNTRUSTED_CANDIDATE, text="Built tutorials.")],
        response_model=ExtractResult,
    )
    assert extract.output.spans == []

    judge_payload = {
        "function_match": "unknown",
        "function_reason": "No clear function evidence",
        "candidate_function": "Unknown",
        "target_function": "Unknown",
        "judgments": [
            {
                "requirement_name": "Node.js",
                "state": "unknown",
                "reason": "No evidence in the source",
                "unknowns": [],
                "contradictions": [],
            }
        ],
    }
    judged = await _gateway(judge_payload).complete_structured(
        task=LLMTask.JUDGE,
        messages=[EnvelopeMessage(trust=ContentTrust.RECRUITER_INTENT, text="Node.js is required.")],
        response_model=JudgeResult,
    )
    assert judged.output.function_match.value == "unknown"

    synth = await _gateway(
        {"decision_type": "hold", "reason": "Function unknown", "next_action": "create_attention_item"}
    ).complete_structured(
        task=LLMTask.SYNTHESIZE,
        messages=[EnvelopeMessage(trust=ContentTrust.DEVELOPER_POLICY, text="policy v1")],
        response_model=SynthesizeResult,
    )
    assert synth.output.next_action == "create_attention_item"


async def test_invalid_structured_output_rejected() -> None:
    gateway = _gateway({"not": "a valid understand result"})
    with pytest.raises(ProviderError):
        await gateway.complete_structured(
            task=LLMTask.UNDERSTAND,
            messages=[EnvelopeMessage(trust=ContentTrust.RECRUITER_INTENT, text="Hire someone.")],
        )


async def test_understand_result_rejects_confirmed_requirements() -> None:
    with pytest.raises(ValidationError):
        UnderstandResult.model_validate(
            {
                "title": "X",
                "summary": "Y",
                "requirements": [
                    {
                        "name": "Node",
                        "description": "Node",
                        "type": "skill",
                        "confirmation_state": "confirmed",
                    }
                ],
            }
        )
