import pytest

from app.providers.fake_llm import LLMError, LLMResponse
from app.providers.llm_client import LLMClient
from app.utils.cost_tracker import CostTracker


class Scripted:
    """Stub provider that replays a fixed list of outcomes (text or exception)."""
    def __init__(self, name, outcomes):
        self.name = name
        self.outcomes = list(outcomes)
        self.calls = 0

    def complete(self, prompt, case_note):
        self.calls += 1
        o = self.outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        return LLMResponse(text=o, input_tokens=100, output_tokens=50, provider=self.name)


def make(p_out, f_out, sleeps=None, **kw):
    sleep = sleeps.append if sleeps is not None else (lambda s: None)
    return LLMClient(Scripted("p", p_out), Scripted("f", f_out), sleep=sleep, **kw)


def test_primary_success_first_try():
    c = make(["ok"], [])
    r = c.invoke("prompt", "note")
    assert r.ok and r.served_by == "p"
    assert r.primary_attempts == 1 and not r.fallback_used


def test_retries_primary_then_succeeds():
    c = make([LLMError("x"), LLMError("x"), "ok"], [])
    r = c.invoke("prompt", "note")
    assert r.ok and r.served_by == "p" and not r.fallback_used
    assert r.primary_attempts == 3 and len(r.errors) == 2


def test_falls_back_when_primary_exhausted():
    c = make([LLMError("x")] * 3, ["ok"])
    r = c.invoke("prompt", "note")
    assert r.ok and r.served_by == "f" and r.fallback_used
    assert r.primary_attempts == 3 and r.fallback_attempts == 1


def test_failsafe_when_both_exhausted():
    c = make([LLMError("x")] * 3, [LLMError("y")])
    r = c.invoke("prompt", "note")                 # must NOT raise
    assert not r.ok and r.response is None and r.served_by == "none"
    assert len(r.errors) == 4


def test_backoff_is_exponential_and_skips_final_sleep():
    sleeps = []
    c = make([LLMError("x")] * 3, ["ok"], sleeps=sleeps, base_backoff_s=0.1)
    c.invoke("p", "n")
    assert sleeps == [0.1, 0.2]                    # none after the 3rd failure


def test_fallback_attempts_are_configurable():
    c = make([LLMError("x")] * 3, [LLMError("y"), "ok"], max_fallback_attempts=2)
    r = c.invoke("p", "n")
    assert r.served_by == "f" and r.fallback_attempts == 2


def test_non_transient_errors_are_not_swallowed():
    c = make([ValueError("bug")], ["ok"])
    with pytest.raises(ValueError):
        c.invoke("p", "n")


def test_tracker_records_tokens_and_cost_per_provider():
    tracker = CostTracker({"p": (3.0, 15.0), "f": (0.5, 1.5)})
    c = make(["a", LLMError("x"), LLMError("x"), LLMError("x")], ["b"], tracker=tracker)
    c.invoke("p", "n", feature="triage")           # served by p
    c.invoke("p", "n", feature="triage")           # primary exhausted -> f

    snap = tracker.snapshot("triage")
    assert snap["by_provider"]["p"]["calls"] == 1
    assert snap["by_provider"]["f"]["calls"] == 1
    assert snap["total"]["input_tokens"] == 200 and snap["total"]["output_tokens"] == 100
    # p: 100*3 + 50*15 = 1050 ; f: 100*0.5 + 50*1.5 = 125 ; per 1M
    assert snap["total"]["cost_usd"] == pytest.approx((1050 + 125) / 1_000_000)


def test_failed_calls_cost_nothing():
    tracker = CostTracker({"p": (3.0, 15.0), "f": (0.5, 1.5)})
    c = make([LLMError("x")] * 3, [LLMError("y")], tracker=tracker)
    c.invoke("p", "n")
    assert tracker.total().calls == 0 and tracker.total().cost_usd == 0