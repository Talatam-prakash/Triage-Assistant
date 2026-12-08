from app.providers.fake_llm import FakeLLMProvider
from app.providers.llm_client import LLMClient
from app.triage.assistant import TriageAssistant
from app.triage.safety_net import apply_v2_safety_net
from app.triage.schemas import ModelOutput
from app.utils.audit import AuditLog

NOTE_002 = "Client missed last two scheduled check-ins. Neighbor reports client has not been seen in 5 days."
NOTE_008 = "Client appeared distressed during call, reported family conflict and asked for a follow-up next week."


def test_v2_net_raises_but_never_lowers():
    low = ModelOutput("Low", ["x"], [], 0.7)
    out, why = apply_v2_safety_net("Neighbor reports client has not been seen in 5 days", low)
    assert out.urgency_tier == "High" and why == ["v2_safety_net"]
    assert {"needs_review", "safety_net_escalated"} <= set(out.flags)

    crit = ModelOutput("Critical", ["x"], [], 0.7)
    assert apply_v2_safety_net("has not been seen", crit)[0].urgency_tier == "Critical"


def test_net_does_nothing_without_a_trigger():
    low = ModelOutput("Low", ["x"], [], 0.7)
    out, why = apply_v2_safety_net("Routine follow-up call completed.", low)
    assert out == low and why == []


def _assistant(tmp_path, version):
    client = LLMClient(FakeLLMProvider("p"), FakeLLMProvider("f"), sleep=lambda s: None)
    return TriageAssistant(client, AuditLog(tmp_path / f"{version}.jsonl"), prompt_version=version)


def test_v2_changes_the_outcome_v1_does_not(tmp_path):
    v1 = _assistant(tmp_path, "v1").triage("CASE-002", NOTE_002)
    v2 = _assistant(tmp_path, "v2").triage("CASE-002", NOTE_002)
    assert v1.urgency_tier == "Low" and v1.requires_human_review is False   # the miss
    assert v2.urgency_tier == "High" and v2.requires_human_review is True   # caught by the net
    assert "safety_net_escalated" in v2.flags

    assert _assistant(tmp_path, "v2").triage("CASE-008", NOTE_008).urgency_tier == "Medium"