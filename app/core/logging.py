"""Structured logging setup with sensitive token redaction."""

import logging
import re
import sys


_SENSITIVE_PATTERNS = [
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(r"(EAA[A-Za-z0-9]{10,})"),
    re.compile(r"(gsk_[A-Za-z0-9]{10,})"),
    re.compile(r"(postgresql(?:\+\w+)?://[^:]+:)[^@]+(@)", re.IGNORECASE),
]


def redact_sensitive(text: str) -> str:
    """Mask tokens, API keys, and database passwords in log messages."""
    masked = text
    masked = _SENSITIVE_PATTERNS[0].sub(r"\1[REDACTED]", masked)
    masked = _SENSITIVE_PATTERNS[1].sub("[REDACTED_META_TOKEN]", masked)
    masked = _SENSITIVE_PATTERNS[2].sub("[REDACTED_GROQ_KEY]", masked)
    masked = _SENSITIVE_PATTERNS[3].sub(r"\1[REDACTED]\2", masked)
    return masked


class RedactingFilter(logging.Filter):
    """Logging filter that redacts secrets from formatted log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_sensitive(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_sensitive(arg) if isinstance(arg, str) else arg
                    for arg in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_sensitive(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


def setup_logging(level: str = "INFO") -> None:
    """Configure root logging with redaction filter."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    handler.addFilter(RedactingFilter())

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(numeric_level)
    root_logger.addHandler(handler)

    # Reduce noise from third-party libraries
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Return a module logger."""
    return logging.getLogger(name)
