import json
import logging

from tlb_agent.core.observability import (
    REDACTED,
    SCHEMA_VERSION,
    JsonlFormatter,
    build_handler,
    configure_logging,
    log_file_path,
    redact_text,
)


def test_redact_text_masks_secrets() -> None:
    text = (
        "api_key: sk-abcdefgh12345 "
        "Authorization: Bearer abc.def.ghi "
        "token=xyz password: hunter2"
    )
    redacted = redact_text(text)
    assert "sk-abcdefgh12345" not in redacted
    assert "abc.def.ghi" not in redacted
    assert "hunter2" not in redacted
    assert REDACTED in redacted


def test_jsonl_formatter_emits_required_fields() -> None:
    formatter = JsonlFormatter()
    record = logging.LogRecord(
        "tlb.test", logging.WARNING, __file__, 1, "hello %s", ("world",), None
    )
    record.source = "sidecar"
    record.run_id = "r1"

    payload = json.loads(formatter.format(record))

    assert payload["schema_version"] == SCHEMA_VERSION
    assert payload["level"] == "WARNING"
    assert payload["source"] == "sidecar"
    assert payload["logger"] == "tlb.test"
    assert payload["message"] == "hello world"
    assert payload["run_id"] == "r1"
    assert "ts" in payload


def test_jsonl_formatter_redacts_messages() -> None:
    formatter = JsonlFormatter()
    record = logging.LogRecord(
        "tlb.test", logging.ERROR, __file__, 1, "failed with api_key=secretvalue", (), None
    )
    payload = json.loads(formatter.format(record))
    assert "secretvalue" not in payload["message"]
    assert REDACTED in payload["message"]


def test_build_handler_rotates_and_bounds_size(tmp_path) -> None:
    path = tmp_path / "sidecar" / "trilobite.jsonl"
    handler = build_handler(path, max_bytes=300, backup_count=2)
    logger = logging.getLogger("tlb-test-rotate")
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for index in range(40):
        logger.info("record %d %s", index, "x" * 40)
    handler.close()

    files = sorted((tmp_path / "sidecar").glob("trilobite.jsonl*"))
    assert len(files) >= 2
    assert sum(item.stat().st_size for item in files) <= 300 * 4
    logger.handlers = []


def test_log_file_path_uses_data_root(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    assert log_file_path("sidecar") == tmp_path / "logs" / "sidecar" / "trilobite.jsonl"


def test_configure_logging_captures_uvicorn(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    handler = configure_logging("sidecar")
    try:
        logging.getLogger("uvicorn.error").warning("boom")
        handler.flush()
        path = tmp_path / "logs" / "sidecar" / "trilobite.jsonl"
        lines = path.read_text(encoding="utf-8").strip().splitlines()
        payload = json.loads(lines[-1])
        assert payload["source"] == "sidecar"
        assert payload["logger"] == "uvicorn.error"
        assert payload["message"] == "boom"
    finally:
        logging.getLogger().handlers = []
        logging.getLogger("uvicorn.error").handlers = []
        logging.getLogger("uvicorn.access").handlers = []
        logging.getLogger("uvicorn").handlers = []
