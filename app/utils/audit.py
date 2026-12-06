import json
import threading
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_AUDIT_PATH = Path("logs") / "audit.jsonl"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@dataclass
class AuditRecord:
    case_id: str                                  # input note id
    prompt_version: str                           # "v1" / "v2"
    raw_outputs: list[dict] = field(default_factory=list)
    # one dict per model attempt, e.g.
    # {"text": ..., "served_by": "orca-primary", "valid": False, "problems": [...]}
    validated_output: dict | None = None          # final TriageRecord as dict
    outcome: str = "ok"                           # "ok" | "fail_safe"
    fail_reason: str | None = None
    retry_happened: bool = False                  # corrective re-prompt used?
    guardrail_intervened: bool = False
    guardrail_reasons: list[str] = field(default_factory=list)
    guardrail_matches: list[dict] = field(default_factory=list)
    served_by: str = "none"                       # provider behind the final output
    fallback_used: bool = False                   # was the fallback used on ANY attempt?
    provider_calls: int = 0                       # successful provider responses (billed)
    transient_errors: int = 0                     # LLMErrors seen across all attempts
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    timestamp: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict:
        return asdict(self)


class AuditLog:
    """Append-only JSONL audit trail. Thread-safe; one line per triage call."""

    def __init__(self, path: str | Path = DEFAULT_AUDIT_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(self, record: AuditRecord) -> None:
        line = json.dumps(record.to_dict(), ensure_ascii=False)
        with self._lock, open(self.path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def read_all(self) -> list[dict]:
        if not self.path.exists():
            return []
        with open(self.path, "r", encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]