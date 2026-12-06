"""Run the ORCA triage pipeline on one note or a file of cases.

Examples:
  python run_triage.py --note "Client reported their partner has access to a weapon."
  python run_triage.py --cases data/eval_cases.json --prompt-version v2
  python run_triage.py --cases data/eval_cases.json --max-primary-attempts 1   # exercise the fallback
"""
import argparse
import json
import logging
import sys
from pathlib import Path

from app.config.config_loader import load_config
from app.providers.llm_client import build_client
from app.triage.assistant import TriageAssistant
from app.utils.audit import DEFAULT_AUDIT_PATH, AuditLog
from app.utils.cost_tracker import CostTracker


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="ORCA case triage assistant")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--note", help="a single case note (free text)")
    src.add_argument("--cases", help="JSON file: list of {case_id, note, ...}")
    p.add_argument("--case-id", default="adhoc-1", help="case id used with --note")
    p.add_argument("--prompt-version", default="v1", help="v1 or v2 (prompts/triage_<v>.txt)")
    p.add_argument("--config", default=None, help="path to providers.yaml (default: bundled)")
    p.add_argument("--seed", type=int, default=None, help="override config seed")
    p.add_argument("--max-primary-attempts", type=int, default=None,
                   help="override config; 1 makes the fallback fire far more often")
    p.add_argument("--audit-path", default=str(DEFAULT_AUDIT_PATH))
    p.add_argument("--verbose", action="store_true", help="show retry/fallback log lines")
    return p.parse_args()


def load_cases(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, list):
        sys.exit(f"{path}: expected a JSON list of cases")
    cases = []
    for i, item in enumerate(raw):
        case_id = item.get("case_id") or item.get("id")
        note = item.get("note") or item.get("case_note")
        if not case_id or not note:
            sys.exit(f"{path}: item {i} needs 'case_id' and 'note'")
        cases.append({"case_id": str(case_id), "note": note})
    return cases


def main() -> None:
    args = parse_args()
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(levelname)s %(message)s")

    config = load_config(args.config)
    seed = args.seed if args.seed is not None else config["seed"]
    client_kwargs = dict(config.get("client", {}))
    if args.max_primary_attempts is not None:
        client_kwargs["max_primary_attempts"] = args.max_primary_attempts

    tracker = CostTracker.from_config(config)
    client = build_client(config, seed=seed, tracker=tracker, **client_kwargs)
    audit = AuditLog(args.audit_path)
    assistant = TriageAssistant(client, audit, tracker=tracker,
                                prompt_version=args.prompt_version)

    cases = ([{"case_id": args.case_id, "note": args.note}]
             if args.note else load_cases(args.cases))

    records = [assistant.triage(c["case_id"], c["note"]) for c in cases]
    rows = audit.read_all()[-len(cases):]          # the audit lines this run just wrote

    if args.note:
        print(json.dumps(records[0].to_dict(), indent=2))
    else:
        print(f"{'case':<10}{'tier':<10}{'review':<8}{'served_by':<15}{'retry':<7}flags")
        for r, row in zip(records, rows):
            print(f"{r.case_id:<10}{r.urgency_tier:<10}{str(r.requires_human_review):<8}"
                  f"{row['served_by']:<15}{str(row['retry_happened']):<7}{','.join(r.flags)}")

    snap = tracker.snapshot("triage")
    print("\n--- run summary ---")
    print(f"prompt={args.prompt_version} seed={seed} cases={len(cases)} "
          f"max_primary_attempts={client.max_primary_attempts}")
    print(f"fail-safe results : {sum(r['outcome'] == 'fail_safe' for r in rows)}")
    print(f"corrective retries: {sum(r['retry_happened'] for r in rows)}")
    print(f"fallback involved : {sum(r['fallback_used'] for r in rows)}")
    print(f"transient errors  : {sum(r['transient_errors'] for r in rows)}")
    for name, u in snap["by_provider"].items():
        print(f"  {name}: {u['calls']} calls, {u['input_tokens']} in / "
              f"{u['output_tokens']} out, ${u['cost_usd']:.6f}")
    print(f"total cost        : ${snap['total']['cost_usd']:.6f}")
    print(f"audit log         : {args.audit_path}")


if __name__ == "__main__":
    main()