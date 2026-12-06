from collections import defaultdict
from dataclasses import dataclass


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class CostTracker:
    """Per-feature, per-provider token and cost accounting.

    Pass it to LLMClient(tracker=...). The client calls record() once per
    successful provider response. Every returned response is billed, even if
    triage validation later rejects its content.
    """

    def __init__(self, rates: dict[str, tuple[float, float]]):
        # rates: provider name -> (input $/1M tokens, output $/1M tokens)
        self.rates = rates
        self._usage: dict[str, dict[str, Usage]] = defaultdict(
            lambda: defaultdict(Usage))

    @classmethod
    def from_config(cls, config: dict) -> "CostTracker":
        rates = {
            p["name"]: (p["input_cost_per_1m"], p["output_cost_per_1m"])
            for p in config["providers"].values()
        }
        return cls(rates)

    def cost_of(self, provider: str, input_tokens: int, output_tokens: int) -> float:
        in_rate, out_rate = self.rates[provider]
        return (input_tokens * in_rate + output_tokens * out_rate) / 1_000_000

    def record(self, feature: str, response) -> float:
        """response: LLMResponse. Returns the cost of this one call."""
        cost = self.cost_of(response.provider,
                            response.input_tokens, response.output_tokens)
        u = self._usage[feature][response.provider]
        u.calls += 1
        u.input_tokens += response.input_tokens
        u.output_tokens += response.output_tokens
        u.cost_usd += cost
        return cost

    # ---------- reporting ----------
    def by_provider(self, feature: str | None = None) -> dict[str, Usage]:
        features = [feature] if feature else list(self._usage)
        out: dict[str, Usage] = defaultdict(Usage)
        for f in features:
            for name, u in self._usage[f].items():
                agg = out[name]
                agg.calls += u.calls
                agg.input_tokens += u.input_tokens
                agg.output_tokens += u.output_tokens
                agg.cost_usd += u.cost_usd
        return dict(out)

    def total(self, feature: str | None = None) -> Usage:
        t = Usage()
        for u in self.by_provider(feature).values():
            t.calls += u.calls
            t.input_tokens += u.input_tokens
            t.output_tokens += u.output_tokens
            t.cost_usd += u.cost_usd
        return t

    def snapshot(self, feature: str | None = None) -> dict:
        """JSON-friendly summary for the eval report."""
        bp = self.by_provider(feature)
        tot = self.total(feature)
        return {
            "total": vars(tot),
            "by_provider": {k: vars(v) for k, v in bp.items()},
        }