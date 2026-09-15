"""Unified JSONL logging contract for the sidecar.

The Rust host mirrors the same directory layout, JSONL schema, redaction and
rotation constants so all three layers (host/sidecar/ui) produce comparable
records under ``<data root>/logs``.
"""

from __future__ import annotations

import json
import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

from tlb_agent.core.paths import data_root

SCHEMA_VERSION = 1
SOURCES = ("host", "sidecar", "ui")
LOG_FILE_NAME = "trilobite.jsonl"
MAX_BYTES = 5 * 1024 * 1024
BACKUP_COUNT = 5
REDACTED = "[REDACTED]"

CORRELATION_FIELDS = (
    "session_id",
    "run_id",
    "conversation_id",
    "project_id",
    "generation_id",
    "event",
)

_REDACT_PATTERNS = (
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]+"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),
    re.compile(
        r"(?i)\b(api[_-]?key|apikey|authorization|access[_-]?token|refresh[_-]?token|"
        r"token|password|passwd|secret)\b\s*[:=]\s*\S+"
    ),
)


def redact_text(text: str) -> str:
    redacted = text
    for pattern in _REDACT_PATTERNS:
        redacted = pattern.sub(REDACTED, redacted)
    return redacted


def redact_value(value: object) -> object:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {str(key): redact_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_value(item) for item in value]
    return value


def logs_root() -> Path:
    return data_root() / "logs"


def log_file_path(source: str) -> Path:
    return logs_root() / source / LOG_FILE_NAME


class JsonlFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "schema_version": SCHEMA_VERSION,
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "source": getattr(record, "source", "sidecar"),
            "logger": record.name,
            "message": redact_text(record.getMessage()),
        }
        for field in CORRELATION_FIELDS:
            value = getattr(record, field, None)
            if value:
                payload[field] = redact_value(value)
        if record.exc_info:
            payload["exc"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def build_handler(
    path: Path,
    *,
    max_bytes: int = MAX_BYTES,
    backup_count: int = BACKUP_COUNT,
) -> RotatingFileHandler:
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        path,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
    )
    handler.setFormatter(JsonlFormatter())
    return handler


def correlation(**fields: object) -> dict[str, object]:
    """Build ``extra=`` for a log call, dropping empty correlation values."""
    return {key: value for key, value in fields.items() if key in CORRELATION_FIELDS and value}


def configure_logging(
    source: str = "sidecar",
    level: int = logging.INFO,
    *,
    root: Path | None = None,
) -> RotatingFileHandler:
    """Route the root logger and uvicorn loggers to the JSONL file handler.

    Uvicorn must be started with ``log_config=None`` so it does not replace these
    handlers with its own text configuration.
    """
    handler = build_handler((root or logs_root()) / source / LOG_FILE_NAME)
    handler.setLevel(level)

    root_logger = logging.getLogger()
    root_logger.handlers = [handler]
    root_logger.setLevel(level)

    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers = [handler]
        uvicorn_logger.propagate = False
        uvicorn_logger.setLevel(level)
    return handler
