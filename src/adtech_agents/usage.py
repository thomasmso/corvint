"""
Token use per model, read from the step logger's turn lines, and its price from LiteLLM's model
table. LiteLLM comes with the `harbor` dependency group; without it, prices are unknown (`None`).
"""

from __future__ import annotations

import importlib
import re
from typing import Any

from pydantic import BaseModel

TURN_LINE = re.compile(
    r"turn \d+  model  (\d+) in \((\d+) cached\) / (\d+) out tokens(?: \[([^\]\s]+)\])?"
)


class Usage(BaseModel):
    turns: int = 0
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0


def usage_by_model(log: str, default_model: str) -> dict[str, Usage]:
    """
    Tokens per model in a log. Turn lines written before the model was logged count as
    `default_model`.
    """
    usage: dict[str, Usage] = {}
    for match in TURN_LINE.finditer(log):
        tokens_in, cached, tokens_out, model = match.groups()
        entry = usage.setdefault(model or default_model, Usage())
        entry.turns += 1
        entry.input_tokens += int(tokens_in)
        entry.cached_tokens += int(cached)
        entry.output_tokens += int(tokens_out)
    return usage


def cost_usd(usage: dict[str, Usage]) -> float | None:
    """
    The price of `usage` in dollars, or `None` when any of its models has no known price.
    """
    total = 0.0
    for model, entry in usage.items():
        prices = _model_prices(model)
        if prices is None:
            return None
        input_price = prices["input_cost_per_token"]
        cached_price = prices.get("cache_read_input_token_cost", input_price)
        total += (
            (entry.input_tokens - entry.cached_tokens) * input_price
            + entry.cached_tokens * cached_price
            + entry.output_tokens * prices["output_cost_per_token"]
        )
    return round(total, 6)


def _model_prices(model: str) -> dict[str, Any] | None:
    try:
        litellm: Any = importlib.import_module("litellm")
    except ImportError:
        return None
    prices = litellm.model_cost.get(model.removeprefix("openai/"))
    if not isinstance(prices, dict) or "input_cost_per_token" not in prices:
        return None
    return prices
