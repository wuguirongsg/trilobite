"""Feed error-level logs into the autonomy reflex engine.

Bounded and de-duplicated: a repeated error only ever forms one observation,
and the sensor never triggers any external side effect.
"""

from __future__ import annotations

import hashlib
import logging
from collections import OrderedDict
from collections.abc import Callable

from tlb_agent.autonomy import PerceptEvent, get_autonomy_runtime

MAX_SEEN = 200
_SKIP_PREFIXES = ("tlb_agent.autonomy", "tlb_agent.chat_runs")


def _default_ingest(event: PerceptEvent) -> None:
    try:
        get_autonomy_runtime().ingest(event)
    except Exception:
        # Autonomy is optional; log ingestion must never break the sidecar.
        pass


class LogErrorSensor(logging.Handler):
    def __init__(self, ingest: Callable[[PerceptEvent], None] | None = None) -> None:
        super().__init__(level=logging.ERROR)
        self._ingest = ingest or _default_ingest
        self._seen: OrderedDict[str, None] = OrderedDict()

    def _dedupe_key(self, record: logging.LogRecord) -> str:
        raw = f"{record.name}:{record.getMessage()[:160]}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith(_SKIP_PREFIXES):
            return
        try:
            key = self._dedupe_key(record)
            if key in self._seen:
                return
            self._seen[key] = None
            if len(self._seen) > MAX_SEEN:
                self._seen.popitem(last=False)
            summary = f"{record.name}: {record.getMessage()[:600]}"
            self._ingest(
                PerceptEvent(
                    source="log",
                    kind="error",
                    summary=summary,
                    salience=0.9,
                    novelty=0.6,
                    confidence=0.95,
                    dedupe_key=f"log-error:{key}",
                    payload_ref=f"log:{record.name}",
                )
            )
        except Exception:
            # A sensor failure must never surface as a logging failure.
            pass


def install_log_error_sensor(logger: logging.Logger | None = None) -> LogErrorSensor:
    target = logger or logging.getLogger()
    sensor = LogErrorSensor()
    target.addHandler(sensor)
    return sensor
