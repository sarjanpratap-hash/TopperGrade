"""
services/email_service.py

Lightweight Email Dispatch Service for TopperGrade.

Architecture
------------
This service complements the Celery-based email system (`api/email.py`) with
a zero-dependency alternative that uses FastAPI's built-in BackgroundTasks.

When to use which system
------------------------
┌─────────────────────────────────┬──────────────────────────────────────┐
│ services/email_service.py       │ workers/email_worker.py              │
│ (THIS FILE)                     │ (Celery)                             │
├─────────────────────────────────┼──────────────────────────────────────┤
│ FastAPI BackgroundTasks          │ Celery + Redis queue                 │
│ No Redis required               │ Redis + Celery worker required       │
│ In-process retry (asyncio.sleep)│ Distributed retry with ETA           │
│ Simple single-server deploy     │ Scales across multiple workers       │
│ POST /email/send-result          │ POST /email/send-result-email        │
└─────────────────────────────────┴──────────────────────────────────────┘

Retry strategy
--------------
Up to MAX_RETRIES (3) attempts with exponential back-off:
    attempt 1 — immediate
    attempt 2 — 10 s delay
    attempt 3 — 30 s delay

Each attempt tries Resend API first, falls back to SMTP, then marks as failed.
All attempts and outcomes are logged at WARNING / ERROR level.

Delivery engines (from email_service/email_service.py)
-------------------------------------------------------
  1. Resend API      — fast, reliable; set RESEND_API_KEY
  2. SMTP            — fallback; set SMTP_HOST, SMTP_PORT, etc.
  3. Console log     — dev mode only (EMAIL_DEV_MODE=true)

Public interface
----------------
    EmailDispatchService.send_result(payload, background_tasks)
        → DirectSendResponse  (immediate; actual send is in background)

    EmailDispatchService.send_bulk(payload, background_tasks)
        → BulkDirectSendResponse  (immediate; all sends are backgrounded)
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone

from fastapi import BackgroundTasks

from schemas.email import (
    BulkDirectSendRequest,
    BulkDirectSendResponse,
    DirectSendRequest,
    DirectSendResponse,
)

logger = logging.getLogger("toppergrade.services.email")

# ─── Constants ────────────────────────────────────────────────────────────────

MAX_RETRIES: int  = 3
_BACKOFF_SECONDS: list[float] = [0, 10, 30]   # delay before each attempt


# ═══════════════════════════════════════════════════════════════════════════════
# INTERNAL HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

async def _attempt_send(
    payload:     DirectSendRequest,
    task_id:     str,
    attempt:     int,
) -> bool:
    """
    Single delivery attempt.  Converts DirectSendRequest into the format
    expected by `email_service.email_service.EmailService.send()`.

    Returns True on success, False on any failure.
    """
    try:
        # Lazy import — avoids loading ReportLab / httpx at module import time.
        from email_service.email_service import EmailService  # noqa: PLC0415
        from schemas.email import (                           # noqa: PLC0415
            AIFeedbackPayload,
            EmailTaskPayload,
            StudentResultPayload,
        )

        # Build the full payload the engine expects
        student = StudentResultPayload(
            student_email   = str(payload.student_email),
            student_name    = payload.student_name,
            exam_name       = payload.exam_name,
            marks           = payload.marks,
            max_marks       = payload.max_marks,
            percentage      = payload.percentage,
            grade           = payload.grade,
            subject         = payload.subject,
            feedback        = AIFeedbackPayload(
                teacher_comment=payload.feedback or "",
            ),
        )

        engine_payload = EmailTaskPayload(
            email_log_id    = uuid.UUID(task_id) if _is_uuid(task_id) else uuid.uuid4(),
            student_name    = student.student_name,
            student_email   = str(student.student_email),
            exam_name       = student.exam_name,
            marks           = student.marks,
            max_marks       = student.max_marks,
            percentage      = student.percentage,
            grade           = student.grade,
            subject         = student.subject,
            feedback        = student.feedback,
            attach_pdf      = payload.attach_pdf,
            template_name   = "result_notification.html",
        )

        await EmailService().send(engine_payload)
        logger.info(
            "email_service: sent task_id=%s to=%r attempt=%d",
            task_id, payload.student_email, attempt,
        )
        return True

    except Exception as exc:
        logger.warning(
            "email_service: attempt %d FAILED task_id=%s to=%r — %s",
            attempt, task_id, payload.student_email, exc,
        )
        return False


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False


async def _send_with_retry(payload: DirectSendRequest, task_id: str) -> None:
    """
    BackgroundTask coroutine: attempt delivery up to MAX_RETRIES times.

    Retry timing:
        attempt 1 — no delay
        attempt 2 — 10 s
        attempt 3 — 30 s

    All failures are logged; the final failure is logged at ERROR level.
    """
    for attempt in range(1, MAX_RETRIES + 1):
        delay = _BACKOFF_SECONDS[attempt - 1]
        if delay > 0:
            logger.info(
                "email_service: retry %d/%d in %.0f s — task_id=%s to=%r",
                attempt, MAX_RETRIES, delay, task_id, payload.student_email,
            )
            await asyncio.sleep(delay)

        success = await _attempt_send(payload, task_id, attempt)
        if success:
            return

    # All attempts exhausted
    logger.error(
        "email_service: ALL %d attempts FAILED for task_id=%s to=%r — giving up.",
        MAX_RETRIES, task_id, payload.student_email,
    )


async def _send_bulk_background(
    payloads: list[DirectSendRequest],
    task_ids: list[str],
) -> None:
    """Send all emails concurrently in the background."""
    tasks = [
        _send_with_retry(payload, task_id)
        for payload, task_id in zip(payloads, task_ids)
    ]
    await asyncio.gather(*tasks, return_exceptions=True)
    logger.info("email_service: bulk send complete — %d emails processed.", len(tasks))


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC SERVICE
# ═══════════════════════════════════════════════════════════════════════════════

class EmailDispatchService:
    """
    Lightweight email dispatch service using FastAPI BackgroundTasks.

    No Celery or Redis required — suitable for single-server deployments.
    For high-volume production with multiple workers, use the Celery-based
    system in `workers/email_worker.py`.

    Usage
    -----
        service = EmailDispatchService()
        response = await service.send_result(payload, background_tasks)
    """

    async def send_result(
        self,
        payload:          DirectSendRequest,
        background_tasks: BackgroundTasks,
    ) -> DirectSendResponse:
        """
        Queue a single result email for background delivery.

        Returns immediately with a task_id.  Actual sending happens in
        a FastAPI background task with automatic retry on failure.

        Args
        ----
        payload          : DirectSendRequest — student details + result data.
        background_tasks : FastAPI BackgroundTasks injected by the route handler.

        Returns
        -------
        DirectSendResponse with status='queued' and a task_id for tracking.
        """
        task_id = str(uuid.uuid4())

        logger.info(
            "send_result: queuing email task_id=%s to=%r exam=%r grade=%s",
            task_id, payload.student_email, payload.exam_name, payload.grade,
        )

        background_tasks.add_task(_send_with_retry, payload, task_id)

        return DirectSendResponse(
            status  = "success",
            message = f"Email queued for delivery to {payload.student_email}.",
            task_id = task_id,
        )

    async def send_bulk(
        self,
        payload:          BulkDirectSendRequest,
        background_tasks: BackgroundTasks,
    ) -> BulkDirectSendResponse:
        """
        Queue result emails for an entire class in the background.

        Each student's email is sent concurrently inside a single background
        task.  Individual failures are retried independently.

        Args
        ----
        payload          : BulkDirectSendRequest with `students` list.
        background_tasks : FastAPI BackgroundTasks injected by the route handler.

        Returns
        -------
        BulkDirectSendResponse with per-student task IDs.
        """
        task_ids: list[str] = [str(uuid.uuid4()) for _ in payload.students]
        enriched: list[DirectSendRequest] = []

        for i, student in enumerate(payload.students):
            # Inherit exam-level defaults if not set per-student
            enriched_student = student.model_copy(update={
                "exam_name": student.exam_name or payload.exam_name,
            })
            enriched.append(enriched_student)

        logger.info(
            "send_bulk: queuing %d emails for exam=%r class=%r",
            len(enriched), payload.exam_name, payload.class_name,
        )

        background_tasks.add_task(
            _send_bulk_background, enriched, task_ids
        )

        return BulkDirectSendResponse(
            status      = "success",
            message     = f"{len(enriched)} email(s) queued for delivery.",
            total       = len(enriched),
            queued      = len(enriched),
            task_ids    = task_ids,
            queued_at   = datetime.now(timezone.utc).isoformat(),
        )
