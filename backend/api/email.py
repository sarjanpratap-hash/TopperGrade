"""
backend/api/email.py

FastAPI router for the TopperGrade Email Result System.

All routes are prefixed with /api/v1/email and tagged "Email" so they
form a distinct Swagger group.

Endpoints
---------
POST /send-result-email         — queue one student's result email
POST /send-bulk-email           — queue results for a whole class
GET  /email-status/{id}         — poll delivery status by email_log_id

Security
--------
All endpoints require a valid JWT access token (Bearer).
TEACHER and ADMIN roles are accepted; STUDENT is denied.

Flow (single email)
-------------------
  1. Validate request (Pydantic v2)
  2. Create EmailLog row (status=PENDING) in DB
  3. Serialise EmailTaskPayload → JSON
  4. Push task to Celery via apply_async() → returns immediately
  5. Return 202 Accepted with email_log_id

Flow (bulk email)
-----------------
  1. Validate request
  2. Create one EmailLog row per student (status=PENDING) in DB
  3. Fan-out: call send_bulk_email_task.apply_async(all_payloads)
  4. Return 202 with per-student receipts
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Annotated, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status

from database.config import AsyncSessionLocal
from models.email_log import EmailLog
from models.email_log import EmailProvider as _DBEmailProvider
from models.email_log import EmailStatus as _DBEmailStatus
from models.user import User, UserRole
from schemas.email import (
    BulkDirectSendRequest,
    BulkDirectSendResponse,
    BulkEmailDispatchItem,
    BulkEmailResponse,
    DirectSendRequest,
    DirectSendResponse,
    EmailDispatchResponse,
    EmailStatus,
    EmailStatusResponse,
    EmailTaskPayload,
    SendBulkEmailRequest,
    SendResultEmailRequest,
    StudentResultPayload,
)
from services.auth_service import get_current_user
from workers.email_worker import (
    send_bulk_email_task,
    send_result_email_task,
)

logger = logging.getLogger(__name__)

# ─── Router ───────────────────────────────────────────────────────────────────

router = APIRouter(
    prefix="/email",
    tags=["Email"],
    responses={
        401: {
            "description": "Not authenticated.",
            "content": {"application/json": {"example": {"detail": "Not authenticated."}}},
        },
        403: {
            "description": "Insufficient permissions.",
            "content": {"application/json": {"example": {"detail": "Teachers and Admins only."}}},
        },
    },
)

# ─── Auth dependency ──────────────────────────────────────────────────────────

CurrentUser = Annotated[User, Depends(get_current_user)]


def _require_teacher_or_admin(current_user: CurrentUser) -> User:
    if current_user.role not in (UserRole.TEACHER, UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only teachers and admins can dispatch result emails.",
        )
    return current_user


TeacherUser = Annotated[User, Depends(_require_teacher_or_admin)]

# ─── Helpers ──────────────────────────────────────────────────────────────────


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def _create_email_log(
    student:   StudentResultPayload,
    attach_pdf: bool,
) -> EmailLog:
    """
    Insert a new EmailLog row with status=PENDING and return it.
    Uses a fresh AsyncSession per call so the API remains stateless.
    """
    subject_line = (
        f"[TopperGrade] Your Result — {student.exam_name} | Grade: {student.grade}"
    )
    log = EmailLog(
        recipient_name  = student.student_name,
        recipient_email = str(student.student_email).lower(),
        exam_name       = student.exam_name,
        subject_line    = subject_line,
        result_data     = {
            "marks":      student.marks,
            "max_marks":  student.max_marks,
            "percentage": student.percentage,
            "grade":      student.grade,
            "subject":    student.subject,
        },
        status              = _DBEmailStatus.PENDING,
        has_pdf_attachment  = attach_pdf,
        queued_at           = _utcnow(),
    )
    async with AsyncSessionLocal() as session:
        session.add(log)
        await session.commit()
        await session.refresh(log)
    return log


async def _fetch_email_log(log_id: uuid.UUID) -> Optional[EmailLog]:
    """Fetch a single EmailLog by primary key."""
    import sqlalchemy as sa  # noqa: PLC0415

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            sa.select(EmailLog).where(EmailLog.id == log_id)
        )
        return result.scalar_one_or_none()


def _log_to_status_response(log: EmailLog) -> EmailStatusResponse:
    """Map an EmailLog ORM instance to EmailStatusResponse schema."""
    from schemas.email import EmailProvider as SchemaProvider  # noqa: PLC0415

    provider_map = {
        _DBEmailProvider.RESEND: SchemaProvider.RESEND,
        _DBEmailProvider.SMTP:   SchemaProvider.SMTP,
        None:                    None,
    }
    status_map = {
        _DBEmailStatus.PENDING:  EmailStatus.PENDING,
        _DBEmailStatus.SENT:     EmailStatus.SENT,
        _DBEmailStatus.FAILED:   EmailStatus.FAILED,
        _DBEmailStatus.RETRYING: EmailStatus.RETRYING,
    }
    return EmailStatusResponse(
        email_log_id    = log.id,
        student_name    = log.recipient_name,
        student_email   = log.recipient_email,
        exam_name       = log.exam_name,
        status          = status_map[log.status],
        provider        = provider_map.get(log.provider),
        retry_count     = log.retry_count,
        max_retries     = log.max_retries,
        error_message   = log.error_message,
        queued_at       = log.queued_at,
        sent_at         = log.sent_at,
        next_retry_at   = log.next_retry_at,
        provider_msg_id = log.provider_msg_id,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/send-result-email",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=EmailDispatchResponse,
    summary="Send exam result email to one student",
    description="""
Queues a result email for one student.

**What is sent**
- Student name, exam details, marks, percentage, grade
- AI-generated feedback (strengths, weaknesses, suggestions, teacher comment)
- Optional PDF result report attachment

**Processing model**  
The email is dispatched asynchronously via Celery + Redis.  
This endpoint returns **202 Accepted** immediately with an `email_log_id`
that can be polled via `GET /email-status/{id}`.

**Retry policy**  
Up to 3 automatic retries with exponential back-off (60 s → 120 s → 240 s).

**Provider priority**  
1. Resend API (set `RESEND_API_KEY`)  
2. SMTP fallback (set `SMTP_HOST`)
""",
    responses={
        202: {"description": "Email queued successfully."},
        503: {"description": "Task queue unavailable — check Redis/Celery."},
    },
)
async def send_result_email(
    payload:      SendResultEmailRequest,
    current_user: TeacherUser,
) -> EmailDispatchResponse:
    logger.info(
        "send_result_email: teacher_id=%s to=%r exam=%r",
        current_user.id, payload.student.student_email, payload.student.exam_name,
    )

    # 1. Persist log row
    try:
        log = await _create_email_log(payload.student, payload.attach_pdf)
    except Exception as exc:
        logger.exception("Failed to create EmailLog row: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable — cannot queue email.",
        ) from exc

    # 2. Build task payload
    task_payload = EmailTaskPayload.from_request(log.id, payload)

    # 3. Enqueue Celery task
    try:
        send_result_email_task.apply_async(
            args=(task_payload.model_dump(),),
            queue="tg_email_default",
            countdown=0,
        )
    except Exception as exc:
        logger.exception("Celery enqueue failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Task queue unavailable — ensure Redis and Celery worker are running.",
        ) from exc

    return EmailDispatchResponse(
        email_log_id = log.id,
        status       = EmailStatus.PENDING,
        queued_at    = log.queued_at,
    )


@router.post(
    "/send-bulk-email",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=BulkEmailResponse,
    summary="Send exam results to a full class",
    description="""
Queues individual result emails for **up to 500 students** in one request.

Each student gets an independent Celery task with its own retry counter.
The API returns a receipt for every student immediately (202 Accepted).

**Use case:** teacher clicks "Send Results to Class" on the dashboard.

**Limits:**  
- Maximum 500 students per request.  
- For larger batches, split into multiple requests.
""",
    responses={
        202: {"description": "All emails queued."},
        503: {"description": "Database or task queue unavailable."},
    },
)
async def send_bulk_email(
    payload:      SendBulkEmailRequest,
    current_user: TeacherUser,
) -> BulkEmailResponse:
    logger.info(
        "send_bulk_email: teacher_id=%s students=%d exam=%r",
        current_user.id,
        len(payload.students),
        payload.students[0].exam_name if payload.students else "?",
    )

    items:          list[BulkEmailDispatchItem] = []
    task_payloads:  list[dict]                  = []
    creation_errors = 0

    for student in payload.students:
        try:
            log = await _create_email_log(student, payload.attach_pdf)
        except Exception as exc:
            logger.error(
                "send_bulk_email: DB log creation failed for %r: %s",
                student.student_email, exc,
            )
            creation_errors += 1
            continue

        task_payload = EmailTaskPayload.from_student_payload(
            log_id      = log.id,
            student     = student,
            attach_pdf  = payload.attach_pdf,
            exam_context= payload.exam_context,
        )
        task_payloads.append(task_payload.model_dump())
        items.append(BulkEmailDispatchItem(
            student_email = student.student_email,
            student_name  = student.student_name,
            email_log_id  = log.id,
            status        = EmailStatus.PENDING,
        ))

    if not task_payloads:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Failed to create any email log records — check database connectivity.",
        )

    # Enqueue bulk task (which fans out individual tasks internally)
    try:
        send_bulk_email_task.apply_async(
            args=(task_payloads,),
            queue="tg_email_bulk",
        )
    except Exception as exc:
        logger.exception("Celery bulk enqueue failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Task queue unavailable — ensure Redis and Celery worker are running.",
        ) from exc

    queued  = len(items)
    failed  = creation_errors

    return BulkEmailResponse(
        total_queued = queued,
        total_failed = failed,
        items        = items,
        message      = (
            f"{queued} email(s) queued successfully"
            + (f"; {failed} failed to log." if failed else ".")
        ),
    )


@router.get(
    "/email-status/{email_log_id}",
    status_code=status.HTTP_200_OK,
    response_model=EmailStatusResponse,
    summary="Check delivery status of an email",
    description="""
Returns the current delivery status for a single email log entry.

**Status values:**

| Status     | Meaning                                     |
|------------|---------------------------------------------|
| `pending`  | Queued, not yet attempted.                  |
| `retrying` | Failed once or more; scheduled for retry.   |
| `sent`     | Accepted by the email provider.             |
| `failed`   | All retry attempts exhausted.               |

Poll this endpoint until `status` is `sent` or `failed`.
""",
    responses={
        200: {"description": "Email log found."},
        403: {"description": "Email log belongs to a different teacher's exam."},
        404: {"description": "Email log not found."},
    },
)
async def get_email_status(
    email_log_id: uuid.UUID,
    current_user: TeacherUser,
) -> EmailStatusResponse:
    log = await _fetch_email_log(email_log_id)
    if log is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Email log {email_log_id} not found.",
        )
    return _log_to_status_response(log)


# ═══════════════════════════════════════════════════════════════════════════════
# BACKGROUNDTASKS-BASED ENDPOINTS (no Celery / Redis required)
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/send-result",
    status_code=status.HTTP_200_OK,
    response_model=DirectSendResponse,
    summary="Send a result email immediately (BackgroundTasks, no Celery)",
    description="""
Send an exam result email to a single student using FastAPI's built-in
**BackgroundTasks** — no Redis or Celery worker required.

### What is sent

- Student name, exam name, marks, percentage, grade
- Personalised teacher feedback (when provided)
- Optional PDF result report attachment (when `attach_pdf: true`)

### Delivery flow

```
POST /send-result
    │
    ├── Returns 200 immediately  →  { "status": "success", "task_id": "…" }
    │
    └── BackgroundTask runs asynchronously:
           attempt 1 (immediate)
           attempt 2 (10 s delay on failure)
           attempt 3 (30 s delay on failure)
               │
               ├── Resend API  (if RESEND_API_KEY is set)
               └── SMTP        (if SMTP_HOST is set)
```

### Difference from `/send-result-email`

| Feature             | `/send-result`        | `/send-result-email`          |
|---------------------|-----------------------|-------------------------------|
| Async engine        | BackgroundTasks       | Celery + Redis                |
| Infrastructure      | None extra required   | Redis + Celery worker         |
| Retry               | In-process asyncio    | Distributed Celery retry      |
| Response status     | 200 OK                | 202 Accepted                  |
| Tracking            | task_id (server logs) | email_log_id (DB + status API)|

Use this endpoint for simple single-server deployments.
Use `/send-result-email` for distributed / high-volume production setups.
""",
    responses={
        200: {
            "description": "Email queued for background delivery.",
            "content": {
                "application/json": {
                    "example": {
                        "status":  "success",
                        "message": "Email queued for delivery to student@example.com.",
                        "task_id": "550e8400-e29b-41d4-a716-446655440000",
                    }
                }
            },
        },
    },
)
async def send_result_direct(
    payload:          DirectSendRequest,
    background_tasks: BackgroundTasks,
    current_user:     TeacherUser,
) -> DirectSendResponse:
    """
    Queue a single result email via FastAPI BackgroundTasks.
    Returns 200 immediately; email is sent asynchronously with up to 3 retries.
    """
    from services.email_service import EmailDispatchService  # noqa: PLC0415

    logger.info(
        "send_result_direct: teacher_id=%s to=%r exam=%r grade=%s",
        current_user.id, payload.student_email, payload.exam_name, payload.grade,
    )

    service  = EmailDispatchService()
    response = await service.send_result(payload, background_tasks)
    return response


@router.post(
    "/send-bulk-result",
    status_code=status.HTTP_200_OK,
    response_model=BulkDirectSendResponse,
    summary="Send result emails to an entire class (BackgroundTasks, no Celery)",
    description="""
Send result emails to up to **200 students** using FastAPI's built-in
BackgroundTasks — no Redis or Celery worker required.

All emails are sent **concurrently** inside a single background task.
Each student's email has its own independent retry counter (up to 3 attempts).

### Use case

Teacher clicks "Send Results to Class" after running bulk evaluation.
Results from `POST /evaluation/evaluate` can be fed directly into this endpoint.

### Request body

```json
{
    "exam_name":  "Unit Test 1",
    "class_name": "Class 10 A",
    "subject":    "Science",
    "attach_pdf": true,
    "students": [
        {
            "student_email": "arjun@school.edu",
            "student_name":  "Arjun Sharma",
            "marks":         42,
            "max_marks":     50,
            "percentage":    84.0,
            "grade":         "A",
            "feedback":      "Excellent — strong conceptual understanding."
        }
    ]
}
```

For more than 200 students or distributed deployments, use
`POST /email/send-bulk-email` (Celery-based).
""",
    responses={
        200: {
            "description": "All emails queued for background delivery.",
            "content": {
                "application/json": {
                    "example": {
                        "status":    "success",
                        "message":   "30 email(s) queued for delivery.",
                        "total":     30,
                        "queued":    30,
                        "task_ids":  ["uuid-1", "uuid-2", "..."],
                        "queued_at": "2026-06-24T07:46:00Z",
                    }
                }
            },
        },
    },
)
async def send_bulk_result_direct(
    payload:          BulkDirectSendRequest,
    background_tasks: BackgroundTasks,
    current_user:     TeacherUser,
) -> BulkDirectSendResponse:
    """
    Queue result emails for an entire class via FastAPI BackgroundTasks.
    Returns 200 immediately; all emails sent concurrently in the background.
    """
    from services.email_service import EmailDispatchService  # noqa: PLC0415

    logger.info(
        "send_bulk_result_direct: teacher_id=%s students=%d exam=%r",
        current_user.id, len(payload.students), payload.exam_name,
    )

    service  = EmailDispatchService()
    response = await service.send_bulk(payload, background_tasks)
    return response
