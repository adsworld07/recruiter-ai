import asyncio
import logging
from typing import Any

from recruiter_ai.infra.settings import Settings
from recruiter_ai.llm.gateway import ProviderError, ProviderReply, TransientProviderError, _status_code, error_kind, is_transient_error

logger = logging.getLogger(__name__)


def _output_tokens(usage: Any) -> int | None:
    """Thinking is counted apart from the answer but billed as output (F19)."""
    counts = [getattr(usage, name, None) for name in ("candidates_token_count", "thoughts_token_count")]
    return sum(c for c in counts if c) if any(c is not None for c in counts) else None


class GeminiProvider:
    name = "gemini"

    def __init__(self, settings: Settings) -> None:
        self._key = settings.gemini_api_key

    async def complete_json(
        self,
        *,
        model: str,
        system: str,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any],
        schema_name: str,
    ) -> str:
        if self._key is None or not self._key.get_secret_value():
            raise ProviderError("GEMINI_API_KEY is not configured")
        
        from google import genai
        from google.genai import types
        
        # In genai, roles are typically 'user' or 'model'
        formatted_messages = []
        for m in messages:
            role = "user" if m["role"] != "assistant" else "model"
            formatted_messages.append({"role": role, "parts": [{"text": m["content"]}]})
        
        client = genai.Client(api_key=self._key.get_secret_value())
        
        # No silent model substitution (founder principle; T14). The configured
        # model is the only model that answers, so the recorded trace model is
        # always the model actually used. Previously a 2.5 model was silently
        # remapped and throttling silently switched between flash and
        # flash-lite.
        if "2.5" in model:
            raise ProviderError(
                f'Model "{model}" is no longer supported. Configure a supported model '
                "(LLM_UNDERSTAND_MODEL / LLM_EXTRACT_MODEL / LLM_JUDGE_MODEL / LLM_SYNTHESIZE_MODEL)."
            )

        last_error: Exception | None = None
        for attempt in range(2):
            try:
                response = await client.aio.models.generate_content(
                    model=model,
                    contents=formatted_messages,
                    config=types.GenerateContentConfig(
                        system_instruction=system,
                        response_mime_type="application/json",
                        response_schema=json_schema,
                        temperature=0.0,
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                    ),
                )
                usage = getattr(response, "usage_metadata", None)
                # T14: report usage and the model the provider says answered.
                return ProviderReply(
                    text=response.text or "",  # nothing usable is a malformed reply, asked for again
                    input_tokens=getattr(usage, "prompt_token_count", None),
                    output_tokens=_output_tokens(usage),
                    model_reported=getattr(response, "model_version", None),
                )
            except Exception as e:
                last_error = e
                if is_transient_error(e) and attempt == 0:
                    # One quick retry on the SAME model; longer waits are the job
                    # runner's backoff (G-09).
                    logger.warning("Transient Gemini error for %s (attempt 1/2): %s. Retrying in 1s...", model, type(e).__name__)
                    await asyncio.sleep(1.0)
                    continue
                break

        if last_error is not None and is_transient_error(last_error):
            # G-09: typed, so the job runner retries with backoff instead of failing.
            raise TransientProviderError(
                f"Gemini temporarily unavailable: {type(last_error).__name__}",
                status_code=_status_code(last_error),
            ) from last_error
        raise ProviderError(f"Gemini response failed: {error_kind(last_error)}") from last_error

