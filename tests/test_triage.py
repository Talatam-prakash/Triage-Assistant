import json

import pytest

from app.providers.fake_llm import LLMError, LLMResponse
from app.providers.llm_client import LLMClient
from app.triage.assistant import TriageAssistant
from app.utils.audit import AuditLog
from app.utils.cost_tracker import CostTracker


def js(tier, steps=None, flags=None, extra=None):
    d = {"urgency_tier": tier,
         "recommended_next_steps": steps or ["Schedule caseworker contact within 24 hours"],
         "flags": flags or [], "confidence": 0.7}
    d.update(extra or {})
    return json.dumps(d)

GOOD_LOW, GOOD_CRIT = js("Low"), js("Critical", flags=["needs_review"])
BAD = "Sure, here's the assessment: tier high, steps: contact caseworker"


class Scripted:
    def __init__(self, name, outcomes):
        self.name, self.outcomes, self.prompts = name, list(outcomes), []

    def complete(self, prompt, case_note):
        self.prompts.append(prompt)
        o = self.outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        return LLMResponse(text=o, input_tokens=100, output_tokens=50, provider=self.name)


def build(tmp_path, p_out, f_out=()):
    primary, fallback = Scripted("p", p_out), Scripted("f", f_out)
    tracker = CostTracker({"p": (3.0, 15.0), "f": (0.5, 1.5)})
    client = LLMClient(primary, fallback, tracker=tracker, sleep=lambda s: None)
    audit = AuditLog(tmp_path / "audit.jsonl")
    return TriageAssistant(client, audit, tracker=tracker), primary, audit


def test_happy_path_low_does_not_require_review(tmp_path):
    a, _, audit = build(tmp_path, [GOOD_LOW])
    r = a.triage("c1", "routine follow-up")
    assert r.urgency_tier == "Low" and r.case_id == "c1"
    assert r.requires_human_review is False
    row = audit.read_all()[0]
    assert row["outcome"] == "ok" and row["retry_happened"] is False and row["served_by"] == "p"


def test_critical_override_holds_even_if_model_says_false(tmp_path):
    a, _, audit = build(tmp_path, [js("Critical", extra={"requires_human_review": False})])
    r = a.triage("c3", "plan to harm")
    assert r.requires_human_review is True
    assert audit.read_all()[0]["guardrail_reasons"] == ["critical_override"]


def test_disallowed_language_is_passed_through_and_flagged(tmp_path):
    steps = ["Diagnose the client's condition", "Verify safety"]
    a, _, audit = build(tmp_path, [js("Medium", steps=steps)])
    r = a.triage("c8", "note")
    assert r.recommended_next_steps == steps              # unchanged
    assert r.requires_human_review is True
    assert {"needs_review", "guardrail_flagged"} <= set(r.flags)
    row = audit.read_all()[0]
    assert row["guardrail_intervened"] and row["guardrail_matches"][0]["term"] == "diagnose"


def test_corrective_retry_recovers_from_invalid_output(tmp_path):
    a, primary, audit = build(tmp_path, [BAD, GOOD_LOW])
    r = a.triage("c1", "note")
    assert r.urgency_tier == "Low" and len(primary.prompts) == 2
    row = audit.read_all()[0]
    assert row["retry_happened"] is True and row["outcome"] == "ok"
    assert [x["valid"] for x in row["raw_outputs"]] == [False, True]


def test_corrective_prompt_includes_previous_reply_and_problems(tmp_path):
    a, primary, _ = build(tmp_path, [BAD, GOOD_LOW])
    a.triage("c1", "note")
    assert BAD in primary.prompts[1] and "not valid JSON" in primary.prompts[1]
    assert primary.prompts[0] == a.base_prompt             # first call uses the clean prompt


def test_fail_safe_after_three_invalid_outputs(tmp_path):
    a, primary, audit = build(tmp_path, [BAD, BAD, BAD])
    r = a.triage("c3", "note")
    assert len(primary.prompts) == 3                       # 1 + 2 corrective retries, then stop
    assert r.urgency_tier == "High" and r.requires_human_review is True
    assert "triage_failed" in r.flags
    row = audit.read_all()[0]
    assert row["outcome"] == "fail_safe" and row["served_by"] == "none"


def test_providers_exhausted_fails_safe_without_content_retry(tmp_path):
    a, primary, audit = build(tmp_path, [LLMError("x")] * 3, [LLMError("y")])
    r = a.triage("c1", "note")
    assert r.urgency_tier == "High" and r.requires_human_review is True
    row = audit.read_all()[0]
    assert row["outcome"] == "fail_safe" and row["retry_happened"] is False
    assert row["transient_errors"] == 4 and row["cost_usd"] == 0


def test_fallback_result_always_requires_human_review(tmp_path):
    a, _, audit = build(tmp_path, [LLMError("x")] * 3, [GOOD_LOW])
    r = a.triage("c1", "note")
    assert r.urgency_tier == "Low" and r.requires_human_review is True
    assert {"needs_review", "served_by_fallback"} <= set(r.flags)
    row = audit.read_all()[0]
    assert row["served_by"] == "f" and row["fallback_used"] is True
    assert "fallback_review" in row["guardrail_reasons"]


def test_primary_result_is_not_flagged_as_fallback(tmp_path):
    a, _, _ = build(tmp_path, [GOOD_LOW])
    assert "served_by_fallback" not in a.triage("c1", "note").flags


def test_audit_counts_tokens_and_cost_across_all_attempts(tmp_path):
    a, _, audit = build(tmp_path, [BAD, GOOD_LOW])
    a.triage("c1", "note")
    row = audit.read_all()[0]
    assert row["provider_calls"] == 2
    assert row["input_tokens"] == 200 and row["output_tokens"] == 100
    assert row["cost_usd"] == pytest.approx(2 * 1050 / 1_000_000)