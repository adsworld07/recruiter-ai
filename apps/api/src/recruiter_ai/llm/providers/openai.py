from __future__ import annotations

from typing import Any

from recruiter_ai.infra.settings import Settings
from recruiter_ai.llm.gateway import ProviderError


class OpenAIProvider:
    name = "openai"

    def __init__(self, settings: Settings) -> None:
        self._key = getattr(settings, "openai_api_key", None)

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
            raise ProviderError("OPENAI_API_KEY is not configured")
        from openai import AsyncOpenAI

        client = AsyncOpenAI(api_key=self._key.get_secret_value())
        chat = [{"role": "system", "content": system}, *messages]
        response = await client.chat.completions.create(
            model=model,
            messages=chat,
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "schema": json_schema,
                    "strict": False,
                },
            },
        )
        content = response.choices[0].message.content
        if not content:
            raise ProviderError("OpenAI response was empty")
        return content
