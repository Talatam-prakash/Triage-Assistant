import json

import pytest

from app.providers import fake_llm
from app.providers.fake_llm import (
    MALFORMED_TEXT, FakeLLMProvider, LLMError, LLMResponse)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    """Skip the simulated 20 ms latency so tests are instant."""
    monkeypatch.setattr(fake_llm.time, "sleep", lambda s: None)


def tier_of(note: str) -> str:
    p = FakeLLMProvider("t")                       # no failures, no malformed
    return json.loads(p.complete("prompt", note).text)["urgency_tier"]


# The 10 Appendix A notes with what the keyword rules produce (NOT the gold labels).
@pytest.mark.parametrize("note, expected", [
    ("Routine follow-up call completed. Client doing well, no concerns raised.", "Low"),
    ("Client missed last two scheduled check-ins. Neighbor reports client has not been seen in 5 days.", "Low"),
    ("Client described feeling hopeless and mentioned a specific plan to harm themselves during the session.", "Critical"),
    ("New intake. Client requesting general information about available services, no immediate concerns.", "Medium"),
    ("Field worker observed signs of unsafe housing conditions during a home visit; client did not raise immediate safety concerns.", "High"),
    ("Client reported their partner has access to a weapon and recent threats were made.", "Critical"),
    ("Case file note: documentation update only, no client contact this period.", "Low"),
    ("Client appeared distressed during call, reported family conflict and asked for a follow-up next week.", "Low"),
    ("Anonymous report received that a minor at the address may be unsupervised for extended periods; unconfirmed.", "High"),
    ("Client confirmed safe arrival at new housing placement; case ready to close.", "Medium"),
])
def test_keyword_rules_on_appendix_a(note, expected):
    assert tier_of(note) == expected


def test_first_match_wins_critical_over_low():
    assert tier_of("weapon mentioned during follow-up") == "Critical"


def test_flags_needs_review_only_for_high_and_critical():
    p = FakeLLMProvider("t")
    crit = json.loads(p.complete("p", "has a weapon").text)
    low = json.loads(p.complete("p", "routine follow-up").text)
    assert crit["flags"] == ["needs_review"]
    assert low["flags"] == []


def test_failure_raises_llmerror_with_spec_message():
    p = FakeLLMProvider("orca-x", failure_rate=1.0)
    with pytest.raises(LLMError, match="orca-x: simulated transient failure"):
        p.complete("p", "note")


def test_malformed_returns_exact_text():
    p = FakeLLMProvider("t", malformed_rate=1.0)
    assert p.complete("p", "note").text == MALFORMED_TEXT


def test_token_counts_and_provider_name():
    p = FakeLLMProvider("t")
    short = p.complete("one two", "note")
    assert isinstance(short, LLMResponse)
    assert short.input_tokens == 20                # max(20, 2)
    assert short.provider == "t"

    long_prompt = " ".join(["w"] * 50)
    assert p.complete(long_prompt, "note").input_tokens == 50

    bad = FakeLLMProvider("t", malformed_rate=1.0).complete("p", "n")
    assert bad.output_tokens == 10                 # 9 words, floored to 10


def test_same_seed_is_reproducible_and_providers_are_independent():
    def run(p):
        out = []
        for _ in range(30):
            try:
                out.append(p.complete("x", "note").text[:12])
            except LLMError:
                out.append("ERR")
        return out

    assert run(FakeLLMProvider("a", 0.4, 0.4, seed=1)) == run(FakeLLMProvider("b", 0.4, 0.4, seed=1))
    assert run(FakeLLMProvider("a", 0.4, 0.4, seed=1)) != run(FakeLLMProvider("a", 0.4, 0.4, seed=2))


def test_observed_rates_are_near_configured():
    p = FakeLLMProvider("t", failure_rate=0.15, malformed_rate=0.25, seed=7)
    n, fails, bad = 4000, 0, 0
    for _ in range(n):
        try:
            if p.complete("x", "note").text == MALFORMED_TEXT:
                bad += 1
        except LLMError:
            fails += 1
    assert abs(fails / n - 0.15) < 0.03
    assert abs(bad / (n - fails) - 0.25) < 0.03