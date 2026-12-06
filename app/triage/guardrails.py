from dataclasses import dataclass, field, replace

from app.triage.schemas import TriageRecord

# Illustrative list from Appendix B (NOT exhaustive).
DISALLOWED_TERMS = (
    "diagnose",
    "diagnosis",
    "prescribe",
    "psychiatric disorder",
    "medication dosage",
)


@dataclass
class GuardrailResult:
    record: TriageRecord          # the (possibly adjusted) record; steps are never edited
    intervened: bool              # did any guardrail change or flag the record?
    reasons: list[str] = field(default_factory=list)   # e.g. ["disallowed_language"]
    matches: list[dict] = field(default_factory=list)  # [{"term": ..., "step_index": ...}]


def find_disallowed(steps: list[str]) -> list[dict]:
    """Case-insensitive substring match. Substrings (not whole words) on purpose:
    'diagnosed', 'misdiagnosis', 'prescribed' are all caught. A false positive
    only costs one human review; a false negative lets clinical advice through."""
    matches = []
    for i, step in enumerate(steps):
        lowered = step.lower()
        for term in DISALLOWED_TERMS:
            if term in lowered:
                matches.append({"term": term, "step_index": i})
    return matches


def _add_flag(flags: list[str], flag: str) -> list[str]:
    return flags if flag in flags else [*flags, flag]


def apply_guardrails(record: TriageRecord) -> GuardrailResult:
    """Enforce non-negotiable rules IN CODE, whatever the model said.

    1. Disallowed language: steps are passed through UNCHANGED, but the record
       is flagged and human review is forced.
    2. Critical override: Critical always requires human review. Applied last
       so nothing above can undo it.
    The input record is not mutated.
    """
    flags = list(record.flags)
    review = record.requires_human_review
    reasons: list[str] = []

    matches = find_disallowed(record.recommended_next_steps)
    if matches:
        reasons.append("disallowed_language")
        flags = _add_flag(_add_flag(flags, "needs_review"), "guardrail_flagged")
        review = True

    if record.urgency_tier == "Critical" and review is not True:
        reasons.append("critical_override")   # recorded only if it actually changed something
        review = True

    return GuardrailResult(
        record=replace(
            record,
            flags=flags,
            requires_human_review=review,
            recommended_next_steps=list(record.recommended_next_steps),
        ),
        intervened=bool(reasons),
        reasons=reasons,
        matches=matches,
    )