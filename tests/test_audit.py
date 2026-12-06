from app.utils.audit import AuditLog, AuditRecord


def test_write_and_read_roundtrip(tmp_path):
    log = AuditLog(tmp_path / "logs" / "audit.jsonl")   # parent dir is created
    log.write(AuditRecord(
        case_id="case-3", prompt_version="v1",
        raw_outputs=[{"text": "Sure, here's...", "served_by": "orca-fallback",
                      "valid": False, "problems": ["output is not valid JSON"]}],
        retry_happened=True, guardrail_intervened=True,
        guardrail_reasons=["critical_override"],
    ))
    log.write(AuditRecord(case_id="case-4", prompt_version="v1"))

    rows = log.read_all()
    assert [r["case_id"] for r in rows] == ["case-3", "case-4"]   # append order kept
    r = rows[0]
    for key in ("case_id", "raw_outputs", "validated_output", "retry_happened",
                "guardrail_intervened", "timestamp"):             # fields the brief names
        assert key in r
    assert r["retry_happened"] is True
    assert r["raw_outputs"][0]["served_by"] == "orca-fallback"


def test_each_record_is_one_line(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    log.write(AuditRecord(case_id="x", prompt_version="v1",
                          raw_outputs=[{"text": "line1\nline2"}]))   # newline inside a value
    assert len(log.path.read_text().strip().splitlines()) == 1


def test_read_all_on_missing_file_is_empty(tmp_path):
    assert AuditLog(tmp_path / "none.jsonl").read_all() == []