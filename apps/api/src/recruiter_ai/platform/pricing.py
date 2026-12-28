"""D30: what model calls cost, estimated from the token counts in llm_calls.

These are list prices per million tokens in US dollars, as published by
each provider. The estimate lets the operator see AI cost per workspace and
per candidate; the provider's own invoice is the real figure. A model with no known
price is reported as unpriced, never as free.

Override or extend with LLM_PRICES_USD_PER_MTOK, a JSON object such as
{"gemini-3.5-flash-lite": [0.30, 2.50]} (input, output).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

logger = logging.getLogger("recruiter_ai.platform.pricing")

# model name prefix -> (input USD / 1M tokens, output USD / 1M tokens).
# Longest matching prefix wins.
DEFAULT_PRICES_USD_PER_MTOK: dict[str, tuple[float, float]] = {
    # Google, paid tier, standard, prompts up to 200k tokens; output includes
    # thinking. Read 2026-12-23 on ai.google.dev/gemini-api/docs/pricing (F19).
    # A Gemini 3 model missing here had no price on that page: it shows as unpriced.
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3.1-pro": (2.00, 12.00),
    # No longer used; kept for old calls.
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.00),
    "claude-haiku": (1.00, 5.00),
    "claude-sonnet": (3.00, 15.00),
    "claude-opus": (5.00, 25.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
}


@dataclass(frozen=True)
class PriceTable:
    prices: dict[str, tuple[float, float]]

    def price_for(self, model: str) -> tuple[float, float] | None:
        name = (model or "").lower()
        best: str | None = None
        for prefix in self.prices:
            if name.startswith(prefix.lower()) and (best is None or len(prefix) > len(best)):
                best = prefix
        return self.prices[best] if best else None

    def cost_usd(self, model: str, input_tokens: int, output_tokens: int) -> float | None:
        price = self.price_for(model)
        if price is None:
            return None
        return (input_tokens * price[0] + output_tokens * price[1]) / 1_000_000


def load_price_table(override_json: str | None) -> PriceTable:
    prices = dict(DEFAULT_PRICES_USD_PER_MTOK)
    if override_json and override_json.strip():
        try:
            raw = json.loads(override_json)
            for key, value in raw.items():
                prices[str(key)] = (float(value[0]), float(value[1]))
        except (ValueError, TypeError, IndexError, AttributeError) as exc:
            # A malformed override must not take the dashboard down; the
            # defaults still apply and the problem is in the log.
            logger.warning("pricing.override_invalid error=%s", exc)
    return PriceTable(prices)
