"""Token accounting and a rough dollar estimate."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict

from plexcode.constants import PRICE_PER_MILLION


@dataclass
class UsageTracker:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    requests: int = 0
    estimated: bool = False
    by_model: Dict[str, Dict[str, int]] = field(default_factory=dict)

    def add(self, model: str, prompt: int, completion: int, estimated: bool = False) -> None:
        prompt = max(0, int(prompt))
        completion = max(0, int(completion))
        self.prompt_tokens += prompt
        self.completion_tokens += completion
        self.requests += 1
        if estimated:
            self.estimated = True
        bucket = self.by_model.setdefault(
            model, {"prompt": 0, "completion": 0, "requests": 0}
        )
        bucket["prompt"] += prompt
        bucket["completion"] += completion
        bucket["requests"] += 1

    def format(self) -> str:
        lines = [
            "Token usage this session",
            "",
            "{0:<24} {1:>8} {2:>10} {3:>12} {4:>10}".format(
                "Model", "Requests", "Prompt", "Completion", "Est. USD"
            ),
        ]
        total_usd = 0.0
        models = list(self.by_model.items()) or [("(none)", {"prompt": 0, "completion": 0, "requests": 0})]
        for name, bucket in models:
            usd = estimate_usd(name, bucket["prompt"], bucket["completion"])
            total_usd += usd
            lines.append(
                "{0:<24} {1:>8} {2:>10} {3:>12} {4:>10.4f}".format(
                    name, bucket["requests"], bucket["prompt"], bucket["completion"], usd
                )
            )
        if len(self.by_model) > 1:
            lines.append(
                "{0:<24} {1:>8} {2:>10} {3:>12} {4:>10.4f}".format(
                    "Total",
                    self.requests,
                    self.prompt_tokens,
                    self.completion_tokens,
                    total_usd,
                )
            )
        note = "Estimated from approximate early-2025 list prices per 1M tokens."
        if self.estimated:
            note += " Some token counts were estimated from message length because the API did not return usage."
        note += " Per-request search fees are not included. This is not a bill."
        lines.extend(["", note])
        return "\n".join(lines)


def estimate_usd(model: str, prompt: int, completion: int) -> float:
    rates = PRICE_PER_MILLION.get(model)
    if not rates:
        return 0.0
    pin, pout = rates
    return (prompt * pin + completion * pout) / 1_000_000
