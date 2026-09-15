import logging

from tlb_agent.autonomy.sensors.log_errors import LogErrorSensor
from tlb_agent.core.observability import configure_logging
from tlb_agent.tools.logs import read_log_entries


def _clear_handlers() -> None:
    for name in ("", "uvicorn", "uvicorn.error", "uvicorn.access", "tlb_agent.chat_runs"):
        logging.getLogger(name).handlers = []


def test_error_run_is_redacted_correlated_and_readable(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))

    observations = []
    sensor = LogErrorSensor(ingest=observations.append)
    handler = configure_logging("sidecar")
    logging.getLogger().addHandler(sensor)
    try:
        logging.getLogger("tlb_agent.test").error(
            "chat failed api_key=sk-abcdefgh12345",
            extra={
                "run_id": "run-xyz",
                "conversation_id": "conv-1",
                "event": "chat.run.failed",
            },
        )
        handler.flush()

        raw = (tmp_path / "logs" / "sidecar" / "trilobite.jsonl").read_text(encoding="utf-8")
        assert "sk-abcdefgh12345" not in raw
        assert "[REDACTED]" in raw

        entries = read_log_entries(source="sidecar", level="error", pattern="chat failed")
        assert entries
        assert entries[0]["run_id"] == "run-xyz"
        assert entries[0]["conversation_id"] == "conv-1"
        assert entries[0]["event"] == "chat.run.failed"

        assert any("chat failed" in event.summary for event in observations)
    finally:
        _clear_handlers()
