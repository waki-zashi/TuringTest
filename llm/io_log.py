from __future__ import annotations

import json
import logging
import time
import uuid
from logging.handlers import RotatingFileHandler

from settings import LOGS_DIR

_logger = logging.getLogger("llm.io")
_logger.setLevel(logging.INFO)
_logger.propagate = False

if not _logger.handlers:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    _handler = RotatingFileHandler(
        LOGS_DIR / "llm_io.log", maxBytes=10_000_000, backupCount=5, encoding="utf-8"
    )
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(_handler)


def _write(record: dict) -> None:
    _logger.info(json.dumps(record, ensure_ascii=False))


def log_request(provider: str, model_id: str, payload: dict) -> str:
    call_id = uuid.uuid4().hex[:12]
    _write(
        {
            "id": call_id,
            "ts": time.time(),
            "type": "request",
            "provider": provider,
            "model": model_id,
            "payload": payload,
        }
    )
    return call_id


def log_response(call_id: str, provider: str, status: int, body: str) -> None:
    _write(
        {
            "id": call_id,
            "ts": time.time(),
            "type": "response",
            "provider": provider,
            "status": status,
            "body": body[:8000],
        }
    )


def log_error(call_id: str, provider: str, error: str) -> None:
    _write(
        {
            "id": call_id,
            "ts": time.time(),
            "type": "error",
            "provider": provider,
            "error": error[:2000],
        }
    )
