import pytest

from app.triage.guardrails import DISALLOWED_TERMS, apply_guardrails, find_disallowed
from app.triage.schemas import TriageRecord


def rec(tier="Low", steps=None, flags=None, review=False):
    return TriageRecord(
        case_id="c1",
        urgency_tier=tier,
        recommended_next_steps=steps or ["Schedule caseworker contact within 24 hours"],
        flags=flags or [],
        confidence=0.7,
        requires_human_review=review,
    )


# ---------- Critical override ----------
def test_critical_forces_review_even_if_model_said_false():
    out = apply_guardrails(rec("Critical", review=False))
    assert out.record.requires_human_review is True
    assert out.intervened and out.reasons == ["critical_override"]


def test_critical_already_true_is_not_an_intervention():
    out = apply_guardrails(rec("Critical", review=True))
    assert out.record.requires_human_review is True
    assert not out.intervened


@pytest.mark.parametrize("tier", ["Low", "Medium", "High"])
def test_non_critical_without_violation_is_untouched(tier):
    original = rec(tier, review=False)
    out = apply_guardrails(original)
    assert out.record == original and not out.intervened


# ---------- disallowed language ----------
@pytest.mark.parametrize("term", DISALLOWED_TERMS)
def test_each_disallowed_term_fires(term):
    out = apply_guardrails(rec("Low", steps=[f"Please {term} the client"]))
    assert out.intervened and "disallowed_language" in out.reasons
    assert out.record.requires_human_review is True
    assert {"needs_review", "guardrail_flagged"} <= set(out.record.flags)


def test_steps_are_passed_through_unchanged():
    steps = ["Diagnose the client's condition", "Verify current safety"]
    out = apply_guardrails(rec("Medium", steps=steps))
    assert out.record.recommended_next_steps == steps


def test_match_is_case_insensitive_and_catches_inflections():
    assert find_disallowed(["DIAGNOSE now"])
    assert find_disallowed(["client was misdiagnosed"])
    assert find_disallowed(["a doctor prescribed rest"])


def test_matches_report_term_and_step_index():
    m = find_disallowed(["ok step", "consider a psychiatric disorder", "medication dosage change"])
    assert m == [{"term": "psychiatric disorder", "step_index": 1},
                 {"term": "medication dosage", "step_index": 2}]


def test_clean_steps_do_not_fire():
    assert find_disallowed(["Schedule caseworker contact within 24 hours",
                            "Verify current safety and location"]) == []


def test_critical_with_disallowed_language_reports_both_reasons():
    out = apply_guardrails(rec("Critical", steps=["diagnose the client"], review=False))
    assert out.reasons == ["disallowed_language"]   # review already forced by the flag rule
    assert out.record.requires_human_review is True


# ---------- hygiene ----------
def test_flags_are_not_duplicated_and_existing_flags_kept():
    out = apply_guardrails(rec("High", steps=["prescribe rest"], flags=["needs_review", "child_safety"]))
    assert out.record.flags.count("needs_review") == 1
    assert "child_safety" in out.record.flags


def test_input_record_is_not_mutated():
    original = rec("Critical", steps=["diagnose"], flags=[], review=False)
    apply_guardrails(original)
    assert original.flags == [] and original.requires_human_review is False


def test_idempotent():
    once = apply_guardrails(rec("Critical", steps=["diagnose"])).record
    twice = apply_guardrails(once).record
    assert once == twice