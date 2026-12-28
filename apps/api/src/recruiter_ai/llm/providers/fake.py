from __future__ import annotations

import json
from typing import Any


class FakeProvider:
    name: str

    def __init__(self, name: str, payload: dict[str, Any]) -> None:
        self.name = name
        self.payload = payload

    async def complete_json(
        self,
        *,
        model: str,
        system: str,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any],
        schema_name: str,
    ) -> str:
        if hasattr(self, "responses") and self.responses:
            res = self.responses.pop(0)
            return res
        return json.dumps(self.payload)
