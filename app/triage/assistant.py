from dataclasses import replace
from pathlib import Path

from app.triage.guardrails import apply_guardrails
from app.triage.schemas import (
    SchemaError, TriageRecord, fail_safe_record, validate_model_output)
from app.utils.audit import AuditLog, AuditRecord
from app.triage.safety_net import apply_v2_safety_net

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"


def load_prompt(version: str, prompts_dir: Path = PROMPTS_DIR) -> str:
    path = Path(prompts_dir) / f"triage_{version}.txt"
    return path.read_text(encoding="utf-8").strip()


def build_corrective_prompt(base_prompt: str, previous_raw: str, problems: list[str]) -> str:
    bullets = "\n".join(f"- {p}" for p in problems)
    return (
        f"{base_prompt}\n\n"
        "Your previous response was rejected by the validator.\n"
        f"Previous reply:\n{previous_raw}\n"
        f"Problems found:\n{bullets}\n"
        "Reply again with ONLY the corrected JSON object and no other text."
    )


def apply_provider_trust(record: TriageRecord, served_by_fallback: bool):
    """Policy: a result served by the fallback ALWAYS requires human review.
    Returns (record, reasons). Kept separate so the policy is easy to find,
    change or remove."""
    if not served_by_fallback:
        return record, []
    flags = list(record.flags)
    for f in ("needs_review", "served_by_fallback"):
        if f not in flags:
            flags.append(f)
    return replace(record, flags=flags, requires_human_review=True), ["fallback_review"]


class TriageAssistant:
    def __init__(self, client, audit: AuditLog, tracker=None,
                 prompt_version: str = "v1", prompts_dir: Path = PROMPTS_DIR,
                 max_corrective_retries: int = 2):
        self.client = client
        self.audit = audit
        self.tracker = tracker                 # only used to price each response in the audit
        self.prompt_version = prompt_version
        self.base_prompt = load_prompt(prompt_version, prompts_dir)
        self.max_corrective_retries = max_corrective_retries

    # ---------- public ----------
    def triage(self, case_id: str, case_note: str) -> TriageRecord:
        audit = AuditRecord(case_id=case_id, prompt_version=self.prompt_version)
        record = self._run(case_id, case_note, audit)
        audit.validated_output = record.to_dict()
        self.audit.write(audit)
        return record

    # ---------- internals ----------
    def _run(self, case_id: str, case_note: str, audit: AuditRecord) -> TriageRecord:
        prompt = self.base_prompt
        accepted, accepted_via_fallback = None, False

        for attempt in range(self.max_corrective_retries + 1):
            result = self.client.invoke(prompt, case_note, feature="triage")
            audit.transient_errors += len(result.errors)

            if not result.ok:   # client already retried and used the fallback
                return self._fail(audit, case_id,
                                  "all providers exhausted after retries")

            resp = result.response
            self._account(audit, resp)
            audit.fallback_used = audit.fallback_used or result.fallback_used

            try:
                accepted = validate_model_output(resp.text)
            except SchemaError as e:
                audit.raw_outputs.append({"text": resp.text, "served_by": resp.provider,
                                          "valid": False, "problems": e.problems})
                if attempt < self.max_corrective_retries:
                    prompt = build_corrective_prompt(self.base_prompt, resp.text, e.problems)
                    audit.retry_happened = True
                continue

            audit.raw_outputs.append({"text": resp.text, "served_by": resp.provider,
                                      "valid": True, "problems": []})
            audit.served_by = resp.provider
            accepted_via_fallback = result.fallback_used
            break

        if accepted is None:
            return self._fail(
                audit, case_id,
                f"invalid output after {self.max_corrective_retries + 1} model calls")
        net_reasons = []
        if self.prompt_version == "v2":
            accepted, net_reasons = apply_v2_safety_net(case_note, accepted)

        # The model never supplies requires_human_review; code decides it.
        record = TriageRecord(
            case_id=case_id,
            urgency_tier=accepted.urgency_tier,
            recommended_next_steps=accepted.recommended_next_steps,
            flags=accepted.flags,
            confidence=accepted.confidence,
            requires_human_review=bool(net_reasons),   # model and rule disagreed: a human looks
        )
        record, trust_reasons = apply_provider_trust(record, accepted_via_fallback)
        g = apply_guardrails(record)

        audit.guardrail_reasons = net_reasons + trust_reasons + g.reasons
        audit.guardrail_matches = g.matches
        audit.guardrail_intervened = bool(audit.guardrail_reasons)
        return g.record

    def _account(self, audit: AuditRecord, resp) -> None:
        audit.provider_calls += 1
        audit.input_tokens += resp.input_tokens
        audit.output_tokens += resp.output_tokens
        if self.tracker is not None:
            audit.cost_usd += self.tracker.cost_of(
                resp.provider, resp.input_tokens, resp.output_tokens)

    @staticmethod
    def _fail(audit: AuditRecord, case_id: str, reason: str) -> TriageRecord:
        audit.outcome = "fail_safe"
        audit.fail_reason = reason
        audit.served_by = "none"
        return fail_safe_record(case_id, reason)