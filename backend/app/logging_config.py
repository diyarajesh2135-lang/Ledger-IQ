"""
Centralized logging setup.

Configures a console handler (for local dev visibility) and a rotating
file handler (for persistent audit trails — important for a finance/audit
product where "what happened to this file and when" matters).
"""
import contextvars
import logging
import sys
from logging.handlers import RotatingFileHandler

from app.config import get_settings

# Correlation id of the HTTP request being handled (set by middleware in main.py).
request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")
_LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(request_id)s | %(name)s | %(message)s"


class _RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


def configure_logging() -> None:
    settings = get_settings()
    root_logger = logging.getLogger()

    # Avoid duplicate handlers if this is called more than once (e.g. under
    # uvicorn's reloader, which imports the app module twice).
    if root_logger.handlers:
        return

    root_logger.setLevel(settings.LOG_LEVEL)
    formatter = logging.Formatter(_LOG_FORMAT)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    console_handler.addFilter(_RequestIdFilter())
    root_logger.addHandler(console_handler)

    log_file = settings.LOG_DIR / "app.log"
    file_handler = RotatingFileHandler(
        log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(_RequestIdFilter())
    root_logger.addHandler(file_handler)

    # Keep third-party libraries quieter than our own app logs.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
