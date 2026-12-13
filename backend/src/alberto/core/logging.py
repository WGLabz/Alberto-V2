"""Structured logging with deterministic secret redaction."""

from __future__ import annotations

import logging
import re
import sys
import threading
from collections.abc import MutableMapping
from typing import Any

import structlog

REDACTED = "[REDACTED]"
_SENSITIVE_KEY_RE = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|authorization|master[_-]?key|fernet|credential)",
    re.IGNORECASE,
)

# Runtime registry of exact secret values (populated by Vault / auth loader)
_REGISTERED_SECRETS: set[str] = set()


def register_secret_for_redaction(secret: str) -> None:
    """Register a runtime secret string so it is scrubbed from all log output."""
    if secret and len(secret) >= 6:
        _REGISTERED_SECRETS.add(secret)


def clear_registered_secrets() -> None:
    """Clear registered runtime secrets (intended for test isolation)."""
    _REGISTERED_SECRETS.clear()


def _scrub_value(value: Any) -> Any:
    if isinstance(value, str):
        scrubbed = value
        for secret in _REGISTERED_SECRETS:
            if secret in scrubbed:
                scrubbed = scrubbed.replace(secret, REDACTED)
        return scrubbed
    if isinstance(value, dict):
        return {
            k: REDACTED if _SENSITIVE_KEY_RE.search(str(k)) else _scrub_value(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_scrub_value(item) for item in value]
    return value


def redact_secrets_processor(
    _logger: Any,
    _method_name: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    """Structlog processor scrubbing sensitive keys and registered secret literals."""
    for key in list(event_dict.keys()):
        if _SENSITIVE_KEY_RE.search(str(key)):
            event_dict[key] = REDACTED
        else:
            event_dict[key] = _scrub_value(event_dict[key])
    return event_dict


class _DynamicStderrLogger:
    """PrintLogger-compatible logger that resolves current sys.stderr at write time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def msg(self, message: str) -> None:
        stream = sys.stderr
        if stream is None or getattr(stream, "closed", False):
            return
        with self._lock:
            print(message, file=stream, flush=True)

    log = debug = info = warn = warning = msg
    fatal = failure = err = error = critical = exception = msg


def _dynamic_stderr_logger_factory(*_args: Any) -> _DynamicStderrLogger:
    return _DynamicStderrLogger()


def configure_logging(level: str = "INFO", json_logs: bool = False) -> None:
    """Configure stdlib + structlog with secret redaction."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(level=numeric_level, format="%(message)s")

    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer()
        if json_logs
        else structlog.dev.ConsoleRenderer(colors=False)
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            redact_secrets_processor,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        logger_factory=_dynamic_stderr_logger_factory,
        cache_logger_on_first_use=False,
    )


def get_logger(name: str) -> structlog.typing.FilteringBoundLogger:
    """Return a bound structlog logger."""
    return structlog.get_logger(name)  # type: ignore[no-any-return]
