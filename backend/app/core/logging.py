"""Logging configuration (mirrors secureops/storagehub style)."""
from __future__ import annotations

import logging
import re
import sys


def configure_logging(level: int = logging.INFO) -> None:
    """Idempotent root logger setup with a concise single-line format."""
    root = logging.getLogger()
    if root.handlers:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)-7s %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    root.addHandler(handler)
    root.setLevel(level)


# WebSocket auth rides in ``?token=<jwt>`` and the launcher claim in ``?native=``;
# uvicorn writes the request line (with query string) to its access/error logs.
_SECRET_QUERY = re.compile(r"([?&](?:token|access_token|ticket|native)=)[^&\s\"']+", re.IGNORECASE)


class RedactSecretsFilter(logging.Filter):
    """Mask credential query parameters in uvicorn request-line log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        # Keep ``args`` a tuple of the same shape: uvicorn's AccessFormatter
        # unpacks it as (client, method, path, http_version, status).
        if isinstance(record.args, tuple):
            record.args = tuple(_redact(a) if isinstance(a, str) else a for a in record.args)
        if isinstance(record.msg, str):
            record.msg = _redact(record.msg)
        return True


def _redact(text: str) -> str:
    return _SECRET_QUERY.sub(r"\1[redacted]", text)


def install_secret_redaction() -> None:
    """Idempotent: attach the filter to the loggers uvicorn logs request lines on."""
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        target = logging.getLogger(name)
        if not any(isinstance(f, RedactSecretsFilter) for f in target.filters):
            target.addFilter(RedactSecretsFilter())
