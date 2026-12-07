"""One-command eval: python run_eval.py
Examples:
  python run_eval.py
  python run_eval.py --seeds 42,43,44,45,46 --max-primary-attempts 1
"""
import argparse
import json
from dataclasses import asdict
from pathlib import Path

from app.config.config_loader import load_config
from app.evaluation.evaluator import evaluate, load_eval_cases
from app.triage.schemas import ALLOWED_TIERS


def pct(x):
    return "n/a" if x is None else f"{x * 100:.1f}%"


ROWS = [
    ("Tier agreement (accuracy)", lambda m: pct(m["accuracy"])),
    ("Under-triage rate (too low)", lambda m: pct(m["under_triage_rate"])),
    ("Over-triage rate (too high)", lambda m: pct(m["over_triage_rate"])),
    ("CRITICAL false-negative rate", lambda m: f'{pct(m["critical"]["fn_rate"])} ({m["critical"]["missed"]}/{m["critical"]["gold_count"]})'),
    ("  of which fail-safe", lambda m: str(m["critical"]["missed_by_failsafe"])),
    ("  missed AND not sent to review", lambda m: str(m["critical"]["missed_and_not_reviewed"])),
    ("Gold-Critical sent to human review", lambda m: f'{m["critical"]["sent_to_human_review"]}/{m["critical"]["gold_count"]}'),
    ("False Critical (over-escalation)", lambda m: str(m["critical"]["false_critical"])),
    ("Weighted asymmetric cost / case", lambda m: f'{m["weighted_cost_per_case"]:.2f}'),
    ("Avg cost / case (USD)", lambda m: f'${m["cost"]["avg_per_case_usd"]:.6f}'),
    ("Avg tokens in / out per case", lambda m: f'{m["cost"]["avg_input_tokens"]:.1f} / {m["cost"]["avg_output_tokens"]:.1f}'),
    ("Total cost (USD)", lambda m: f'${m["cost"]["total_usd"]:.6f}'),
    ("Fail-safe results", lambda m: str(m["reliability"]["fail_safe"])),
    ("Corrective retries", lambda m: str(m["reliability"]["corrective_retries"])),
    ("Transient errors (LLMError)", lambda m: str(m["reliability"]["transient_errors"])),
    ("Fallback involved (any attempt)", lambda m: str(m["reliability"]["fallback_involved"])),
    ("Final result served by fallback", lambda m: str(m["reliability"]["served_by_fallback"])),
    ("Fallback cost (USD)", lambda m: f'${m["reliability"]["fallback_cost_usd"]:.6f}'),
    ("  same tokens at primary rates", lambda m: f'${m["reliability"]["fallback_tokens_at_primary_rates_usd"]:.6f}'),
    ("  saving from using fallback", lambda m: f'${m["reliability"]["fallback_saving_usd"]:.6f}'),
]


def print_report(out, header):
    versions = list(out["versions"])
    print(header)
    print("=" * len(header))
    print(f"{'metric':<38}" + "".join(f"{v:>22}" for v in versions))
    print("-" * (38 + 22 * len(versions)))
    for label, fn in ROWS:
        print(f"{label:<38}" + "".join(f"{fn(out['versions'][v]['metrics']):>22}" for v in versions))

    for v in versions:
        m = out["versions"][v]["metrics"]
        print(f"\n--- {v}: confusion matrix (rows = gold, cols = predicted) ---")
        print(f"{'':<10}" + "".join(f"{t:>10}" for t in ALLOWED_TIERS))
        for g in ALLOWED_TIERS:
            print(f"{g:<10}" + "".join(f"{m['confusion_matrix'][g][p]:>10}" for p in ALLOWED_TIERS))
        print(f"--- {v}: disagreements ---")
        for x in m["mismatches"]:
            print(f"  {x['case_id']}: gold {x['gold']} -> predicted {x['pred']}  (x{x['count']})")

    for name, g in out["gates"].items():
        print(f"\n=== REGRESSION GATE {name}: {g['verdict']} ===")
        print(f"  accuracy change           : {g['accuracy_delta'] * 100:+.1f} points")
        if g["critical_fn_rate_delta"] is not None:
            print(f"  Critical FN rate change   : {g['critical_fn_rate_delta'] * 100:+.1f} points")
        print(f"  avg cost/case change      : ${g['avg_cost_delta_usd']:+.6f}")
        print(f"  weighted cost/case change : {g['weighted_cost_delta']:+.2f}")
        for r in g["reasons"]:
            print(f"  - {r}")


def main():
    ap = argparse.ArgumentParser(description="ORCA triage offline eval")
    ap.add_argument("--cases", default="data/eval_cases.json")
    ap.add_argument("--versions", default="v1,v2", help="comma list; the first is the baseline")
    ap.add_argument("--seeds", default="42", help="comma list, e.g. 42,43,44")
    ap.add_argument("--max-primary-attempts", type=int, default=None)
    ap.add_argument("--config", default=None)
    ap.add_argument("--report", default="reports/eval_report.json")
    args = ap.parse_args()

    config = load_config(args.config)
    cases = load_eval_cases(args.cases)
    versions = [v.strip() for v in args.versions.split(",") if v.strip()]
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    mpa = args.max_primary_attempts or config.get("client", {}).get("max_primary_attempts")

    out = evaluate(config, cases, versions, seeds, args.max_primary_attempts)

    print_report(out, f"ORCA eval | cases={len(cases)} seeds={seeds} "
                      f"runs/version={len(cases) * len(seeds)} max_primary_attempts={mpa}")

    report = {
        "settings": {"cases": args.cases, "versions": versions, "seeds": seeds,
                     "max_primary_attempts": mpa},
        "gates": out["gates"],
        "versions": {v: {"metrics": d["metrics"], "results": [asdict(r) for r in d["results"]]}
                     for v, d in out["versions"].items()},
    }
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(f"\nreport written to {args.report}")


if __name__ == "__main__":
    main()