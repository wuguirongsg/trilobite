import json

from tlb_agent.tools.logs import read_log_entries, read_logs


def _write(tmp_path, source: str, entries: list[dict]) -> None:
    path = tmp_path / "logs" / source / "trilobite.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(json.dumps(entry) + "\n")


def _entry(ts: str, level: str, source: str, message: str, logger: str = "x") -> dict:
    return {
        "schema_version": 1,
        "ts": ts,
        "level": level,
        "source": source,
        "logger": logger,
        "message": message,
    }


def test_read_log_entries_filters_by_source_level_pattern_and_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    _write(tmp_path, "sidecar", [
        _entry("2026-09-15T10:00:00+0800", "INFO", "sidecar", "hello"),
        _entry("2026-09-15T10:01:00+0800", "ERROR", "sidecar", "boom"),
    ])
    _write(tmp_path, "ui", [
        _entry("2026-09-15T10:02:00+0800", "WARNING", "ui", "ui warn"),
    ])

    assert len(read_log_entries()) == 3
    assert len(read_log_entries(source="ui")) == 1
    assert [e["message"] for e in read_log_entries(level="error")] == ["boom"]
    assert read_log_entries(pattern="ui war")[0]["message"] == "ui warn"

    newest = read_log_entries(limit=1)
    assert len(newest) == 1
    assert newest[0]["message"] == "ui warn"


def test_read_logs_tool_returns_bounded_text(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    _write(tmp_path, "sidecar", [
        _entry("2026-09-15T10:00:00+0800", "ERROR", "sidecar", "boom"),
    ])

    output = read_logs.invoke({"level": "error"})

    assert "boom" in output
    assert "返回 1 条" in output
