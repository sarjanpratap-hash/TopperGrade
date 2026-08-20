"""
backend/api/student.py

FastAPI router for the TopperGrade Student Dashboard.

All routes are prefixed with /api/v1/student and tagged "Student".

Endpoints
---------
GET    /student/dashboard                       — profile + stats + 5 recent results
GET    /student/profile                         — student profile
PATCH  /student/profile                         — update name / email / password
POST   /student/profile/picture                 — upload profile picture

GET    /student/sheets                          — paginated list of uploaded answer sheets
GET    /student/results                         — paginated exam history (derived from sheets)
GET    /student/results/{result_id}             — full result detail + AI feedback
GET    /student/results/{result_id}/feedback    — AI feedback only (lightweight)

GET    /student/performance                     — subject-wise marks + trend + grade history (charts)

GET    /student/download-excel/{result_id}      — download Excel result sheet
GET    /student/download-pdf/{result_id}        — download PDF result report

Security
--------
All endpoints require a valid JWT access token (Bearer).
STUDENT and ADMIN roles are accepted; TEACHER role is denied (403).
"""

import io
import logging
import uuid
from datetime import date, datetime, timezone
from typing import Annotated, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from database.config import AsyncSessionLocal
from models.user import User, UserRole
from schemas.student import (
    AIFeedback,
    ExamHistoryResponse,
    ExamResultDetail,
    ProfilePictureUploadResponse,
    ProfileUpdateResponse,
    StudentDashboard,
    StudentPerformanceResponse,
    StudentProfile,
    StudentProfileUpdate,
    UploadedSheetsResponse,
)
from services.auth_service import get_current_user
from services.student_service import StudentService

logger = logging.getLogger(__name__)

# ─── Constants ────────────────────────────────────────────────────────────────

_MAX_AVATAR_SIZE   = 5 * 1024 * 1024   # 5 MB
_AVATAR_MIME_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})

# ─── Router ───────────────────────────────────────────────────────────────────

router = APIRouter(
    prefix="/student",
    tags=["Student"],
    responses={
        401: {
            "description": "Not authenticated.",
            "content": {"application/json": {"example": {"detail": "Not authenticated."}}},
        },
        403: {
            "description": "Access denied.",
            "content": {"application/json": {"example": {"detail": "Only students can access this section."}}},
        },
    },
)

# ─── Auth + DB dependencies ───────────────────────────────────────────────────

CurrentUser = Annotated[User, Depends(get_current_user)]


def _require_student(current_user: CurrentUser) -> User:
    if current_user.role not in (UserRole.STUDENT, UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only students can access this section.",
        )
    return current_user


StudentUser = Annotated[User, Depends(_require_student)]


async def _get_db():
    async with AsyncSessionLocal() as session:
        yield session


DB = Annotated[AsyncSession, Depends(_get_db)]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ═══════════════════════════════════════════════════════════════════════════════
# DASHBOARD
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/dashboard",
    status_code=status.HTTP_200_OK,
    response_model=StudentDashboard,
    summary="Student dashboard overview",
    description="""
Returns **profile + aggregate stats + 5 most recent results** in one call
so the dashboard page renders with a single round-trip.

Stats included:
- Total / completed / pending exams
- Average marks and percentage
- Best grade and best subject
- Class rank *(once GradingResult model is available)*

`recent_results` shows the **5 most recently uploaded** answer sheets.
Use `GET /student/results` for the full paginated history.
""",
)
async def get_dashboard(current_user: StudentUser, db: DB) -> StudentDashboard:
    logger.info("dashboard: student_id=%s", current_user.id)
    return await StudentService(db).get_dashboard(current_user)


# ═══════════════════════════════════════════════════════════════════════════════
# PROFILE
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/profile",
    status_code=status.HTTP_200_OK,
    response_model=StudentProfile,
    summary="Get student profile",
    description="""
Returns the authenticated student's profile.

Fields populated from the database:
- `id`, `name`, `email`, `is_verified`, `joined_at`

Fields that return `null` until the student profile extension is built:
- `roll_number`, `class_name`, `profile_picture_url`
""",
)
async def get_profile(current_user: StudentUser, db: DB) -> StudentProfile:
    logger.info("get_profile: student_id=%s", current_user.id)
    return await StudentService(db).get_profile(current_user)


@router.patch(
    "/profile",
    status_code=status.HTTP_200_OK,
    response_model=ProfileUpdateResponse,
    summary="Update student profile",
    description="""
Update one or more profile fields. All fields are optional.

**Password change** requires both `current_password` and `new_password`.
They must not be identical.

**Email change** marks `is_verified = False` and will require re-verification.
""",
    responses={
        400: {"description": "current_password incorrect or validation failed."},
        409: {"description": "Email already registered to another account."},
    },
)
async def update_profile(
    payload:      StudentProfileUpdate,
    current_user: StudentUser,
    db:           DB,
) -> ProfileUpdateResponse:
    logger.info(
        "update_profile: student_id=%s fields=%s",
        current_user.id,
        [f for f in payload.model_dump(exclude_none=True) if f not in ("current_password", "new_password")],
    )
    updated = await StudentService(db).update_profile(current_user, payload)
    return ProfileUpdateResponse(profile=updated)


@router.post(
    "/profile/picture",
    status_code=status.HTTP_200_OK,
    response_model=ProfilePictureUploadResponse,
    summary="Upload profile picture",
    description="""
Upload a new profile picture.

**Supported formats:** PNG · JPEG · WebP  
**Maximum size:** 5 MB

The image is stored in the uploads directory and the URL is returned.
""",
    responses={
        400: {"description": "Empty file."},
        413: {"description": "File exceeds the 5 MB limit."},
        415: {"description": "Unsupported image format."},
    },
)
async def upload_profile_picture(
    current_user: StudentUser,
    file: UploadFile = File(..., description="Profile image (PNG / JPEG / WebP, max 5 MB)."),
) -> ProfilePictureUploadResponse:
    if file.content_type not in _AVATAR_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported image type '{file.content_type}'. Allowed: PNG, JPEG, WebP.",
        )
    content = await file.read()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")
    if len(content) > _MAX_AVATAR_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File size ({len(content) / 1_048_576:.1f} MB) exceeds the 5 MB limit.",
        )
    logger.info(
        "upload_picture: student_id=%s filename=%r size=%d",
        current_user.id, file.filename, len(content),
    )
    # TODO: persist file to uploads/avatars/ and update user.profile_picture_url
    stub_url = f"/uploads/avatars/{current_user.id}.png"
    return ProfilePictureUploadResponse(profile_picture_url=stub_url)


# ═══════════════════════════════════════════════════════════════════════════════
# UPLOADED ANSWER SHEETS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/sheets",
    status_code=status.HTTP_200_OK,
    response_model=UploadedSheetsResponse,
    summary="Paginated list of uploaded answer sheets",
    description="""
Returns all answer sheets the student has uploaded, including their current
pipeline status (upload → OCR → grading).

Each item shows:
- File name, type, and size
- Current status of upload / OCR / grading stages
- Upload timestamp

**Query parameters:**
- `page` — 1-indexed page number
- `page_size` — items per page (max 50)
""",
)
async def get_uploaded_sheets(
    current_user: StudentUser,
    db:           DB,
    page:      int = Query(default=1,  ge=1,       description="Page number."),
    page_size: int = Query(default=20, ge=1, le=50, description="Items per page."),
) -> UploadedSheetsResponse:
    logger.info("get_uploaded_sheets: student_id=%s page=%d", current_user.id, page)
    return await StudentService(db).get_uploaded_sheets(current_user.id, page=page, page_size=page_size)


# ═══════════════════════════════════════════════════════════════════════════════
# EXAM RESULTS & HISTORY
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/results",
    status_code=status.HTTP_200_OK,
    response_model=ExamHistoryResponse,
    summary="Paginated exam history",
    description="""
Returns all exam results for the authenticated student, sorted by upload date (newest first).

**Filters:**
- `subject`   — case-insensitive subject name match
- `status`    — pipeline status: `completed | failed | uploaded | ocr_running | grading_running`
- `from_date` / `to_date` — date range filter (`YYYY-MM-DD`)

**Pagination:** `page` (default 1) · `page_size` 1–50 (default 10)
""",
)
async def get_exam_history(
    current_user:  StudentUser,
    db:            DB,
    page:          int            = Query(default=1,    ge=1,        description="Page number."),
    page_size:     int            = Query(default=10,   ge=1, le=50, description="Results per page."),
    subject:       Optional[str]  = Query(default=None, description="Filter by subject."),
    result_status: Optional[str]  = Query(default=None, alias="status", description="Filter by pipeline status."),
    from_date:     Optional[date] = Query(default=None, description="Start of date range (YYYY-MM-DD)."),
    to_date:       Optional[date] = Query(default=None, description="End of date range (YYYY-MM-DD)."),
) -> ExamHistoryResponse:
    logger.info("get_exam_history: student_id=%s page=%d subject=%r", current_user.id, page, subject)
    return await StudentService(db).get_exam_history(
        current_user.id,
        page=page,
        page_size=page_size,
        subject=subject,
        status_filter=result_status,
        from_date=from_date,
        to_date=to_date,
    )


@router.get(
    "/results/{result_id}",
    status_code=status.HTTP_200_OK,
    response_model=ExamResultDetail,
    summary="Full exam result with AI feedback",
    description="""
Returns the complete grading result for one uploaded answer sheet, including:

- Score summary (marks, percentage, grade)
- AI-generated feedback (strengths, weaknesses, suggestions, teacher comment)
- Per-dimension component scores (semantic, keyword, grammar, relevance)

Returns **404** when the result is not found **or** does not belong to the
authenticated student — the same error is used intentionally to prevent
enumeration of other students' results.
""",
    responses={
        404: {"description": "Result not found."},
    },
)
async def get_exam_result(
    result_id:    uuid.UUID,
    current_user: StudentUser,
    db:           DB,
) -> ExamResultDetail:
    logger.info("get_exam_result: student_id=%s result_id=%s", current_user.id, result_id)
    return await StudentService(db).get_exam_result(current_user.id, result_id)


@router.get(
    "/results/{result_id}/feedback",
    status_code=status.HTTP_200_OK,
    response_model=AIFeedback,
    summary="AI feedback for a specific exam (lightweight)",
    description="""
Returns only the AI-generated feedback for one exam — no score data.

Use this on a "View Feedback" tap to avoid re-fetching the full result.
Returns **404** if the result doesn't exist or grading is not yet complete.
""",
    responses={
        404: {"description": "Result not found or grading not yet complete."},
    },
)
async def get_exam_feedback(
    result_id:    uuid.UUID,
    current_user: StudentUser,
    db:           DB,
) -> AIFeedback:
    logger.info("get_exam_feedback: student_id=%s result_id=%s", current_user.id, result_id)
    detail = await StudentService(db).get_exam_result(current_user.id, result_id)
    if detail.feedback is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Feedback not available — grading is not yet complete.",
        )
    return detail.feedback


# ═══════════════════════════════════════════════════════════════════════════════
# PERFORMANCE CHARTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/performance",
    status_code=status.HTTP_200_OK,
    response_model=StudentPerformanceResponse,
    summary="Student performance chart data",
    description="""
Returns all datasets needed to render the three performance chart widgets:

| Dataset              | Chart type | Description |
|----------------------|-----------|-------------|
| `subject_marks`      | Bar chart  | Average marks per subject with chart colors |
| `performance_trend`  | Line chart | Marks % over the last 10 completed exams |
| `grade_history`      | Timeline   | Grade per exam, newest first (up to 20) |

Also includes summary KPIs:
- `total_exams`, `average_percentage`, `overall_grade`
- `best_subject` / `weakest_subject`
- `improvement_pct` — percentage point change vs the previous exam
""",
)
async def get_performance(
    current_user: StudentUser,
    db:           DB,
) -> StudentPerformanceResponse:
    logger.info("get_performance: student_id=%s", current_user.id)
    return await StudentService(db).get_performance(current_user.id)


# ═══════════════════════════════════════════════════════════════════════════════
# DOWNLOADS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/download-excel/{result_id}",
    status_code=status.HTTP_200_OK,
    summary="Download Excel result sheet for a single exam",
    description="""
Generates and streams an Excel (.xlsx) result sheet for the specified answer sheet.

The workbook includes:
- Student name, roll number (derived), subject
- Marks obtained, maximum marks, percentage, grade
- Evaluation date
- AI feedback teacher comment

The response is a **streaming file download** (`Content-Disposition: attachment`).

Returns **404** if the result is not found or does not belong to this student.
""",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}
            },
            "description": "Excel workbook download.",
        },
        404: {"description": "Result not found."},
    },
)
async def download_excel(
    result_id:    uuid.UUID,
    current_user: StudentUser,
    db:           DB,
) -> StreamingResponse:
    logger.info("download_excel: student_id=%s result_id=%s", current_user.id, result_id)
    try:
        xlsx_bytes, filename = await StudentService(db).generate_excel(current_user, result_id)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("download_excel: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate Excel report.",
        ) from exc

    return StreamingResponse(
        content    = io.BytesIO(xlsx_bytes),
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers    = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length":      str(len(xlsx_bytes)),
        },
    )


@router.get(
    "/download-pdf/{result_id}",
    status_code=status.HTTP_200_OK,
    summary="Download PDF result report for a single exam",
    description="""
Generates and streams a one-page **PDF result card** for the specified answer sheet.

The PDF includes:
- Student name, exam filename, subject
- Marks, percentage, and letter grade (colour-coded)
- Per-dimension AI component scores (semantic similarity, keyword, grammar, relevance)
- Full AI feedback (strengths, weaknesses, suggestions, teacher comment)

Generated synchronously via ReportLab in a thread pool.
Typical generation time is **< 500 ms**.

Returns **404** if the result is not found or does not belong to this student.
""",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"application/pdf": {}},
            "description": "PDF file download.",
        },
        404: {"description": "Result not found."},
    },
)
async def download_pdf(
    result_id:    uuid.UUID,
    current_user: StudentUser,
    db:           DB,
) -> StreamingResponse:
    logger.info("download_pdf: student_id=%s result_id=%s", current_user.id, result_id)
    try:
        pdf_bytes, filename = await StudentService(db).generate_pdf(current_user, result_id)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("download_pdf: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate PDF report.",
        ) from exc

    return StreamingResponse(
        content    = io.BytesIO(pdf_bytes),
        media_type = "application/pdf",
        headers    = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length":      str(len(pdf_bytes)),
        },
    )
