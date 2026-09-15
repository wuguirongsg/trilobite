import logging

from tlb_agent.autonomy import PerceptEvent
from tlb_agent.autonomy.sensors.log_errors import LogErrorSensor


def _logger(name: str, sensor: LogErrorSensor) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.handlers = [sensor]
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    return logger


def test_error_logs_form_one_deduplicated_observation():
    events: list[PerceptEvent] = []
    sensor = LogErrorSensor(ingest=events.append)
    logger = _logger("tlb.test.sensor", sensor)

    logger.error("boom %s", 1)
    logger.error("boom %s", 1)
    logger.warning("not an error")
    logger.error("different failure")

    assert len(events) == 2
    assert events[0].source == "log"
    assert events[0].kind == "error"
    assert "boom 1" in events[0].summary
    assert events[0].dedupe_key.startswith("log-error:")
    logger.handlers = []


def test_autonomy_internal_errors_are_ignored():
    events: list[PerceptEvent] = []
    sensor = LogErrorSensor(ingest=events.append)
    logger = _logger("tlb_agent.autonomy.loop", sensor)

    logger.error("internal loop error")

    assert events == []
    logger.handlers = []
