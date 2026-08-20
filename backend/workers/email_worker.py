"""
backend/workers/email_worker.py

Celery worker tasks for the TopperGrade email delivery pipeline.

Architecture
------------
                                            ┌──────────────────────────┐
  API  →  api/email.py                      │      Redis (broker)       │
           │                                │  Queue: tg_email_default  │
           │  EmailLog row created           │  Queue: tg_email_bulk     │
           │  (status=PENDING)               └──────────┬───────────────┘
           │                                            │
           └─► celery.apply_async()────────────────────►│
                                                        │
                                  ┌─────────────────────▼──────────────────┐
                                  │  email_worker  (this file)             │
                                  │                                        │
                                  │  send_result_email_task()              │
                                  │    ├── EmailService.send(payload)      │
                                  │    ├── on success → status=SENT        │
                                  │    └── on failure                      │
                                  │         ├── retry_count < max_retries  │
                                  │         │    → status=RETRYING          │
                                  │         │    → CountdownRetry           │
                                  │         └── retry_count == max_retries  │
                                  │              → status=FAILED            │
                                  └────────────────────────────────────────┘

Retry policy
------------
  attempt 1 → immediate
  attempt 2 → 60 s countdown
  attempt 3 → 300 s countdown  (5 min)
  attempt 4 → MAX_RETRIES=3 exceeded → FAILED

All DB writes use the *synchronous* SQLAlchemy session (create_engine)
because Celery workers run in a standard (non-async) Python process.

Environment variables consumed (add to .env)
--------------------------------------------
  CELERY_BROKER_URL      redis://localhost:6379/0
  CELERY_RESULT_BACKEND  redis://localhost:6379/1
  EMAIL_MAX_RETRIES      3   (default)
  EMAIL_RETRY_COUNTDOWN  60  (seconds for first retry; doubles per attempt)
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from celery import Celery, Task
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from schemas.email import EmailProvider, EmailStatus, EmailTaskPayload

logger = logging.getLogger(__name__)


# ─── Settings ─────────────────────────────────────────────────────────────────


class WorkerSettings(BaseSettings):
    celery_broker_url:     str = Field(default="redis://localhost:6379/0", alias="CELERY_BROKER_URL")
    celery_result_backend: str = Field(default="redis://localhost:6379/1", alias="CELERY_RESULT_BACKEND")

    email_max_retries:     int = Field(default=3,  alias="EMAIL_MAX_RETRIES",     ge=0, le=10)
    email_retry_countdown: int = Field(default=60, alias="EMAIL_RETRY_COUNTDOWN", ge=10)

    database_url: Optional[str] = Field(default=None, alias="DATABASE_URL")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        populate_by_name=True,
        extra="ignore",
    )


_settings = WorkerSettings()


# ─── Celery application ───────────────────────────────────────────────────────


celery_app = Celery(
    "toppergrade_email",
    broker=_settings.celery_broker_url,
    backend=_settings.celery_result_backend,
)

celery_app.conf.update(
    # Serialisation
    task_serializer          = "json",
    result_serializer        = "json",
    accept_content           = ["json"],

    # Queues
    task_default_queue       = "tg_email_default",
    task_routes              = {
        "backend.workers.email_worker.send_result_email_task": {"queue": "tg_email_default"},
        "backend.workers.email_worker.send_bulk_email_task":   {"queue": "tg_email_bulk"},
    },
    task_queues = {
        "tg_email_default": {"exchange": "tg_email", "routing_key": "email.single"},
        "tg_email_bulk":    {"exchange": "tg_email", "routing_key": "email.bulk"},
    },

    # Reliability
    task_acks_late           = True,     # ACK only after the task completes
    task_reject_on_worker_lost = True,   # Requeue if worker crashes mid-task
    worker_prefetch_multiplier = 1,      # Fair dispatch — critical for long tasks
    task_time_limit          = 120,      # Hard kill after 2 min
    task_soft_time_limit     = 100,      # SoftTimeLimitExceeded before hard kill

    # Result storage
    result_expires           = 86_400,   # 24 h
)


# ─── Sync DB helper ───────────────────────────────────────────────────────────


def _get_sync_engine():
    """
    Returns a synchronous SQLAlchemy engine for use inside Celery workers.
    Lazily imported to avoid importing the async engine in worker processes.
    """
    import sqlalchemy as sa  # noqa: PLC0415

    db_url = _settings.database_url
    if not db_url:
        raise RuntimeError("DATABASE_URL is not set.")

    # Convert asyncpg DSN (postgresql+asyncpg://…) to sync psycopg2 if needed
    sync_url = db_url.replace("postgresql+asyncpg://", "postgresql+psycopg2://")
    return sa.create_engine(sync_url, pool_pre_ping=True, pool_size=2, max_overflow=0)


def _update_email_log(
    email_log_id:    str,
    *,
    status:          EmailStatus,
    provider:        Optional[EmailProvider] = None,
    provider_msg_id: Optional[str]           = None,
    retry_count:     Optional[int]           = None,
    next_retry_at:   Optional[datetime]      = None,
    error_message:   Optional[str]           = None,
    sent_at:         Optional[datetime]      = None,
) -> None:
    """
    Write an email log update synchronously from within a Celery task.
    Silently logs errors so delivery failures do not also break DB updates.
    """
    import uuid
    import sqlalchemy as sa  # noqa: PLC0415
    from sqlalchemy.orm import Session  # noqa: PLC0415
    from models.email_log import EmailLog  # noqa: PLC0415

    try:
        engine = _get_sync_engine()
        updates: dict = {"status": status, "updated_at": datetime.now(timezone.utc)}
        if provider        is not None: updates["provider"]        = provider
        if provider_msg_id is not None: updates["provider_msg_id"] = provider_msg_id
        if retry_count     is not None: updates["retry_count"]     = retry_count
        if next_retry_at   is not None: updates["next_retry_at"]   = next_retry_at
        if error_message   is not None: updates["error_message"]   = error_message
        if sent_at         is not None: updates["sent_at"]         = sent_at

        with Session(engine) as session:
            session.execute(
                sa.update(EmailLog)
                .where(EmailLog.id == uuid.UUID(email_log_id))
                .values(**updates)
            )
            session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.error("_update_email_log failed for %s: %s", email_log_id, exc)


# ─── Retry countdown schedule ─────────────────────────────────────────────────


def _retry_countdown(attempt: int) -> int:
    """
    Exponential back-off with a cap of 10 minutes.
    attempt=1 → 60 s, attempt=2 → 120 s, attempt=3 → 240 s → capped at 600 s
    """
    base = _settings.email_retry_countdown
    return min(base * (2 ** (attempt - 1)), 600)


# ═══════════════════════════════════════════════════════════════════════════════
# TASK — single email
# ═══════════════════════════════════════════════════════════════════════════════


@celery_app.task(
    bind=True,
    name="backend.workers.email_worker.send_result_email_task",
    max_retries=_settings.email_max_retries,
    default_retry_delay=_settings.email_retry_countdown,
    acks_late=True,
)
def send_result_email_task(self: Task, payload_dict: dict) -> dict:
    """
    Celery task to send a single exam result email.

    Parameters
    ----------
    payload_dict : dict
        JSON-serialised EmailTaskPayload.

    Returns
    -------
    dict with keys: email_log_id, status, provider, provider_msg_id
    """
    payload      = EmailTaskPayload(**payload_dict)
    email_log_id = payload.email_log_id
    attempt      = self.request.retries + 1  # 1-indexed

    logger.info(
        "send_result_email_task: attempt=%d email_log_id=%s to=%r exam=%r",
        attempt, email_log_id, payload.student_email, payload.exam_name,
    )

    # ── Mark as retrying if this is a re-attempt ──────────────────────────────
    if attempt > 1:
        _update_email_log(email_log_id, status=EmailStatus.RETRYING, retry_count=attempt - 1)

    # ── Deliver email ─────────────────────────────────────────────────────────
    from email_service.email_service import EmailService  # noqa: PLC0415

    try:
        provider, msg_id = asyncio.get_event_loop().run_until_complete(
            EmailService().send(payload)
        )
    except RuntimeError:
        # No event loop in worker thread — create a new one
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            provider, msg_id = loop.run_until_complete(EmailService().send(payload))
        finally:
            loop.close()

    # ── Success ───────────────────────────────────────────────────────────────
    _update_email_log(
        email_log_id,
        status          = EmailStatus.SENT,
        provider        = provider,
        provider_msg_id = msg_id or None,
        retry_count     = attempt,
        sent_at         = datetime.now(timezone.utc),
        next_retry_at   = None,
        error_message   = None,
    )
    logger.info(
        "send_result_email_task: SUCCESS email_log_id=%s provider=%s",
        email_log_id, provider.value,
    )
    return {"email_log_id": email_log_id, "status": "sent", "provider": provider.value, "msg_id": msg_id}


# ── Exception handling wired outside the task body so Celery can intercept it ──

@send_result_email_task.on_failure
def _on_failure_single(self, exc, task_id, args, kwargs, einfo):
    payload_dict = args[0] if args else {}
    email_log_id = payload_dict.get("email_log_id", "?")
    retries      = kwargs.get("retries", 0)

    logger.error(
        "send_result_email_task: FAILED email_log_id=%s retries=%d exc=%s",
        email_log_id, retries, exc,
    )
    _update_email_log(
        email_log_id,
        status        = EmailStatus.FAILED,
        error_message = str(exc)[:1000],
        retry_count   = retries + 1,
        next_retry_at = None,
    )


# Monkey-patch retry logic into the task run method so retry scheduling
# also updates the DB without duplicating the exception handler.
_original_send = send_result_email_task.run


def _send_with_retry(payload_dict: dict) -> dict:
    """Wraps the task run to intercept transient failures and schedule retries."""
    from email_service.email_service import EmailDeliveryError  # noqa: PLC0415

    try:
        return _original_send(payload_dict)
    except (EmailDeliveryError, Exception) as exc:
        task         = send_result_email_task
        attempt      = task.request.retries + 1
        max_retries  = _settings.email_max_retries
        email_log_id = payload_dict.get("email_log_id", "?")

        if attempt <= max_retries:
            countdown      = _retry_countdown(attempt)
            next_retry_at  = datetime.now(timezone.utc) + timedelta(seconds=countdown)
            _update_email_log(
                email_log_id,
                status        = EmailStatus.RETRYING,
                error_message = str(exc)[:1000],
                retry_count   = attempt,
                next_retry_at = next_retry_at,
            )
            raise task.retry(exc=exc, countdown=countdown)
        raise


send_result_email_task.run = _send_with_retry  # type: ignore[method-assign]


# ═══════════════════════════════════════════════════════════════════════════════
# TASK — bulk email
# ═══════════════════════════════════════════════════════════════════════════════


@celery_app.task(
    name="backend.workers.email_worker.send_bulk_email_task",
    bind=True,
    acks_late=True,
)
def send_bulk_email_task(self: Task, payloads: list[dict]) -> dict:
    """
    Celery task that fans out a batch of email payloads by enqueueing
    one `send_result_email_task` per student.

    This keeps the bulk task fast (it just enqueues) while giving each
    individual email its own retry lifecycle.

    Parameters
    ----------
    payloads : list[dict]
        List of JSON-serialised EmailTaskPayload dicts.

    Returns
    -------
    dict with keys: total, queued, failed
    """
    logger.info("send_bulk_email_task: fanning out %d emails", len(payloads))
    queued = 0
    failed = 0

    for payload_dict in payloads:
        try:
            send_result_email_task.apply_async(
                args=(payload_dict,),
                queue="tg_email_default",
            )
            queued += 1
        except Exception as exc:  # noqa: BLE001
            failed += 1
            email_log_id = payload_dict.get("email_log_id", "?")
            logger.error(
                "send_bulk_email_task: failed to enqueue email_log_id=%s: %s",
                email_log_id, exc,
            )
            _update_email_log(
                email_log_id,
                status        = EmailStatus.FAILED,
                error_message = f"Bulk enqueue error: {exc}"[:1000],
            )

    logger.info(
        "send_bulk_email_task: done total=%d queued=%d failed=%d",
        len(payloads), queued, failed,
    )
    return {"total": len(payloads), "queued": queued, "failed": failed}


# ═══════════════════════════════════════════════════════════════════════════════
# STARTUP — run worker via:
#   celery -A backend.workers.email_worker.celery_app worker --loglevel=info \
#          -Q tg_email_default,tg_email_bulk --concurrency=4
# ═══════════════════════════════════════════════════════════════════════════════
