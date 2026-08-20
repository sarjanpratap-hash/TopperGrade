"""
backend/api/dashboard.py

FastAPI router for the TopperGrade Teacher Dashboard.

All routes are prefixed with /api/v1/dashboard and tagged "Dashboard"
so they appear as a single Swagger group.

Endpoints
---------
POST   /exams                                  — Create a new exam
GET    /exams                                  — List teacher's exams (paginated)
GET    /exams/{exam_id}                        — Get exam details
PATCH  /exams/{exam_id}                        — Update exam metadata
DELETE /exams/{exam_id}                        — Delete (soft) an exam

POST   /exams/{exam_id}/answer-key             — Upload official answer key
POST   /exams/{exam_id}/answer-sheets          — Upload single student answer sheet
POST   /exams/{exam_id}/answer-sheets/bulk     — Bulk upload student answer sheets

GET    /exams/{exam_id}/status                 — Processing pipeline status
GET    /exams/{exam_id}/results                — Paginated results table
GET    /exams/{exam_id}/analytics              — Dashboard analytics & stats

POST   /exams/{exam_id}/export                 — Export results (Excel / CSV / PDF)

NOTE: This router ships with fully wired Swagger docs and dependency injection.
      The business logic (DB queries, file I/O, export generation) lives in
      dedicated service classes — not inline in the route handlers.
      Those services will be implemented in backend/services/dashboard_service.py.
      Until that file exists, stub implementations are used so the Swagger UI
      is fully browsable and integration tests can be written immediately.
"""

import logging
import uuid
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

from schemas.dashboard import (
    AnswerKeyUploadResponse,
    AnswerSheetUploadResponse,
    BulkUploadSummary,
    DashboardAnalytics,
    ExamCreate,
    ExamResponse,
    ExamStatus,
    ExamUpdate,
    ExportFormat,
    ExportRequest,
    ProcessingStatus,
    ProcessingStatusSummary,
    ResultsTableResponse,
)
from services.auth_service import get_current_user
from models.user import User

logger = logging.getLogger(__name__)

# ─── Constants ────────────────────────────────────────────────────────────────

_ANSWER_KEY_ALLOWED_TYPES = frozenset({
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",  # .docx
    "text/plain",
})
_ANSWER_KEY_ALLOWED_EXT = frozenset({"pdf", "docx", "txt"})
_SHEET_ALLOWED_TYPES = frozenset({
    "application/pdf",
    "image/png",
    "image/jpeg",
})
_MAX_ANSWER_KEY_SIZE  = 20 * 1024 * 1024   # 20 MB
_MAX_ANSWER_SHEET_SIZE = 50 * 1024 * 1024  # 50 MB
_MAX_BULK_FILES        = 200               # maximum answer sheets per bulk upload

# ─── Router ───────────────────────────────────────────────────────────────────

router = APIRouter(
    prefix="/dashboard",
    tags=["Dashboard"],
    responses={
        401: {
            "description": "Not authenticated.",
            "content": {"application/json": {"example": {"detail": "Not authenticated."}}},
        },
        403: {
            "description": "Insufficient permissions.",
            "content": {"application/json": {"example": {"detail": "Only teachers and admins can access the dashboard."}}},
        },
        422: {
            "description": "Request validation failed.",
            "content": {
                "application/json": {
                    "example": {
                        "status": "error",
                        "code": 422,
                        "detail": "Request validation failed.",
                        "errors": [{"field": "exam_name", "message": "...", "type": "..."}],
                    }
                }
            },
        },
    },
)

# ─── Auth dependency ──────────────────────────────────────────────────────────

CurrentUser = Annotated[User, Depends(get_current_user)]


def _require_teacher_or_admin(current_user: CurrentUser) -> User:
    """
    Dependency that permits only TEACHER and ADMIN role users.
    Students are explicitly denied access to the dashboard.
    """
    from models.user import UserRole
    if current_user.role not in (UserRole.TEACHER, UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only teachers and admins can access the dashboard.",
        )
    return current_user


TeacherUser = Annotated[User, Depends(_require_teacher_or_admin)]


# ═══════════════════════════════════════════════════════════════════════════════
# EXAM MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/exams",
    status_code=status.HTTP_201_CREATED,
    response_model=ExamResponse,
    summary="Create a new exam",
    description="""
Create a new exam record.

After creation the exam is in **DRAFT** status until an official answer key is uploaded.

The `exam_date` field accepts ISO 8601 date strings (`YYYY-MM-DD`).
""",
    responses={
        201: {"description": "Exam created successfully."},
        409: {"description": "An exam with the same name already exists for this class."},
    },
)
async def create_exam(
    payload: ExamCreate,
    current_user: TeacherUser,
) -> ExamResponse:
    logger.info(
        "create_exam: user=%s exam_name=%r subject=%r",
        current_user.id, payload.exam_name, payload.subject,
    )
    # ── TODO: replace stub with DashboardService(db).create_exam(payload, current_user.id) ──
    import datetime as _dt
    return ExamResponse(
        id=uuid.uuid4(),
        exam_name=payload.exam_name,
        subject=payload.subject,
        class_name=payload.class_name,
        maximum_marks=payload.maximum_marks,
        exam_date=payload.exam_date,
        description=payload.description,
        status=ExamStatus.DRAFT,
        has_answer_key=False,
        total_students=0,
        processed_count=0,
        failed_count=0,
        created_by_id=current_user.id,
        created_at=_dt.datetime.now(_dt.timezone.utc),
        updated_at=_dt.datetime.now(_dt.timezone.utc),
    )


@router.get(
    "/exams",
    status_code=status.HTTP_200_OK,
    response_model=list[ExamResponse],
    summary="List all exams created by the authenticated teacher",
    description="""
Returns all exams owned by the authenticated teacher, sorted by `exam_date` descending.

Use `status` query param to filter by lifecycle state.
""",
)
async def list_exams(
    current_user: TeacherUser,
    exam_status: Optional[ExamStatus] = Query(default=None, alias="status", description="Filter by exam status."),
    page:      int = Query(default=1,  ge=1,  description="Page number (1-based)."),
    page_size: int = Query(default=20, ge=1, le=100, description="Results per page."),
) -> list[ExamResponse]:
    logger.info("list_exams: user=%s status=%s page=%d", current_user.id, exam_status, page)
    # ── TODO: DashboardService(db).list_exams(current_user.id, exam_status, page, page_size) ──
    return []


@router.get(
    "/exams/{exam_id}",
    status_code=status.HTTP_200_OK,
    response_model=ExamResponse,
    summary="Get exam details by ID",
    responses={
        404: {"description": "Exam not found."},
    },
)
async def get_exam(
    exam_id: uuid.UUID,
    current_user: TeacherUser,
) -> ExamResponse:
    logger.info("get_exam: user=%s exam_id=%s", current_user.id, exam_id)
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Exam {exam_id} not found.")


@router.patch(
    "/exams/{exam_id}",
    status_code=status.HTTP_200_OK,
    response_model=ExamResponse,
    summary="Update exam metadata",
    description="Only DRAFT and ACTIVE exams can be updated. Completed / Archived exams are read-only.",
    responses={
        404: {"description": "Exam not found."},
        409: {"description": "Exam cannot be updated in its current state."},
    },
)
async def update_exam(
    exam_id: uuid.UUID,
    payload: ExamUpdate,
    current_user: TeacherUser,
) -> ExamResponse:
    logger.info("update_exam: user=%s exam_id=%s", current_user.id, exam_id)
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Exam {exam_id} not found.")


@router.delete(
    "/exams/{exam_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Soft-delete an exam",
    description="""
Marks the exam as ARCHIVED rather than deleting the row.
All uploaded files and results are preserved for audit purposes.

Hard deletion is not exposed via the API — use a DB-level migration for GDPR erasure requests.
""",
    responses={
        204: {"description": "Exam archived successfully."},
        404: {"description": "Exam not found."},
    },
)
async def delete_exam(
    exam_id: uuid.UUID,
    current_user: TeacherUser,
) -> None:
    logger.info("delete_exam: user=%s exam_id=%s", current_user.id, exam_id)
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Exam {exam_id} not found.")


# ═══════════════════════════════════════════════════════════════════════════════
# ANSWER KEY UPLOAD
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/exams/{exam_id}/answer-key",
    status_code=status.HTTP_201_CREATED,
    response_model=AnswerKeyUploadResponse,
    summary="Upload the official answer key for an exam",
    description="""
Upload the model answer key that will be used as the grading reference.

**Supported formats:** PDF · DOCX · TXT  
**Maximum size:** 20 MB

Uploading an answer key transitions the exam from **DRAFT → ACTIVE**,
enabling student answer-sheet uploads.

Only one answer key is stored per exam — re-uploading replaces the existing key.
""",
    responses={
        400: {"description": "Empty file or unsupported format."},
        404: {"description": "Exam not found."},
        413: {"description": "File exceeds the 20 MB limit."},
        415: {"description": "Unsupported file type (only PDF, DOCX, TXT accepted)."},
    },
)
async def upload_answer_key(
    exam_id: uuid.UUID,
    current_user: TeacherUser,
    file: UploadFile = File(..., description="Answer key file (PDF, DOCX, or TXT — max 20 MB)."),
) -> AnswerKeyUploadResponse:
    filename = file.filename or ""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    if ext not in _ANSWER_KEY_ALLOWED_EXT:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"'{filename}' has an unsupported type. Allowed: PDF, DOCX, TXT.",
        )

    content = await file.read()
    if len(content) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    if len(content) > _MAX_ANSWER_KEY_SIZE:
        size_mb = len(content) / (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File size ({size_mb:.1f} MB) exceeds the 20 MB limit.",
        )

    logger.info(
        "upload_answer_key: user=%s exam_id=%s file=%r size=%d",
        current_user.id, exam_id, filename, len(content),
    )
    # ── TODO: DashboardService(db).save_answer_key(exam_id, filename, content, current_user.id) ──
    return AnswerKeyUploadResponse(
        file_id=uuid.uuid4(),
        exam_id=exam_id,
        filename=filename,
        file_type=file.content_type or f"application/{ext}",
        file_size=len(content),
        status="uploaded",
    )


# ═══════════════════════════════════════════════════════════════════════════════
# STUDENT ANSWER SHEET UPLOAD
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/exams/{exam_id}/answer-sheets",
    status_code=status.HTTP_201_CREATED,
    response_model=AnswerSheetUploadResponse,
    summary="Upload a single student answer sheet",
    description="""
Upload one student answer sheet for OCR and AI grading.

**Supported formats:** PDF · PNG · JPG / JPEG  
**Maximum size:** 50 MB per file

The response is returned immediately after the file is saved to disk.
OCR and grading are processed asynchronously in the background.
Poll `GET /exams/{exam_id}/status` to track progress.
""",
    responses={
        400: {"description": "Empty or corrupted file."},
        404: {"description": "Exam not found or answer key not yet uploaded."},
        413: {"description": "File exceeds the 50 MB limit."},
        415: {"description": "Unsupported file type (PDF, PNG, JPG, JPEG only)."},
    },
)
async def upload_answer_sheet(
    exam_id: uuid.UUID,
    current_user: TeacherUser,
    file: UploadFile = File(..., description="Student answer sheet (PDF / PNG / JPG / JPEG — max 50 MB)."),
) -> AnswerSheetUploadResponse:
    filename = file.filename or ""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    if ext not in {"pdf", "png", "jpg", "jpeg"}:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"'{filename}' has an unsupported type. Allowed: PDF, PNG, JPG, JPEG.",
        )

    content = await file.read()
    if len(content) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    if len(content) > _MAX_ANSWER_SHEET_SIZE:
        size_mb = len(content) / (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File size ({size_mb:.1f} MB) exceeds the 50 MB limit.",
        )

    stored_name = f"{uuid.uuid4()}.{ext}"
    logger.info(
        "upload_answer_sheet: user=%s exam_id=%s file=%r size=%d",
        current_user.id, exam_id, filename, len(content),
    )
    # ── TODO: UploadService(db).upload_answer_sheet(file, user_id, exam_id) ──
    return AnswerSheetUploadResponse(
        id=uuid.uuid4(),
        exam_id=exam_id,
        original_filename=filename,
        stored_filename=stored_name,
        file_size=len(content),
        status=ProcessingStatus.UPLOADED,
    )


@router.post(
    "/exams/{exam_id}/answer-sheets/bulk",
    status_code=status.HTTP_201_CREATED,
    response_model=BulkUploadSummary,
    summary="Bulk upload multiple student answer sheets",
    description=f"""
Upload up to **{_MAX_BULK_FILES} answer sheets** in a single multipart request.

Each file is validated independently.  Files that fail validation are reported
in the `errors` list without aborting the successful uploads.

**Supported formats:** PDF · PNG · JPG / JPEG  
**Maximum size per file:** 50 MB
""",
    responses={
        400: {"description": "No valid files in the request."},
        404: {"description": "Exam not found."},
    },
)
async def bulk_upload_answer_sheets(
    exam_id: uuid.UUID,
    current_user: TeacherUser,
    files: list[UploadFile] = File(..., description="List of answer sheet files."),
) -> BulkUploadSummary:
    if len(files) > _MAX_BULK_FILES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Maximum {_MAX_BULK_FILES} files allowed per bulk upload.",
        )

    uploaded: list[AnswerSheetUploadResponse] = []
    errors:   list[dict[str, str]] = []

    for file in files:
        filename = file.filename or ""
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

        if ext not in {"pdf", "png", "jpg", "jpeg"}:
            errors.append({"filename": filename, "reason": f"Unsupported type '.{ext}'."})
            continue

        content = await file.read()
        if len(content) == 0:
            errors.append({"filename": filename, "reason": "File is empty."})
            continue
        if len(content) > _MAX_ANSWER_SHEET_SIZE:
            size_mb = len(content) / (1024 * 1024)
            errors.append({"filename": filename, "reason": f"File size {size_mb:.1f} MB exceeds 50 MB limit."})
            continue

        stored_name = f"{uuid.uuid4()}.{ext}"
        # ── TODO: UploadService(db).upload_answer_sheet(file, user_id, exam_id) ──
        uploaded.append(AnswerSheetUploadResponse(
            id=uuid.uuid4(),
            exam_id=exam_id,
            original_filename=filename,
            stored_filename=stored_name,
            file_size=len(content),
            status=ProcessingStatus.UPLOADED,
        ))

    if not uploaded and errors:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No valid files were uploaded. Check the 'errors' list.",
        )

    logger.info(
        "bulk_upload: user=%s exam_id=%s success=%d failed=%d",
        current_user.id, exam_id, len(uploaded), len(errors),
    )
    return BulkUploadSummary(
        exam_id=exam_id,
        total_files=len(files),
        success_count=len(uploaded),
        failed_count=len(errors),
        uploaded=uploaded,
        errors=errors,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# PROCESSING STATUS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/exams/{exam_id}/status",
    status_code=status.HTTP_200_OK,
    response_model=ProcessingStatusSummary,
    summary="Get OCR and grading pipeline status for all answer sheets",
    description="""
Poll this endpoint to monitor the processing pipeline.

Returns:
- **Aggregate counters** — how many sheets are in each stage.
- **completion_percentage** — overall completion (0–100).
- **Per-sheet rows** — individual upload/OCR/grading status for every sheet.

Tip: poll every **5 seconds** while `completion_percentage < 100`.
""",
    responses={
        404: {"description": "Exam not found."},
    },
)
async def get_processing_status(
    exam_id: uuid.UUID,
    current_user: TeacherUser,
) -> ProcessingStatusSummary:
    logger.info("get_processing_status: user=%s exam_id=%s", current_user.id, exam_id)
    # ── TODO: DashboardService(db).get_processing_status(exam_id, current_user.id) ──
    return ProcessingStatusSummary(
        exam_id=exam_id,
        exam_name="",
        total=0,
        uploaded=0,
        ocr_running=0,
        grading_running=0,
        completed=0,
        failed=0,
        completion_percentage=0.0,
        items=[],
    )


# ═══════════════════════════════════════════════════════════════════════════════
# RESULTS TABLE
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/exams/{exam_id}/results",
    status_code=status.HTTP_200_OK,
    response_model=ResultsTableResponse,
    summary="Paginated results table for a completed exam",
    description="""
Returns all graded student results for an exam.

**Filtering / sorting:**
- `search`    — filter by student name or roll number (case-insensitive).
- `sort_by`   — column to sort: `marks` | `percentage` | `grade` | `student_name` | `roll_number`.
- `sort_order`— `asc` or `desc` (default `desc`).
- `status`    — filter to a specific pipeline status.
""",
    responses={
        404: {"description": "Exam not found."},
    },
)
async def get_results(
    exam_id: uuid.UUID,
    current_user: TeacherUser,
    page:       int = Query(default=1,   ge=1,               description="Page number."),
    page_size:  int = Query(default=20,  ge=1,  le=100,      description="Rows per page."),
    search:     Optional[str]            = Query(default=None, description="Search by name or roll number."),
    sort_by:    str                      = Query(default="marks", description="Sort column."),
    sort_order: str                      = Query(default="desc",  description="asc | desc"),
    result_status: Optional[ProcessingStatus] = Query(default=None, alias="status"),
) -> ResultsTableResponse:
    logger.info(
        "get_results: user=%s exam_id=%s page=%d search=%r",
        current_user.id, exam_id, page, search,
    )
    # ── TODO: DashboardService(db).get_results(exam_id, page, page_size, …) ──
    return ResultsTableResponse(
        exam_id=exam_id,
        exam_name="",
        subject="",
        total=0,
        page=page,
        page_size=page_size,
        pages=0,
        results=[],
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ANALYTICS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/exams/{exam_id}/analytics",
    status_code=status.HTTP_200_OK,
    response_model=DashboardAnalytics,
    summary="Dashboard analytics — average, highest, lowest marks, grade distribution",
    description="""
Returns aggregate statistics for a single exam:

- **Average / Highest / Lowest marks**
- **Pass percentage** (configurable pass mark via `pass_mark` query param)
- **Grade distribution** — count and percentage per grade (A+, A, B+, B, C, D, F)

These power the summary cards and charts at the top of the teacher dashboard.
""",
    responses={
        404: {"description": "Exam not found or no results available yet."},
    },
)
async def get_analytics(
    exam_id:   uuid.UUID,
    current_user: TeacherUser,
    pass_mark: float = Query(
        default=40.0,
        ge=0.0,
        le=100.0,
        description="Minimum percentage required to pass (default 40 %).",
    ),
) -> DashboardAnalytics:
    logger.info("get_analytics: user=%s exam_id=%s pass_mark=%.1f", current_user.id, exam_id, pass_mark)
    # ── TODO: DashboardService(db).compute_analytics(exam_id, pass_mark) ──
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"No results found for exam {exam_id}. Ensure grading is complete.",
    )


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORT
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/exams/{exam_id}/export",
    status_code=status.HTTP_200_OK,
    summary="Export results as Excel, CSV, or PDF",
    description="""
Generate and download a results export file.

| Format  | Content-Type                                                         | Extension |
|---------|----------------------------------------------------------------------|-----------|
| excel   | application/vnd.openxmlformats-officedocument.spreadsheetml.sheet   | .xlsx     |
| csv     | text/csv                                                             | .csv      |
| pdf     | application/pdf                                                      | .pdf      |

The response is a file download (`Content-Disposition: attachment`).

Set `include_feedback=true` to add AI-generated comments as extra columns.
""",
    responses={
        200: {"description": "Export file stream."},
        404: {"description": "Exam not found or no results available."},
    },
)
async def export_results(
    exam_id: uuid.UUID,
    payload: ExportRequest,
    current_user: TeacherUser,
) -> StreamingResponse:
    logger.info(
        "export_results: user=%s exam_id=%s format=%s",
        current_user.id, exam_id, payload.format.value,
    )

    _content_type_map = {
        ExportFormat.EXCEL: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ExportFormat.CSV:   "text/csv",
        ExportFormat.PDF:   "application/pdf",
    }
    _extension_map = {
        ExportFormat.EXCEL: "xlsx",
        ExportFormat.CSV:   "csv",
        ExportFormat.PDF:   "pdf",
    }

    content_type = _content_type_map[payload.format]
    extension    = _extension_map[payload.format]
    filename     = f"results_{exam_id}.{extension}"

    # ── TODO: ExportService(db).generate(exam_id, payload) → bytes ──
    # Stub: return empty file so the endpoint is exercisable immediately.
    stub_content = b""
    if payload.format == ExportFormat.CSV:
        stub_content = b"student_name,roll_number,marks,max_marks,percentage,grade\n"

    import io
    return StreamingResponse(
        content=io.BytesIO(stub_content),
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
