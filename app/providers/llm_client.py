import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from app.providers.fake_llm import FakeLLMProvider, LLMError, LLMResponse

logger = logging.getLogger(__name__)


@dataclass
class LLMCallResult:
    """Always returned by invoke(), never raised.

    FAIL-SAFE CONTRACT: if both providers are exhausted, `response` is None,
    `ok` is False and `served_by` is "none". Callers must check `ok` and
    escalate to a human; they must never treat this as a low-urgency result.
    """
    response: Optional[LLMResponse]
    primary_attempts: int
    fallback_attempts: int
    fallback_used: bool = False
    latency_s: float = 0.0
    errors: list[str] = field(default_factory=list)
    feature: str = "triage"

    @property
    def ok(self) -> bool:
        return self.response is not None

    @property
    def served_by(self) -> str:
        return self.response.provider if self.response else "none"


class LLMClient:
    def __init__(
        self,
        primary,                       # any object with .complete(prompt, case_note)
        fallback,
        max_primary_attempts: int = 3,
        max_fallback_attempts: int = 1,
        base_backoff_s: float = 0.1,
        backoff_factor: float = 2.0,
        tracker=None,                  # optional: object with .record(feature, response)
        sleep: Callable[[float], None] = time.sleep,   # injectable for fast tests
    ):
        self.primary = primary
        self.fallback = fallback
        self.max_primary_attempts = max_primary_attempts
        self.max_fallback_attempts = max_fallback_attempts
        self.base_backoff_s = base_backoff_s
        self.backoff_factor = backoff_factor
        self.tracker = tracker
        self._sleep = sleep

    def invoke(self, prompt: str, case_note: str, feature: str = "triage") -> LLMCallResult:
        start = time.perf_counter()
        errors: list[str] = []

        response, p_attempts = self._attempt(
                                    self.primary, prompt, case_note, self.max_primary_attempts, errors)
        f_attempts = 0
        fallback_used = False

        if response is None:
            logger.warning("Primary exhausted after %d attempts; using fallback", p_attempts)
            fallback_used = True
            response, f_attempts = self._attempt(
                self.fallback, prompt, case_note, self.max_fallback_attempts, errors)

        if response is None:
            logger.error("Both providers exhausted; returning fail-safe result")
        elif self.tracker is not None:
            self.tracker.record(feature, response)

        return LLMCallResult(
            response=response,
            primary_attempts=p_attempts,
            fallback_attempts=f_attempts,
            fallback_used=fallback_used,
            latency_s=time.perf_counter() - start,
            errors=errors,
            feature=feature,
        )

    def _attempt(self, provider, prompt, case_note, max_attempts, errors):
        """Retry ONLY on LLMError, with exponential backoff.
        Returns (response or None, attempts_made)."""
        for attempt in range(1, max_attempts + 1):
            try:
                return provider.complete(prompt, case_note), attempt
            except LLMError as e:
                errors.append(str(e))
                logger.info("%s", e)
                if attempt < max_attempts:     # no sleep after the final failure
                    self._sleep(self.base_backoff_s * self.backoff_factor ** (attempt - 1))
        return None, max_attempts


def build_client(config: dict, seed: int = 42, **client_kwargs) -> LLMClient:
    """Build the client from the loaded YAML config (no import-time side effects)."""
    p, f = config["providers"]["primary"], config["providers"]["fallback"]
    primary = FakeLLMProvider(p["name"], p["failure_rate"], p["malformed_rate"], seed)
    fallback = FakeLLMProvider(f["name"], f["failure_rate"], f["malformed_rate"], seed + 1)
    return LLMClient(primary, fallback, **client_kwargs)