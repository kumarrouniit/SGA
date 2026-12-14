import json
import logging
from datetime import UTC, datetime


class JsonLogFormatter(logging.Formatter):
    _structured_fields = (
        "model",
        "effort",
        "task_category",
        "tier",
        "finding_count",
        "recommendation_count",
        "reason",
        "failure",
        "latency_ms",
        "input_tokens",
        "output_tokens",
        "cache_read_tokens",
        "cache_creation_tokens",
        "estimated_cost_usd",
        "retry_count",
        "validation_succeeded",
        "error_category",
        "escalation_count",
        "langgraph_duration_ms",
        "request_count",
        "page_count",
        "failure_count",
        "elapsed_ms",
        "worker_error_code",
        "url_sha256",
    )

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname.lower(),
            "event": getattr(record, "event", record.getMessage()),
        }
        for field in self._structured_fields:
            if hasattr(record, field):
                payload[field] = getattr(record, field)
        return json.dumps(payload, ensure_ascii=True)


class JsonLogHandler(logging.StreamHandler):
    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(JsonLogFormatter())


def configure_logging() -> None:
    logger = logging.getLogger("sga")
    if any(isinstance(handler, JsonLogHandler) for handler in logger.handlers):
        return

    logger.addHandler(JsonLogHandler())
    logger.setLevel(logging.INFO)
    logger.propagate = False
