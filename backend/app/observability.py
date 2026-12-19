"""Structured log lines: `event=retry_scheduled deduction_id=7 attempt=2 ...`.

key=value (logfmt) stays readable in a terminal and is searchable and parseable
by log platforms. Pass ids and codes only: no names, emails, notes or secrets.
"""

import json
import logging
from typing import Any


def log_event(logger: logging.Logger, level: int, event: str, **fields: Any) -> None:
    pairs = " ".join(f"{key}={_format(value)}" for key, value in fields.items() if value is not None)
    logger.log(level, "%s", f"event={event} {pairs}".rstrip())


def _format(value: Any) -> str:
    text = str(value)
    # Quote anything with spaces, quotes or line breaks, so a value can't fake extra fields or lines.
    return text if text.isprintable() and not set(text) & set(' "=') else json.dumps(text)
