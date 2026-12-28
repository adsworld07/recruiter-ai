from __future__ import annotations

from recruiter_ai.infra.settings import Settings
from recruiter_ai.llm.schemas import LLMTask, ModelAssignment, ModelConfig


def load_model_config(settings: Settings) -> ModelConfig:
    provider = settings.llm_default_provider
    if provider == "gemini":
        models = {
            LLMTask.UNDERSTAND: settings.llm_understand_model,
            LLMTask.EXTRACT: settings.llm_extract_model,
            LLMTask.JUDGE: settings.llm_judge_model,
            LLMTask.SYNTHESIZE: settings.llm_synthesize_model,
            LLMTask.PLAN_INVESTIGATION: settings.llm_synthesize_model,
            LLMTask.PLAN_SCREENING: settings.llm_synthesize_model,
            LLMTask.GENERATE_FOLLOWUP: settings.llm_synthesize_model,
            LLMTask.EXTRACT_SCREENING_EVIDENCE: settings.llm_extract_model,
            LLMTask.GENERATE_PUBLIC_JOB: settings.llm_synthesize_model,
            LLMTask.GENERATE_EVALUATION_METHOD: settings.llm_synthesize_model,
            LLMTask.SYNTHESIZE_CANDIDATE_INTENT: settings.llm_synthesize_model,
            LLMTask.SYNTHESIZE_IDEAL_CANDIDATE: settings.llm_synthesize_model,
            LLMTask.SEARCH_ROOM_CHAT: settings.llm_synthesize_model,
            LLMTask.DYNAMIC_RAG_EXTRACT: settings.llm_extract_model,
            LLMTask.PLAN_MULTI_STEP_QUERY: settings.llm_synthesize_model,
            LLMTask.PROPOSE_SEARCH_TERMS: settings.llm_extract_model,
            LLMTask.INTERVIEW_BRIEF: settings.llm_judge_model,
        }
    elif provider == "anthropic":
        models = {
            LLMTask.UNDERSTAND: settings.llm_understand_model,
            LLMTask.EXTRACT: settings.llm_extract_model,
            LLMTask.JUDGE: settings.llm_judge_model,
            LLMTask.SYNTHESIZE: settings.llm_synthesize_model,
            LLMTask.PLAN_INVESTIGATION: settings.llm_synthesize_model,
            LLMTask.PLAN_SCREENING: settings.llm_synthesize_model,
            LLMTask.GENERATE_FOLLOWUP: settings.llm_synthesize_model,
            LLMTask.EXTRACT_SCREENING_EVIDENCE: settings.llm_extract_model,
            LLMTask.GENERATE_PUBLIC_JOB: settings.llm_synthesize_model,
            LLMTask.GENERATE_EVALUATION_METHOD: settings.llm_synthesize_model,
            LLMTask.SYNTHESIZE_CANDIDATE_INTENT: settings.llm_synthesize_model,
            LLMTask.SYNTHESIZE_IDEAL_CANDIDATE: settings.llm_synthesize_model,
            LLMTask.SEARCH_ROOM_CHAT: settings.llm_synthesize_model,
            LLMTask.DYNAMIC_RAG_EXTRACT: settings.llm_extract_model,
            LLMTask.PLAN_MULTI_STEP_QUERY: settings.llm_synthesize_model,
            LLMTask.PROPOSE_SEARCH_TERMS: settings.llm_extract_model,
            LLMTask.INTERVIEW_BRIEF: settings.llm_judge_model,
        }
    else:
        models = {
            LLMTask.UNDERSTAND: settings.llm_understand_model,
            LLMTask.EXTRACT: settings.llm_extract_model,
            LLMTask.JUDGE: settings.llm_judge_model,
            LLMTask.SYNTHESIZE: settings.llm_synthesize_model,
            LLMTask.PLAN_INVESTIGATION: settings.llm_synthesize_model,
            LLMTask.PLAN_SCREENING: settings.llm_synthesize_model,
            LLMTask.GENERATE_FOLLOWUP: settings.llm_synthesize_model,
            LLMTask.EXTRACT_SCREENING_EVIDENCE: settings.llm_extract_model,
            LLMTask.GENERATE_PUBLIC_JOB: settings.llm_synthesize_model,
            LLMTask.GENERATE_EVALUATION_METHOD: settings.llm_synthesize_model,
            LLMTask.SYNTHESIZE_CANDIDATE_INTENT: settings.llm_synthesize_model,
            LLMTask.SYNTHESIZE_IDEAL_CANDIDATE: settings.llm_synthesize_model,
            LLMTask.SEARCH_ROOM_CHAT: settings.llm_synthesize_model,
            LLMTask.DYNAMIC_RAG_EXTRACT: settings.llm_extract_model,
            LLMTask.PLAN_MULTI_STEP_QUERY: settings.llm_synthesize_model,
            LLMTask.PROPOSE_SEARCH_TERMS: settings.llm_extract_model,
            LLMTask.INTERVIEW_BRIEF: settings.llm_judge_model,
        }
    return ModelConfig(
        version=settings.llm_model_config_version,
        assignments={
            task: ModelAssignment(provider=provider, model=model, task=task)
            for task, model in models.items()
        },
    )
