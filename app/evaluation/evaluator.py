import json
from pathlib import Path

from app.evaluation.metrics import CaseResult, compute_metrics, regression_gate
from app.providers.llm_client import build_client
from app.triage.assistant import TriageAssistant
from app.triage.schemas import ALLOWED_TIERS
from app.utils.audit import AuditLog
from app.utils.cost_tracker import CostTracker


def load_eval_cases(path: str | Path) -> list[dict]:
    #load the evaluation cases from a JSON file
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, list):
        raise ValueError(f"{path}: expected a JSON list")
    cases = []
    for i, item in enumerate(raw):
        cid = item.get("case_id") or item.get("id")
        note = item.get("case_note") or item.get("note")
        gold = item.get("gold_tier")
        if not cid or not note:
            raise ValueError(f"{path}: item {i} needs case_id and case_note")
        if gold not in ALLOWED_TIERS:
            raise ValueError(f"{path}: item {i} ({cid}) has invalid gold_tier {gold!r}")
        cases.append({"case_id": str(cid), "note": note, "gold_tier": gold})
    return cases


def run_version(config, cases, prompt_version, seeds, max_primary_attempts=None,
                audit_dir="logs/eval"):
    """Run every case under every seed with one prompt version."""
    results: list[CaseResult] = []
    usage: dict[str, dict] = {}

    for seed in seeds:
        tracker = CostTracker.from_config(config)
        client_kwargs = dict(config.get("client", {}))
        if max_primary_attempts is not None:
            client_kwargs["max_primary_attempts"] = max_primary_attempts
        client = build_client(config, seed=seed, tracker=tracker, **client_kwargs)

        audit_path = Path(audit_dir) / f"audit_{prompt_version}_seed{seed}.jsonl"
        if audit_path.exists():
            audit_path.unlink()                 # each run's audit file is clean
        audit = AuditLog(audit_path)

        assistant = TriageAssistant(client, audit, tracker=tracker,
                                    prompt_version=prompt_version)
        records = [assistant.triage(c["case_id"], c["note"]) for c in cases]
        rows = audit.read_all()
        assert len(rows) == len(cases), "audit log must have one line per case"

        for c, rec, row in zip(cases, records, rows):
            results.append(CaseResult(
                seed=seed, case_id=c["case_id"], gold_tier=c["gold_tier"],
                pred_tier=rec.urgency_tier,
                requires_human_review=rec.requires_human_review,
                outcome=row["outcome"], served_by=row["served_by"],
                retry_happened=row["retry_happened"], fallback_used=row["fallback_used"],
                transient_errors=row["transient_errors"], provider_calls=row["provider_calls"],
                input_tokens=row["input_tokens"], output_tokens=row["output_tokens"],
                cost_usd=row["cost_usd"]))

        for name, u in tracker.by_provider("triage").items():
            agg = usage.setdefault(name, {"calls": 0, "input_tokens": 0,
                                          "output_tokens": 0, "cost_usd": 0.0})
            for k in agg:
                agg[k] += vars(u)[k]

    return results, usage


def evaluate(config, cases, versions, seeds, max_primary_attempts=None,
             audit_dir="logs/eval") -> dict:
    rates = {p["name"]: (p["input_cost_per_1m"], p["output_cost_per_1m"])
             for p in config["providers"].values()}
    pname = config["providers"]["primary"]["name"]
    fname = config["providers"]["fallback"]["name"]

    out = {"versions": {}, "gates": {}}
    for v in versions:
        results, usage = run_version(config, cases, v, seeds, max_primary_attempts, audit_dir)
        out["versions"][v] = {
            "metrics": compute_metrics(results, usage, rates, pname, fname),
            "results": results,
        }
    baseline = versions[0]
    for v in versions[1:]:
        out["gates"][f"{baseline}->{v}"] = regression_gate(
            out["versions"][baseline]["metrics"], out["versions"][v]["metrics"])
    return out