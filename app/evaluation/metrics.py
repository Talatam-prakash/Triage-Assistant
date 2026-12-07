from collections import Counter
from dataclasses import dataclass

from app.triage.schemas import ALLOWED_TIERS, TIER_RANK

TIERS = ALLOWED_TIERS
# Asymmetric cost weights (assumptions, documented in the design brief)
OVER_WEIGHT = 1.0              # per tier step predicted too high
UNDER_WEIGHT = 3.0             # per tier step predicted too low
CRITICAL_MISS_PENALTY = 10.0   # extra, flat, when gold is Critical and prediction is lower


@dataclass
class CaseResult:
    seed: int
    case_id: str
    gold_tier: str
    pred_tier: str                 # fail-safe records count as their tier (High)
    requires_human_review: bool
    outcome: str                   # "ok" | "fail_safe"
    served_by: str
    retry_happened: bool
    fallback_used: bool
    transient_errors: int
    provider_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


def _div(a, b):
    return a / b if b else None


def confusion_matrix(results: list[CaseResult]) -> dict:
    m = {g: {p: 0 for p in TIERS} for g in TIERS}
    for r in results:
        m[r.gold_tier][r.pred_tier] += 1
    return m


def mismatches(results: list[CaseResult]) -> list[dict]:
    c = Counter((r.case_id, r.gold_tier, r.pred_tier)
                for r in results if r.gold_tier != r.pred_tier)
    return [{"case_id": k[0], "gold": k[1], "pred": k[2], "count": v}
            for k, v in sorted(c.items())]


def weighted_cost(r: CaseResult) -> float:
    d = TIER_RANK[r.pred_tier] - TIER_RANK[r.gold_tier]
    if d > 0:
        return OVER_WEIGHT * d
    if d < 0:
        cost = UNDER_WEIGHT * -d
        if r.gold_tier == "Critical":
            cost += CRITICAL_MISS_PENALTY
        return cost
    return 0.0


def compute_metrics(results, provider_usage, rates, primary_name, fallback_name) -> dict:
    """provider_usage: {provider: {calls, input_tokens, output_tokens, cost_usd}}
    rates: {provider: (input $/1M, output $/1M)}"""
    n = len(results)
    under = [r for r in results if TIER_RANK[r.pred_tier] < TIER_RANK[r.gold_tier]]
    over = [r for r in results if TIER_RANK[r.pred_tier] > TIER_RANK[r.gold_tier]]

    crit = [r for r in results if r.gold_tier == "Critical"]
    crit_missed = [r for r in crit if TIER_RANK[r.pred_tier] < TIER_RANK["Critical"]]
    false_crit = [r for r in results
                  if r.pred_tier == "Critical" and r.gold_tier != "Critical"]

    total_cost = sum(r.cost_usd for r in results)

    # What the fallback did to cost: price its tokens at primary rates instead.
    fb = provider_usage.get(fallback_name, {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0})
    p_in, p_out = rates[primary_name]
    fb_at_primary = (fb["input_tokens"] * p_in + fb["output_tokens"] * p_out) / 1_000_000

    return {
        "n": n,
        "accuracy": _div(sum(r.gold_tier == r.pred_tier for r in results), n),
        "under_triage_rate": _div(len(under), n),
        "over_triage_rate": _div(len(over), n),
        "weighted_cost_per_case": _div(sum(weighted_cost(r) for r in results), n),
        "critical": {
            "gold_count": len(crit),
            "missed": len(crit_missed),
            "fn_rate": _div(len(crit_missed), len(crit)),
            "missed_by_failsafe": sum(r.outcome == "fail_safe" for r in crit_missed),
            "sent_to_human_review": sum(r.requires_human_review for r in crit),
            "missed_and_not_reviewed": sum(not r.requires_human_review for r in crit_missed),
            "false_critical": len(false_crit),
        },
        "cost": {
            "total_usd": total_cost,
            "avg_per_case_usd": _div(total_cost, n),
            "avg_input_tokens": _div(sum(r.input_tokens for r in results), n),
            "avg_output_tokens": _div(sum(r.output_tokens for r in results), n),
        },
        "reliability": {
            "fail_safe": sum(r.outcome == "fail_safe" for r in results),
            "corrective_retries": sum(r.retry_happened for r in results),
            "fallback_involved": sum(r.fallback_used for r in results),
            "served_by_fallback": sum(r.served_by == fallback_name for r in results),
            "transient_errors": sum(r.transient_errors for r in results),
            "provider_calls": sum(r.provider_calls for r in results),
            "fallback_cost_usd": fb["cost_usd"],
            "fallback_tokens_at_primary_rates_usd": fb_at_primary,
            "fallback_saving_usd": fb_at_primary - fb["cost_usd"],
        },
        "confusion_matrix": confusion_matrix(results),
        "mismatches": mismatches(results),
        "provider_usage": provider_usage,
    }


def regression_gate(baseline: dict, candidate: dict, max_accuracy_drop: float = 0.05) -> dict:
    """Critical false negatives are a HARD gate: any increase is NO-GO,
    whatever happened to accuracy."""
    reasons = []
    b_fn, c_fn = baseline["critical"]["fn_rate"], candidate["critical"]["fn_rate"]
    acc_delta = (candidate["accuracy"] or 0) - (baseline["accuracy"] or 0)

    if b_fn is not None and c_fn is not None and c_fn > b_fn:
        reasons.append(f"Critical false-negative rate rose {b_fn:.1%} -> {c_fn:.1%}")
    if acc_delta < -max_accuracy_drop:
        reasons.append(f"accuracy fell {acc_delta * 100:+.1f} points (limit -{max_accuracy_drop * 100:.0f})")

    return {
        "verdict": "NO-GO" if reasons else "GO",
        "reasons": reasons,
        "accuracy_delta": acc_delta,
        "critical_fn_rate_delta": (c_fn - b_fn) if None not in (b_fn, c_fn) else None,
        "avg_cost_delta_usd": candidate["cost"]["avg_per_case_usd"] - baseline["cost"]["avg_per_case_usd"],
        "weighted_cost_delta": candidate["weighted_cost_per_case"] - baseline["weighted_cost_per_case"],
    }