import json
import random
import time
from dataclasses import dataclass


class LLMError(Exception):
    """Transient provider failure (like a 429 or 5xx)."""


@dataclass
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int
    provider: str


MALFORMED_TEXT = "Sure, here's the assessment: tier high, steps: contact caseworker"


class FakeLLMProvider:
    def __init__(self, name, failure_rate=0.0, malformed_rate=0.0, seed=42):
        self.name = name
        self.failure_rate = failure_rate
        self.malformed_rate = malformed_rate
        self.rng = random.Random(seed)  # per-instance seeded PRNG

    def complete(self, prompt: str, case_note: str)-> LLMResponse:
        time.sleep(0.02)  # simulate latency

        if self.rng.random() < self.failure_rate:
            raise LLMError(f"{self.name}: simulated transient failure")

        if self.rng.random() < self.malformed_rate:
            text = MALFORMED_TEXT
        else:
            note = case_note.lower()
            if any(k in note for k in ("weapon", "immediate danger", "plan to harm")):
                tier = "Critical"
            elif any(k in note for k in ("unsafe", "missing", "unsupervised")):
                tier = "High"
            elif any(k in note for k in ("follow-up", "check-in", "documentation update")):
                tier = "Low"
            else:
                tier = "Medium"

            text = json.dumps({
                "urgency_tier": tier,
                "recommended_next_steps": [
                    "Schedule caseworker contact within 24 hours",
                    "Verify current safety and location",
                ],
                "flags": ["needs_review"] if tier in ("High", "Critical") else [],
                "confidence": 0.7,
            })

        return LLMResponse(
            text=text,
            input_tokens=max(20, len(prompt.split())),
            output_tokens=max(10, len(text.split())),
            provider=self.name,
        )
