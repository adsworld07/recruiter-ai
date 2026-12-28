from __future__ import annotations

from typing import Any

from recruiter_ai.infra.settings import Settings
from recruiter_ai.llm.gateway import ProviderError


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, settings: Settings) -> None:
        self._key = getattr(settings, "anthropic_api_key", None)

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
            raise ProviderError("ANTHROPIC_API_KEY is not configured")
        from anthropic import AsyncAnthropic

        client = AsyncAnthropic(api_key=self._key.get_secret_value())
        tool_name = "submit_result"
        response = await client.messages.create(
            model=model,
            max_tokens=4096,
            system=system,
            messages=messages,
            tools=[
                {
                    "name": tool_name,
                    "description": f"Return a {schema_name} object",
                    "input_schema": json_schema,
                }
            ],
            tool_choice={"type": "tool", "name": tool_name},
        )
        for block in response.content:
            if getattr(block, "type", None) == "tool_use" and getattr(block, "name", None) == tool_name:
                import json

                return json.dumps(block.input)
        raise ProviderError("Anthropic response did not include structured tool output")
