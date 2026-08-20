"""
backend/api/teacher.py

FastAPI router for the TopperGrade Teacher Dashboard.
Prefix: /api/v1/teacher   Tag: Teacher

All routes require a valid JWT Bearer token with role TEACHER or ADMIN.
STUDENT role is denied (403).

Endpoints
---------
GET   /teacher/profile                  — teacher profile with aggregate stats
PATCH /teacher/profile                  — update name / email / password / subjects / classes

GET   /teacher/dashboard                — KPIs + subject/class stats
GET   /teacher/exams                    — paginated exam list (conceptual)

POST  /teacher/exams                    — create a new exam (conceptual — no Exam model yet)
POST  /teacher/upload-answer-key        — upload official answer key for an exam
POST  /teacher/upload-answer-sheets     — single or multi-file answer sheet upload
POST  /teacher/start-evaluation         — queue answer sheets for OCR + AI grading

GET   /teacher/results                  — paginated results table with class stats
GET   /teacher/export-excel             — download results as .xlsx
GET   /teacher/export-pdf               — download class results as .pdf

Architecture note
-----------------
This router intentionally uses a different URL prefix (/teacher) from the
existing /dashboard router, which will be migrated here once the service
layer is fully wired.  The two routers currently coexist without conflict.
"""

import io
import logging
import uuid
from datetime import date
from typing import Annotated, List, Optional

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

from database.config import DBSession
from models.user import User, UserRole
from schemas.teacher import (
    BulkSheetUploadResponse,
    GradeDistributionEntry,  # noqa: F401 — exported via response_model
    StartEvaluationRequest,
    StartEvaluationResponse,
    TeacherExamListResponse,
    TeacherProfile,
    TeacherProfileResponse,
    TeacherProfileUpdate,
    TeacherResultsResponse,
    TeacherStats,
    SheetEvaluationDetail,
)
from services.auth_service import get_current_user
from services.teacher_service import TeacherService

logger = logging.getLogger(__name__)

# ─── Router ───────────────────────────────────────────────────────────────────

router = APIRouter(
    prefix="/teacher",
    tags=["Teacher"],
    responses={
        401: {
            "description": "Not authenticated.",
            "content": {"application/json": {"example": {"detail": "Not authenticated."}}},
        },
        403: {
            "description": "Teachers and Admins only.",
            "content": {"application/json": {"example": {"detail": "Only teachers can access this section."}}},
        },
    },
)

# ─── Auth + DB dependencies ───────────────────────────────────────────────────

CurrentUser = Annotated[User, Depends(get_current_user)]


def _require_teacher(current_user: CurrentUser) -> User:
    role = (
        current_user.role.value
        if hasattr(current_user.role, "value")
        else str(current_user.role)
    )
    if role not in (UserRole.TEACHER.value, UserRole.ADMIN.value):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only teachers can access this section.",
        )
    return current_user


TeacherUser = Annotated[User, Depends(_require_teacher)]
DB = DBSession


# ═══════════════════════════════════════════════════════════════════════════════
# PROFILE
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/profile",
    status_code=status.HTTP_200_OK,
    response_model=TeacherProfile,
    summary="Get teacher profile",
    description="""
Returns the authenticated teacher's profile including:

- Name, email, verified status, join date
- Subjects and classes they teach *(stored externally — empty until profile extension)*
- Aggregate upload and evaluation counts
""",
)
async def get_teacher_profile(
    current_user: TeacherUser,
    db:           DB,
) -> TeacherProfile:
    logger.info("get_teacher_profile: teacher_id=%s", current_user.id)
    return await TeacherService(db).get_profile(current_user)


@router.patch(
    "/profile",
    status_code=status.HTTP_200_OK,
    response_model=TeacherProfileResponse,
    summary="Update teacher profile",
    description="""
Update name, email, subjects, classes, or password.

**Password change** requires `current_password` + `new_password`.
**Email change** marks `is_verified = False` until re-verified.
""",
    responses={
        400: {"description": "Incorrect current_password or validation error."},
        409: {"description": "Email already registered to another account."},
    },
)
async def update_teacher_profile(
    payload:      TeacherProfileUpdate,
    current_user: TeacherUser,
    db:           DB,
) -> TeacherProfileResponse:
    logger.info("update_teacher_profile: teacher_id=%s", current_user.id)
    updated = await TeacherService(db).update_profile(current_user, payload)
    return TeacherProfileResponse(profile=updated)


# ═══════════════════════════════════════════════════════════════════════════════
# DASHBOARD
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/dashboard",
    status_code=status.HTTP_200_OK,
    response_model=TeacherStats,
    summary="Teacher dashboard KPIs and statistics",
    description="""
Returns all KPIs and breakdown charts needed for the teacher dashboard home page:

| Section           | Description |
|-------------------|-------------|
| **Counts**        | Total uploads, evaluations (completed / pending / failed) |
| **Average marks** | Platform-wide average marks % across all evaluated sheets |
| **Pass rate**     | % of sheets that scored ≥ 33 % |
| **Subject stats** | Per-subject average, pass rate, top grade |
| **Class stats**   | Per-class average, student count |

*Data is computed live from the AnswerSheet table. Add Redis caching when traffic grows.*
""",
)
async def get_teacher_dashboard(
    current_user: TeacherUser,
    db:           DB,
) -> TeacherStats:
    logger.info("get_teacher_dashboard: teacher_id=%s", current_user.id)
    try:
        return await TeacherService(db).get_stats(current_user.id)
    except Exception as exc:
        logger.exception("get_teacher_dashboard: error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to load dashboard statistics.",
        ) from exc


# ═══════════════════════════════════════════════════════════════════════════════
# EXAMS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/exams",
    status_code=status.HTTP_200_OK,
    response_model=TeacherExamListResponse,
    summary="List teacher's exams (paginated)",
    description="""
Returns a paginated list of the teacher's exams.

> **Note:** Until the `Exam` ORM model is added, exams are derived from the
> teacher's AnswerSheet uploads grouped by subject. Each group represents one
> conceptual exam. Marks and grades are AI-evaluated results.

**Query parameters:** `page`, `page_size` (max 100)
""",
)
async def list_teacher_exams(
    current_user: TeacherUser,
    db:           DB,
    page:      int = Query(default=1,  ge=1,        description="Page number."),
    page_size: int = Query(default=20, ge=1, le=100, description="Items per page."),
) -> TeacherExamListResponse:
    logger.info("list_teacher_exams: teacher_id=%s page=%d", current_user.id, page)
    return await TeacherService(db).list_exams(current_user.id, page=page, page_size=page_size)


@router.post(
    "/exams",
    status_code=status.HTTP_201_CREATED,
    summary="Create a new exam",
    description="""
Create a new exam record.

> **Architecture note:** The `Exam` ORM model does not yet exist.
> This endpoint validates the payload and returns a well-formed response
> but does **not** persist to the database.
>
> TODO: add `models/exam.py` and wire this to a real DB INSERT.

After creation the exam is in **DRAFT** status until an answer key is uploaded.
""",
    responses={
        201: {"description": "Exam created (conceptual — no DB persistence yet)."},
    },
)
async def create_exam(
    current_user: TeacherUser,
    db:           DB,
    exam_name:     str   = Query(..., description="Descriptive exam name."),
    subject:       str   = Query(..., description="Subject name."),
    class_name:    str   = Query(..., description="Class or section."),
    maximum_marks: float = Query(default=100.0, ge=1, le=1000, description="Maximum marks."),
    exam_date:     Optional[date] = Query(default=None, description="Exam date (YYYY-MM-DD)."),
    description:   Optional[str] = Query(default=None, description="Optional exam notes."),
) -> dict:
    """
    TODO: Replace with TeacherService(db).create_exam(payload, current_user.id)
    once the Exam ORM model is available.
    """
    import datetime as _dt  # noqa: PLC0415
    exam_id = uuid.uuid4()
    logger.info("create_exam: teacher_id=%s exam_name=%r subject=%r", current_user.id, exam_name, subject)
    return {
        "id":             str(exam_id),
        "exam_name":      exam_name,
        "subject":        subject,
        "class_name":     class_name,
        "maximum_marks":  maximum_marks,
        "exam_date":      str(exam_date or _dt.date.today()),
        "description":    description,
        "status":         "draft",
        "has_answer_key": False,
        "created_by_id":  str(current_user.id),
        "created_at":     _dt.datetime.now(_dt.timezone.utc).isoformat(),
        "message":        "Exam created. Upload an answer key to activate it.",
        "note":           "This is a conceptual response — DB persistence requires the Exam model.",
    }


# ═══════════════════════════════════════════════════════════════════════════════
# ANSWER KEY UPLOAD
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/upload-answer-key",
    status_code=status.HTTP_201_CREATED,
    summary="Upload official answer key for an exam",
    description="""
Upload the model answer key that will be used as the grading reference.

**Supported formats:** PDF · DOCX · TXT  
**Maximum size:** 20 MB

The file is stored to `uploads/answer_keys/` on the server.

> TODO: persist metadata to an `AnswerKey` table and link to the Exam model.

**Query parameter:** `exam_id` — the UUID of the exam to attach the key to.
""",
    responses={
        400: {"description": "Empty file."},
        413: {"description": "File exceeds the 20 MB limit."},
        415: {"description": "Unsupported format (PDF, DOCX, TXT only)."},
    },
)
async def upload_answer_key(
    current_user: TeacherUser,
    db:           DB,
    exam_id: str = Query(..., description="Exam UUID to attach the answer key to."),
    file: UploadFile = File(..., description="Answer key file (PDF / DOCX / TXT, max 20 MB)."),
) -> dict:
    logger.info(
        "upload_answer_key: teacher_id=%s exam_id=%s file=%r",
        current_user.id, exam_id, file.filename,
    )
    try:
        metadata = await TeacherService(db).save_answer_key(current_user.id, exam_id, file)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("upload_answer_key: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save answer key.",
        ) from exc
    return metadata


# ═══════════════════════════════════════════════════════════════════════════════
# ANSWER SHEET UPLOAD
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/upload-answer-sheets",
    status_code=status.HTTP_201_CREATED,
    response_model=BulkSheetUploadResponse,
    summary="Upload student answer sheets (single or bulk)",
    description=f"""
Upload one or more student answer sheets for OCR and AI grading.

**Supported formats:** PDF · PNG · JPG · JPEG  
**Maximum size per file:** 50 MB  
**Maximum files per request:** 200

Each file is validated independently. Files that fail are listed in `errors`
without aborting the successful uploads.

After upload, OCR and grading are triggered automatically in the background.
Poll `GET /teacher/results` to track progress.
""",
    responses={
        400: {"description": "No valid files, or too many files."},
        413: {"description": "One or more files exceed the 50 MB limit."},
        415: {"description": "Unsupported file type."},
    },
)
async def upload_answer_sheets(
    current_user: TeacherUser,
    db:           DB,
    files: List[UploadFile] = File(..., description="Answer sheet files (PDF / PNG / JPG / JPEG, max 50 MB each)."),
) -> BulkSheetUploadResponse:
    logger.info(
        "upload_answer_sheets: teacher_id=%s file_count=%d",
        current_user.id, len(files),
    )
    try:
        return await TeacherService(db).upload_sheets(current_user.id, files)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("upload_answer_sheets: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to process file uploads.",
        ) from exc


# ═══════════════════════════════════════════════════════════════════════════════
# AI EVALUATION
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/start-evaluation",
    status_code=status.HTTP_200_OK,
    response_model=StartEvaluationResponse,
    summary="Start AI evaluation for answer sheets",
    description="""
Queue answer sheets for OCR + AI grading.

**Evaluation modes:**
| Mode          | Description |
|---------------|-------------|
| `all_pending` | Every sheet not yet graded (default) |
| `all_sheets`  | Re-grade everything including already-completed sheets |
| `specific`    | Grade only the UUIDs listed in `sheet_ids` |

**Optional filters:** `subject`, `class_name` narrow down which sheets are queued.

> **Background processing:** Sheets are immediately marked `grading_running`.
> In production, this triggers Celery OCR + grading tasks.
>
> TODO: push tasks onto the Celery queue instead of just updating status flags.
""",
    responses={
        422: {"description": "mode='specific' requires sheet_ids list."},
    },
)
async def start_evaluation(
    payload:      StartEvaluationRequest,
    current_user: TeacherUser,
    db:           DB,
) -> StartEvaluationResponse:
    logger.info(
        "start_evaluation: teacher_id=%s mode=%s",
        current_user.id, payload.mode,
    )
    try:
        return await TeacherService(db).start_evaluation(current_user.id, payload)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("start_evaluation: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to start evaluation.",
        ) from exc


# ═══════════════════════════════════════════════════════════════════════════════
# RESULTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/results",
    status_code=status.HTTP_200_OK,
    response_model=TeacherResultsResponse,
    summary="View all student results with class statistics",
    description="""
Returns a paginated results table for all answer sheets uploaded by this teacher,
along with class-level aggregate statistics.

**Filters:**
- `subject`     — filter by subject name (case-insensitive)
- `class_name`  — filter by class / section
- `from_date` / `to_date` — date range (YYYY-MM-DD)
- `search`      — search by file name or roll number

**Aggregate stats always returned:**
- Class average marks %, highest, lowest, pass/fail count

**Sorting:** newest uploads first.
""",
)
async def get_teacher_results(
    current_user: TeacherUser,
    db:           DB,
    page:       int            = Query(default=1,    ge=1,        description="Page number."),
    page_size:  int            = Query(default=20,   ge=1, le=100, description="Rows per page."),
    subject:    Optional[str]  = Query(default=None, description="Filter by subject."),
    class_name: Optional[str]  = Query(default=None, description="Filter by class."),
    from_date:  Optional[date] = Query(default=None, description="Start date (YYYY-MM-DD)."),
    to_date:    Optional[date] = Query(default=None, description="End date (YYYY-MM-DD)."),
    search:     Optional[str]  = Query(default=None, description="Search by filename or roll number."),
) -> TeacherResultsResponse:
    logger.info(
        "get_teacher_results: teacher_id=%s page=%d subject=%r class=%r",
        current_user.id, page, subject, class_name,
    )
    try:
        return await TeacherService(db).get_results(
            current_user.id,
            page=page,
            page_size=page_size,
            subject=subject,
            class_name=class_name,
            from_date=from_date,
            to_date=to_date,
            search=search,
        )
    except Exception as exc:
        logger.exception("get_teacher_results: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch results.",
        ) from exc


@router.get(
    "/sheets/{sheet_id}",
    status_code=status.HTTP_200_OK,
    response_model=SheetEvaluationDetail,
    summary="Get answer sheet detail for evaluation viewer",
    description="Returns metadata for the PDF evaluation page (status, subject, filename, etc.).",
    responses={
        404: {"description": "Answer sheet not found."},
    },
)
async def get_sheet_detail(
    sheet_id: str,
    current_user: TeacherUser,
    db: DB,
) -> SheetEvaluationDetail:
    logger.info("get_sheet_detail: teacher_id=%s sheet_id=%s", current_user.id, sheet_id)
    return await TeacherService(db).get_sheet_detail(str(current_user.id), sheet_id)


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/export-excel",
    status_code=status.HTTP_200_OK,
    summary="Download all results as an Excel workbook",
    description="""
Generates and streams an Excel (.xlsx) result sheet for all evaluated answer sheets.

Columns include: Student Name/File, Roll Number, Subject, Class, Marks, Max Marks,
Percentage, Grade, Evaluation Date, and (optionally) AI Feedback.

**Optional query filters:** `subject`, `class_name`, `from_date`, `to_date`  
**Options:** `include_feedback` (default `true`), `pass_mark` (default `33.0`)

The response is a **streaming file download**.
""",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}
            },
            "description": "Excel workbook download.",
        }
    },
)
async def export_excel(
    current_user:     TeacherUser,
    db:               DB,
    subject:          Optional[str]  = Query(default=None, description="Filter by subject."),
    class_name:       Optional[str]  = Query(default=None, description="Filter by class."),
    from_date:        Optional[date] = Query(default=None, description="Start date."),
    to_date:          Optional[date] = Query(default=None, description="End date."),
    include_feedback: bool           = Query(default=True,  description="Include AI feedback column."),
    pass_mark:        float          = Query(default=33.0,  ge=1.0, le=100.0, description="Pass threshold %."),
) -> StreamingResponse:
    logger.info(
        "export_excel: teacher_id=%s subject=%r class=%r",
        current_user.id, subject, class_name,
    )
    try:
        xlsx_bytes, filename = await TeacherService(db).export_excel(
            current_user.id,
            subject=subject,
            class_name=class_name,
            from_date=from_date,
            to_date=to_date,
            include_feedback=include_feedback,
            pass_mark=pass_mark,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("export_excel: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate Excel export.",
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
    "/export-pdf",
    status_code=status.HTTP_200_OK,
    summary="Download class results as a PDF report",
    description="""
Generates and streams a landscape A4 PDF class results report.

The PDF includes:
- Header with teacher name, class, subject, and generation timestamp
- Summary stats (total sheets, evaluated count, average %, pass count)
- Full table with per-sheet results, colour-coded grade column
- Footer with disclaimer

**Optional query filters:** `subject`, `class_name`, `from_date`, `to_date`

Generated via ReportLab in a thread pool. Typical time: **< 1 second** for ≤ 500 rows.
""",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"application/pdf": {}},
            "description": "PDF file download.",
        }
    },
)
async def export_pdf(
    current_user: TeacherUser,
    db:           DB,
    subject:      Optional[str]  = Query(default=None, description="Filter by subject."),
    class_name:   Optional[str]  = Query(default=None, description="Filter by class."),
    from_date:    Optional[date] = Query(default=None, description="Start date."),
    to_date:      Optional[date] = Query(default=None, description="End date."),
) -> StreamingResponse:
    logger.info(
        "export_pdf: teacher_id=%s subject=%r class=%r",
        current_user.id, subject, class_name,
    )
    try:
        pdf_bytes, filename = await TeacherService(db).export_pdf(
            current_user,
            subject=subject,
            class_name=class_name,
            from_date=from_date,
            to_date=to_date,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("export_pdf: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate PDF export.",
        ) from exc

    return StreamingResponse(
        content    = io.BytesIO(pdf_bytes),
        media_type = "application/pdf",
        headers    = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length":      str(len(pdf_bytes)),
        },
    )
