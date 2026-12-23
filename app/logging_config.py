"""Structured logging: every log record becomes one JSON object on one line."""

import json
import logging
import logging.config
from datetime import datetime, timezone

# Optional fields that we pass with logger.info(..., extra={...})
EXTRA_FIELDS = (
    "method", "path", "status", "duration_ms",
    "task_id", "student_name", "student_id",
)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in EXTRA_FIELDS:
            if hasattr(record, field):
                entry[field] = getattr(record, field)
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        # json.dumps escapes quotes and newlines, so user input cannot break the line
        return json.dumps(entry, ensure_ascii=False)


def setup_logging() -> None:
    """Send our logs and Uvicorn's logs to stdout through the same formatter."""
    logging.config.dictConfig({
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"json": {"()": JsonFormatter}},
        "handlers": {
            "stdout": {
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stdout",
                "formatter": "json",
            },
        },
        "root": {"level": "INFO", "handlers": ["stdout"]},
        "loggers": {
            # Remove Uvicorn's own text handlers; its records go to the root logger
            "uvicorn": {"level": "INFO", "handlers": [], "propagate": True},
            "uvicorn.error": {"level": "INFO", "handlers": [], "propagate": True},
            # Our middleware already logs requests, so the access log is off
            "uvicorn.access": {"level": "CRITICAL", "handlers": [], "propagate": False},
        },
    })
