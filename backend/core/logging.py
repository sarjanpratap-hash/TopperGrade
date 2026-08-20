"""
backend/core/logging.py

Structured, production-ready logging for TopperGrade.

Design
------
• In development (ENVIRONMENT=development): colourised human-readable format.
• In production  (ENVIRONMENT=production):  JSON-lines format consumable by
  AWS CloudWatch Logs, ELK (Elasticsearch + Logstash + Kibana), and Datadog.

Log fields (JSON mode)
----------------------
  timestamp   ISO-8601 UTC
  level       DEBUG | INFO | WARNING | ERROR | CRITICAL
  logger      module path e.g. "toppergrade.api.auth"
  message     human-readable description
  request_id  UUID from X-Request-Id middleware (if present in context)
  user_id     authenticated user UUID (if present in context)
  duration_ms float — request processing time
  event       categorised audit event type (upload, login, grade, export, …)
  extra       arbitrary structured metadata

Usage
-----
    from core.logging import get_logger, bind_request_context

    logger = get_logger(__name__)
    logger.info("File uploaded", extra={"event": "upload", "file_id": str(fid)})

    # In FastAPI middleware — bind per-request context once, used everywhere
    bind_request_context(request_id="…", user_id="…")
"""

import logging
import os
import sys
import time
from contextvars import ContextVar
from typing import Any, Optional

# ─── Context vars (per-async-task, not per-thread) ────────────────────────────
# These are set once per request in the FastAPI middleware and automatically
# propagated to every logger call within the same async context.

_ctx_request_id: ContextVar[Optional[str]] = ContextVar("request_id", default=None)
_ctx_user_id:    ContextVar[Optional[str]] = ContextVar("user_id",    default=None)


def bind_request_context(
    *,
    request_id: Optional[str] = None,
    user_id:    Optional[str] = None,
) -> None:
    """
    Bind per-request fields to the current async context.
    Call this once in the request-ID middleware, before `call_next()`.
    """
    if request_id:
        _ctx_request_id.set(request_id)
    if user_id:
        _ctx_user_id.set(user_id)


def clear_request_context() -> None:
    _ctx_request_id.set(None)
    _ctx_user_id.set(None)


# ─── JSON formatter ───────────────────────────────────────────────────────────

class _JsonFormatter(logging.Formatter):
    """
    Emit one JSON object per log line.
    Each line is valid JSON and contains all structured fields.
    Designed for CloudWatch Logs Insights / Kibana queries.
    """

    def format(self, record: logging.LogRecord) -> str:  # type: ignore[override]
        import json

        payload: dict[str, Any] = {
            "timestamp":  self.formatTime(record, datefmt="%Y-%m-%dT%H:%M:%S.%f+00:00"),
            "level":      record.levelname,
            "logger":     record.name,
            "message":    record.getMessage(),
        }

        # ── Contextual fields ─────────────────────────────────────────────────
        req_id = _ctx_request_id.get()
        usr_id = _ctx_user_id.get()
        if req_id:
            payload["request_id"] = req_id
        if usr_id:
            payload["user_id"] = usr_id

        # ── Extra structured fields passed via logger.info(…, extra={…}) ──────
        skip = {
            "message", "args", "asctime", "created", "exc_info", "exc_text",
            "filename", "funcName", "id", "levelname", "levelno", "lineno",
            "module", "msecs", "msg", "name", "pathname", "process",
            "processName", "relativeCreated", "stack_info", "thread", "threadName",
        }
        extra: dict[str, Any] = {k: v for k, v in record.__dict__.items() if k not in skip}
        if extra:
            payload["extra"] = extra

        # ── Exception info ────────────────────────────────────────────────────
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack_info"] = self.formatStack(record.stack_info)

        # ── Source location (only in DEBUG / test) ────────────────────────────
        if record.levelno == logging.DEBUG:
            payload["location"] = f"{record.pathname}:{record.lineno}"

        return json.dumps(payload, ensure_ascii=False, default=str)


# ─── Coloured dev formatter ───────────────────────────────────────────────────

class _ColourFormatter(logging.Formatter):
    """ANSI-coloured formatter for local development."""

    _COLOURS = {
        logging.DEBUG:    "\033[36m",    # Cyan
        logging.INFO:     "\033[32m",    # Green
        logging.WARNING:  "\033[33m",    # Yellow
        logging.ERROR:    "\033[31m",    # Red
        logging.CRITICAL: "\033[41;97m", # White on Red
    }
    _RESET = "\033[0m"

    def format(self, record: logging.LogRecord) -> str:
        colour = self._COLOURS.get(record.levelno, "")
        reset  = self._RESET
        req_id = _ctx_request_id.get() or ""
        req_part = f" [{req_id[:8]}]" if req_id else ""

        fmt = (
            f"{colour}%(asctime)s | %(levelname)-8s{reset}"
            f"{req_part} | %(name)s:%(lineno)d | %(message)s"
        )
        formatter = logging.Formatter(fmt, datefmt="%H:%M:%S")
        return formatter.format(record)


# ─── Setup ────────────────────────────────────────────────────────────────────

def configure_logging() -> None:
    """
    Configure the root logger.

    Call once at application startup (in main.py lifespan or via pydantic-settings
    validator).  Idempotent — safe to call multiple times.

    Behaviour:
      ENVIRONMENT=production  → JSON to stdout
      ENVIRONMENT=development → Colour text to stdout
    """
    env       = os.getenv("ENVIRONMENT", "production").lower()
    log_level = os.getenv("LOG_LEVEL",   "INFO").upper()

    root = logging.getLogger()
    if root.handlers:
        # Already configured — skip (handles gunicorn --preload multi-process)
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(log_level)

    if env == "development":
        handler.setFormatter(_ColourFormatter())
    else:
        handler.setFormatter(_JsonFormatter())

    root.setLevel(log_level)
    root.addHandler(handler)

    # ── Silence noisy third-party loggers ─────────────────────────────────────
    for noisy in (
        "uvicorn.access",
        "sqlalchemy.engine",
        "sqlalchemy.pool",
        "httpx",
        "httpcore",
        "paddleocr",
        "ppocr",
        "celery.utils.functional",
        "filelock",
        "PIL",
    ):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """
    Return a logger prefixed with "toppergrade." for easy filtering.

    Example:
        logger = get_logger(__name__)
        # → logging.getLogger("toppergrade.backend.api.auth")
    """
    prefix = "toppergrade."
    if not name.startswith(prefix):
        name = prefix + name.lstrip(".")
    return logging.getLogger(name)


# ─── Audit log helpers ────────────────────────────────────────────────────────

_audit = get_logger("audit")


def audit_log(
    event:    str,
    user_id:  Optional[str] = None,
    **kwargs: Any,
) -> None:
    """
    Write a structured audit event.

    Parameters
    ----------
    event    : categorised event name, e.g. "login.success", "upload.file",
               "grade.completed", "export.excel", "admin.user_deleted"
    user_id  : the user who triggered the event (if known)
    **kwargs : arbitrary structured metadata (file_id, exam_id, ip, etc.)
    """
    _audit.info(
        event,
        extra={
            "event":    event,
            "user_id":  user_id or _ctx_user_id.get(),
            **kwargs,
        },
    )


# ─── Performance timer context manager ───────────────────────────────────────

class timer:
    """
    Context manager that logs the elapsed time of the wrapped block.

    Usage:
        with timer("ocr.process", logger=logger, file_id=str(fid)):
            result = await ocr_service.process(file)
    """

    def __init__(self, operation: str, logger: Optional[logging.Logger] = None, **kwargs: Any):
        self._op     = operation
        self._log    = logger or get_logger("timer")
        self._kwargs = kwargs
        self._start: float = 0.0

    def __enter__(self) -> "timer":
        self._start = time.perf_counter()
        return self

    def __exit__(self, *_: Any) -> None:
        elapsed_ms = round((time.perf_counter() - self._start) * 1000, 2)
        self._log.info(
            "%s completed in %.2f ms",
            self._op,
            elapsed_ms,
            extra={"operation": self._op, "duration_ms": elapsed_ms, **self._kwargs},
        )
