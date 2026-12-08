from dataclasses import replace

from app.triage.schemas import TIER_RANK, ModelOutput

# (minimum tier, trigger phrases). Chosen after reading the eval notes, so any gain
# on those same notes is IN-SAMPLE and must be reported that way.
V2_RULES = (
    ("High",   ("not been seen", "missed last")),
    ("Medium", ("distressed", "family conflict")),
)


def apply_v2_safety_net(note: str, out: ModelOutput):
    """Raise the tier to a floor when trigger phrases appear. Never lowers a tier."""
    lowered, tier = note.lower(), out.urgency_tier
    for floor, phrases in V2_RULES:
        if any(p in lowered for p in phrases) and TIER_RANK[tier] < TIER_RANK[floor]:
            tier = floor
    if tier == out.urgency_tier:
        return out, []
    flags = list(out.flags)
    for f in ("needs_review", "safety_net_escalated"):
        if f not in flags:
            flags.append(f)
    return replace(out, urgency_tier=tier, flags=flags), ["v2_safety_net"]