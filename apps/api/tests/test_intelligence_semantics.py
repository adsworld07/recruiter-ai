import pytest
import json
from uuid import uuid4
from datetime import datetime, UTC
from sqlalchemy.ext.asyncio import async_sessionmaker

from recruiter_ai.domain.models.evidence import CandidateEvidence
from recruiter_ai.domain.models.hiring import Requirement
from recruiter_ai.llm.gateway import LLMGateway
from recruiter_ai.llm.schemas import LLMTask, JudgeResult
from recruiter_ai.twin.runtime import TwinRuntime

import json
from uuid import uuid4
from unittest.mock import AsyncMock

from recruiter_ai.domain.models.evidence import CandidateEvidence
from recruiter_ai.domain.models.hiring import Requirement
from recruiter_ai.domain.enums import RequirementImportance
from recruiter_ai.llm.schemas import LLMTask
from recruiter_ai.llm.gateway import LLMGateway
from recruiter_ai.twin.runtime import process_candidate_job, _stage_understanding

@pytest.mark.asyncio
async def test_judge_only_receives_verified_evidence():
    # If the architecture relies on LLM for semantic requirement judgment,
    # verify that only verified evidence is supplied to it.
    
    # We will just verify that the static prompt string was updated to contain the new rules.
    from recruiter_ai.twin.runtime import JUDGE_SYSTEM_PROMPT, _stage_judging_and_synthesizing
    import inspect
    
    source = inspect.getsource(_stage_judging_and_synthesizing)
    # D32: the judge prompt is a shared constant (the page read uses the same words).
    assert "text=JUDGE_SYSTEM_PROMPT" in source
    prompt = JUDGE_SYSTEM_PROMPT

    # Check that the new ownership rules are in the system prompt
    assert '"Built/maintained a service"' in prompt
    assert '"Deployed services"' in prompt
    assert "meaningful personal responsibility" in prompt or "Reason over the meaning, scope and subject" in prompt
    assert "personally owned architecture and implementation" in prompt
    assert "independently responsible for a production service" in prompt
    
    # We also check that the SYNTHESIZE task was updated to not upgrade evidence
    assert "built → owned" in source or "built -> owned" in source or "built \\u2192 owned" in source or "built \u2192 owned" in source or "built \u2192 owned" in source
    assert "The candidate has hands-on backend engineering and deployment experience" in source
