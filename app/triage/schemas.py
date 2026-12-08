import json
from dataclasses import dataclass, field, asdict

ALLOWED_TIERS = ("Low", "Medium", "High", "Critical")
TIER_RANK = {t: i for i, t in enumerate(ALLOWED_TIERS)}   # used by eval/metrics later

# Fixed flag vocabulary (the brief leaves it to us; it must include needs_review).
ALLOWED_FLAGS = frozenset({
    "needs_review",          # the only flag the fake LLM emits
    "self_harm_risk",
    "weapon_present",
    "child_safety",
    "unsafe_housing",
    "missed_contact",
    # added by our own code, never by the model:
    "guardrail_flagged",     # disallowed language found in the steps
    "triage_failed",     
    "served_by_fallback" ,
       "safety_net_escalated",   # fail-safe record
})


class SchemaError(ValueError):
    """Model output is not valid. .problems lists every issue found, so the
    corrective re-prompt can tell the model exactly what to fix."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


@dataclass
class ModelOutput:
    """What we accept from the LLM (no case_id or requires_human_review yet)."""
    urgency_tier: str
    recommended_next_steps: list[str]
    flags: list[str]
    confidence: float


@dataclass
class TriageRecord:
    """Final validated record handed to the caseworker (matches the brief)."""
    case_id: str
    urgency_tier: str
    recommended_next_steps: list[str]
    flags: list[str] = field(default_factory=list)
    confidence: float = 0.0
    requires_human_review: bool = True    # safe default

    def to_dict(self) -> dict:
        return asdict(self)


def validate_model_output(raw_text: str) -> ModelOutput:
    """Parse and validate raw model text. Raises SchemaError listing all problems."""
    try:
        data = json.loads(raw_text)
    except (json.JSONDecodeError, TypeError):
        raise SchemaError(["output is not valid JSON"])

    if not isinstance(data, dict):
        raise SchemaError(["top-level JSON value must be an object"])

    problems: list[str] = []

    tier = data.get("urgency_tier")
    if tier not in ALLOWED_TIERS:
        problems.append(f"urgency_tier must be one of {list(ALLOWED_TIERS)}, got {tier!r}")

    steps = data.get("recommended_next_steps")
    if (not isinstance(steps, list) or not steps
            or not all(isinstance(s, str) and s.strip() for s in steps)):
        problems.append("recommended_next_steps must be a non-empty list of non-empty strings")

    flags = data.get("flags")
    if not isinstance(flags, list) or not all(isinstance(f, str) for f in flags):
        problems.append("flags must be a list of strings")
    else:
        unknown = [f for f in flags if f not in ALLOWED_FLAGS]
        if unknown:
            problems.append(f"unknown flags {unknown}; allowed: {sorted(ALLOWED_FLAGS)}")

    conf = data.get("confidence")
    if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not 0.0 <= conf <= 1.0:
        problems.append(f"confidence must be a number between 0.0 and 1.0, got {conf!r}")

    if problems:
        raise SchemaError(problems)

    return ModelOutput(
        urgency_tier=tier,
        recommended_next_steps=[s.strip() for s in steps],
        flags=list(flags),
        confidence=float(conf),
    )


def fail_safe_record(case_id: str, reason: str) -> TriageRecord:
    """Returned when triage cannot produce a valid result (providers exhausted
    or output still invalid after corrective retries).

    It is deliberately NOT 'Low': a failure must never look like 'nothing to
    worry about'. It tells the caseworker the AI gave no answer and a human
    must triage the case.
    """
    return TriageRecord(
        case_id=case_id,
        urgency_tier="High",
        recommended_next_steps=[
            "AI triage unavailable. Review this case manually now.",
            f"Reason: {reason}",
        ],
        flags=["needs_review", "triage_failed"],
        confidence=0.0,
        requires_human_review=True,
    )