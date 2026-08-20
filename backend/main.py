"""
backend/main.py

TopperGrade FastAPI application — entry point.

Start the server
----------------
Development:
    uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000

Production:
    uvicorn backend.main:app --host 0.0.0.0 --port 8000 --workers 4 --no-access-log

Swagger UI  : http://localhost:8000/docs
ReDoc       : http://localhost:8000/redoc
OpenAPI JSON: http://localhost:8000/openapi.json
"""

import logging
import os
import sys
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from api.admin import router as admin_router
from api.auth import router as auth_router
from api.files import router as files_router
from api.payment import router as payment_router
from api.student import router as student_router
from api.subscription import router as subscription_router
from api.teacher import router as teacher_router
from api.evaluation import router as evaluation_router
from api.manual_evaluation import router as manual_evaluation_router
from api.exam import router as exam_router
from api.evaluation_pipeline import router as evaluation_pipeline_router
from api.debug import router as debug_router
from api.ocr import router as ocr_router
from api.result import router as result_router
from api.paper_generator import router as paper_generator_router
from database.config import AsyncEngine, AsyncSessionLocal, Base, connect_db, disconnect_db
from core.paths import get_upload_root

# ─── Logging ──────────────────────────────────────────────────────────────────
#
# Configure once at the top-level so all loggers in the package inherit
# the same format and level.  In production, swap the StreamHandler for
# a structured JSON handler (e.g. python-json-logger).

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s:%(lineno)d | %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
    stream=sys.stdout,
)

# Reduce noise from third-party libraries in production
logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

logger = logging.getLogger("toppergrade.main")


# ─── CORS origins ─────────────────────────────────────────────────────────────
#
# Override in production via the ALLOWED_ORIGINS env var:
#   ALLOWED_ORIGINS=https://app.toppergrade.com,https://admin.toppergrade.com

_raw_origins: str = os.getenv(
    "ALLOWED_ORIGINS",
    "http://localhost:3000,http://localhost:3001",
)
ALLOWED_ORIGINS: list[str] = [o.strip() for o in _raw_origins.split(",") if o.strip()]


# ─── OpenAPI tag metadata ─────────────────────────────────────────────────────

_OPENAPI_TAGS: list[dict[str, str]] = [
    {
        "name": "Authentication",
        "description": (
            "Register, login, Google OAuth, JWT refresh, "
            "forgot-password, and reset-password flows."
        ),
    },
    {
        "name": "OCR",
        "description": (
            "Extract raw text from uploaded answer sheets (PDF, PNG, JPG, JPEG).  "
            "Uses PaddleOCR as the primary engine with Tesseract as fallback.  "
            "Returns per-page text and confidence percentages."
        ),
    },
    {
        "name": "Evaluation",
        "description": (
            "AI Answer Sheet Evaluation Engine.  "
            "Accepts full OCR text + answer key, auto-detects questions, "
            "grades each answer with semantic similarity / keyword / grammar scoring, "
            "and returns per-question marks, feedback, and an overall grade."
        ),
    },
    {
        "name": "Results",
        "description": (
            "Excel Result Generator.  "
            "GET /results/export downloads a class result sheet (xlsx/csv) via query params.  "
            "POST /results/export/bulk accepts inline evaluation data for an instant download — "
            "no database lookup required."
        ),
    },
    {
        "name": "Payment",
        "description": (
            "Razorpay payment flows.  "
            "POST /payment/create-order → open checkout → POST /payment/verify → subscription activated.  "
            "POST /payment/webhook handles Razorpay server callbacks (HMAC-verified, no auth).  "
            "GET /payment/history returns user's transaction history.  "
            "GET /payment/invoice/{id} returns single invoice detail."
        ),
    },
    {
        "name": "Subscription",
        "description": (
            "Subscription plan lifecycle.  "
            "GET /subscription/plans lists all tiers (Free / Basic / Pro / Enterprise).  "
            "POST /subscription/create subscribes a user (Free: instant; paid: after payment/verify).  "
            "POST /subscription/upgrade switches active plan — cancels current, activates new.  "
            "POST /subscription/cancel ends the current subscription immediately or at cycle end."
        ),
    },
    {
        "name": "Teacher",
        "description": (
            "Teacher Dashboard module.  "
            "Requires `Teacher` or `Admin` role.  "
            "Provides profile management, exam lifecycle (create / answer-key / sheets), "
            "AI evaluation orchestration, paginated results with class statistics, "
            "and streaming Excel / PDF class report exports."
        ),
    },
    {
        "name": "Student",
        "description": (
            "Student Dashboard module.  "
            "Requires `Student` or `Admin` role (Teacher is denied).  "
            "Provides profile management, paginated exam history, AI feedback, "
            "performance charts (subject-wise marks, trend, grade history), "
            "and streaming Excel / PDF result downloads."
        ),
    },
    {
        "name": "Admin",
        "description": (
            "Admin Dashboard module.  "
            "Requires `Admin` role.  "
            "Provides platform-wide KPIs, grade & marks distribution, "
            "subject performance, upload/revenue trends, paginated recent uploads, "
            "activity feed, user management, subscription analytics, payments, "
            "and a full-platform Excel export."
        ),
    },
    {
        "name": "Health",
        "description": "Liveness and readiness probes for load-balancer health checks.",
    },
]


# ─── Environment validation ───────────────────────────────────────────────────


def _validate_environment() -> None:
    """
    Validate required environment variables.
    """

    from dotenv import load_dotenv

    load_dotenv()

    required = ["DATABASE_URL", "SECRET_KEY"]
    missing = [v for v in required if not os.getenv(v)]

    if missing:
        msg = (
            f"Cannot start TopperGrade API — missing required environment "
            f"variables: {', '.join(missing)}."
        )
        logger.critical(msg)
        raise RuntimeError(msg)

    secret_key = os.getenv("SECRET_KEY", "")

    if len(secret_key) < 10:
        logger.warning(
            "SECRET_KEY looks weak. Use a longer secret in production."
        )

    db_url = os.getenv("DATABASE_URL", "")

    if not (
        db_url.startswith("postgresql+asyncpg://")
        or db_url.startswith("sqlite+aiosqlite://")
    ):
        raise RuntimeError(
            "DATABASE_URL must start with "
            "'postgresql+asyncpg://' or 'sqlite+aiosqlite://'"
        )

    logger.info("Environment validation passed.")

# ─── Lifespan ─────────────────────────────────────────────────────────────────


@asynccontextmanager
async def lifespan(app: FastAPI):  # type: ignore[type-arg]
    """
    Async context manager that replaces the deprecated @app.on_event handlers.

    Startup  — runs before the first request is served.
    Shutdown — runs after the last request completes (Ctrl+C / SIGTERM).
    """

    # ── Startup ───────────────────────────────────────────────────────────────
    logger.info("=" * 60)
    logger.info("  TopperGrade API  v1.0.0  —  Starting up")
    logger.info("=" * 60)

    _validate_environment()

    logger.info("Verifying database connectivity …")
    try:
        await connect_db()
        logger.info("Database connection verified successfully.")
    except Exception as exc:
        logger.critical("Database connection failed: %s", exc, exc_info=True)
        raise

    # Ensure all ORM tables exist (safe to repeat; no-op if already present)
    import models  # noqa: F401 — registers all mapped classes with Base
    async with AsyncEngine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database tables verified / created.")

    # Lightweight additive migrations: add missing columns without Alembic.
    # Works for both SQLite (PRAGMA) and PostgreSQL (information_schema).
    async def _existing_columns(conn, table: str) -> set[str]:
        dialect = conn.engine.dialect.name
        if dialect == "sqlite":
            rows = await conn.execute(text(f"PRAGMA table_info({table})"))
            return {row[1] for row in rows.fetchall()}
        rows = await conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = :table"
            ),
            {"table": table},
        )
        return {row[0] for row in rows.fetchall()}

    async def _add_missing_columns(
        table: str, cols: list[tuple[str, str]]
    ) -> None:
        async with AsyncEngine.begin() as _mig_conn:
            existing = await _existing_columns(_mig_conn, table)
            for col, col_type in cols:
                if col in existing:
                    continue
                await _mig_conn.execute(
                    text(f'ALTER TABLE {table} ADD COLUMN "{col}" {col_type}')
                )
                logger.info("Migration: added column %s.%s (%s)", table, col, col_type)

    await _add_missing_columns(
        "manual_evaluations",
        [
            ("roll_number", "VARCHAR(60)"),
            ("class_name", "VARCHAR(100)"),
            ("section", "VARCHAR(60)"),
            ("teacher_name", "VARCHAR(200)"),
            ("teacher_email", "VARCHAR(320)"),
            ("evaluation_date", "DATE"),
        ],
    )
    logger.info("Schema migration check complete.")

    await _add_missing_columns(
        "exams",
        [
            ("answer_key_pages", "INTEGER"),
            ("ocr_status", "VARCHAR(20) DEFAULT 'pending'"),
            ("ocr_text", "TEXT"),
            ("pipeline_stage", "VARCHAR(30) DEFAULT 'draft'"),
            ("question_paper_original", "VARCHAR(500)"),
            ("question_paper_path", "VARCHAR(1000)"),
            ("question_paper_pages", "INTEGER"),
        ],
    )
    await _add_missing_columns(
        "exam_questions",
        [
            ("keywords", "TEXT"),
            ("difficulty", "VARCHAR(10) DEFAULT 'medium'"),
            ("teacher_notes", "TEXT"),
            ("page_number", "INTEGER"),
            ("ocr_confidence", "REAL"),
            ("topic", "VARCHAR(300)"),
            ("chapter", "VARCHAR(300)"),
            ("question_text", "TEXT"),
        ],
    )
    logger.info("Exam table migration check complete.")

    await _add_missing_columns(
        "evaluation_jobs",
        [
            ("manual_evaluation_id", "VARCHAR(36)"),
            ("sheet_id", "VARCHAR(36)"),
            ("subject", "VARCHAR(200)"),
        ],
    )
    await _add_missing_columns(
        "manual_evaluations",
        [
            ("exam_id", "VARCHAR(36)"),
            ("evaluation_job_id", "VARCHAR(36)"),
            ("student_email", "VARCHAR(320)"),
        ],
    )
    logger.info("Evaluation sync migration check complete.")

    await _add_missing_columns(
        "answer_sheets",
        [("extracted_student_info", "JSON")],
    )
    logger.info("Answer sheet extraction migration check complete.")

    logger.info("CORS allowed origins: %s", ALLOWED_ORIGINS)
    logger.info("Swagger UI  → http://localhost:8000/docs")
    logger.info("ReDoc       → http://localhost:8000/redoc")
    logger.info("=" * 60)
    logger.info("  TopperGrade API is ready to serve requests")
    logger.info("=" * 60)

    yield  # ← Application is live here

    # ── Shutdown ──────────────────────────────────────────────────────────────
    logger.info("=" * 60)
    logger.info("  TopperGrade API  —  Shutting down")
    logger.info("=" * 60)

    logger.info("Closing database connection pool …")
    await disconnect_db()
    logger.info("Database connections closed cleanly.")

    logger.info("=" * 60)
    logger.info("  Shutdown complete.  Goodbye.")
    logger.info("=" * 60)


# ─── FastAPI application ──────────────────────────────────────────────────────

app = FastAPI(
    title="TopperGrade API",
    description="""
## AI Powered Answer Sheet Grading Platform

TopperGrade automates exam grading using **OCR** and **AI** (GPT-4o / Claude).

---

### Current modules
| Module | Status | Prefix |
|---|---|---|
| **Authentication** | Live | `/api/v1/auth` |
| Exams | Coming soon | `/api/v1/exams` |
| Answer Sheets | Coming soon | `/api/v1/answer-sheets` |
| Results | Coming soon | `/api/v1/results` |
| Reports | Coming soon | `/api/v1/reports` |

---

### Authorization
Protected endpoints require a **JWT Bearer token**:
```
Authorization: Bearer <access_token>
```
Obtain a token from **POST /api/v1/auth/login**.

Access tokens expire in **15 minutes**.
Use **POST /api/v1/auth/refresh** with your refresh token to get a new one.
""",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    openapi_tags=_OPENAPI_TAGS,
    contact={
        "name": "Sarjan Pratap",
        "email": "sarjanpratap@gmail.com",
        "url": "https://toppergrade.com",
    },
    license_info={"name": "Proprietary — All Rights Reserved"},
    # Disable the default 422 response in the OpenAPI schema;
    # our custom handler returns a cleaner format.
    swagger_ui_parameters={
        "defaultModelsExpandDepth": 2,
        "syntaxHighlight.theme": "obsidian",
        "tryItOutEnabled": True,
    },
)


# ─── Middleware ───────────────────────────────────────────────────────────────
#
# Order matters: middleware is applied innermost-first (bottom of list = first
# to process the request, last to process the response).

# 1. GZip — compress responses larger than 1 KB
app.add_middleware(GZipMiddleware, minimum_size=1024)

# 2. CORS — must come AFTER GZip so OPTIONS pre-flight is handled correctly
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-Id", "X-Process-Time"],
)


# ─── Request-ID + timing middleware ──────────────────────────────────────────


@app.middleware("http")
async def add_request_metadata(request: Request, call_next: Any) -> Any:
    """
    Attach a unique request ID and measure end-to-end processing time.

    Every response includes:
      X-Request-Id   : UUID4 — useful for correlating logs with client errors
      X-Process-Time : milliseconds — useful for latency monitoring
    """
    request_id = str(uuid.uuid4())
    request.state.request_id = request_id
    start = time.perf_counter()

    response = await call_next(request)

    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
    response.headers["X-Request-Id"] = request_id
    response.headers["X-Process-Time"] = f"{elapsed_ms}ms"

    logger.info(
        "%s %s → %d  [%.2fms]  req_id=%s",
        request.method,
        request.url.path,
        response.status_code,
        elapsed_ms,
        request_id,
    )
    return response


# ─── Exception handlers ───────────────────────────────────────────────────────


@app.exception_handler(HTTPException)
async def http_exception_handler(
    request: Request, exc: HTTPException
) -> JSONResponse:
    """
    Handle all FastAPI / Starlette HTTP exceptions, including the custom
    auth exceptions raised by AuthService (which inherit from HTTPException).

    Returns a consistent JSON error envelope:
    {
        "status":  "error",
        "code":    401,
        "detail":  "Incorrect email address or password.",
        "path":    "/api/v1/auth/login"
    }
    """
    request_id: str = getattr(request.state, "request_id", "—")
    logger.info(
        "HTTP %d on %s %s | req_id=%s | %s",
        exc.status_code,
        request.method,
        request.url.path,
        request_id,
        exc.detail,
    )
    return JSONResponse(
        status_code=exc.status_code,
        headers=exc.headers or {},
        content={
            "status": "error",
            "code": exc.status_code,
            "detail": exc.detail,
            "path": str(request.url.path),
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """
    Transform Pydantic v2 validation errors (422) into a clean, user-friendly
    list of field-level messages.

    Input errors are common and expected — logged at DEBUG, not ERROR.

    Returns:
    {
        "status": "error",
        "code": 422,
        "detail": "Request validation failed.",
        "errors": [
            { "field": "body → password", "message": "...", "type": "..." }
        ]
    }
    """
    errors: list[dict[str, str]] = []
    for error in exc.errors():
        # Build a readable field path e.g. "body → email"
        loc_parts = [str(p) for p in error.get("loc", []) if p != "body"]
        field = " → ".join(loc_parts) if loc_parts else "request body"
        errors.append(
            {
                "field": field,
                "message": error.get("msg", "Invalid value."),
                "type": error.get("type", "unknown"),
            }
        )

    request_id: str = getattr(request.state, "request_id", "—")
    logger.debug(
        "Validation error on %s %s | req_id=%s | %d field(s)",
        request.method,
        request.url.path,
        request_id,
        len(errors),
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "status": "error",
            "code": status.HTTP_422_UNPROCESSABLE_ENTITY,
            "detail": "Request validation failed. Check the 'errors' field for details.",
            "errors": errors,
            "path": str(request.url.path),
        },
    )


# TEMPORARY DEBUG: set DEBUG_RE_RAISE_EXCEPTIONS=1 to re-raise unhandled errors in uvicorn.
_DEBUG_RE_RAISE_EXCEPTIONS = os.getenv("DEBUG_RE_RAISE_EXCEPTIONS", "0") == "1"


@app.exception_handler(Exception)
async def global_exception_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    """
    Catch-all for any unhandled exception that escapes the route handlers.

    - Logs the full traceback (exc_info=True) so it appears in Sentry / ELK.
    - Returns a generic 500 message to the client — never leaks internal details.

    When DEBUG_RE_RAISE_EXCEPTIONS=1, re-raises so uvicorn shows the real error.
    Set DEBUG_RE_RAISE_EXCEPTIONS=0 to restore production behaviour.
    """
    request_id: str = getattr(request.state, "request_id", "—")
    logger.exception(
        "Unhandled exception on %s %s | req_id=%s",
        request.method,
        request.url,
        request_id,
        exc_info=exc,
    )
    if _DEBUG_RE_RAISE_EXCEPTIONS:
        raise exc
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "status": "error",
            "code": status.HTTP_500_INTERNAL_SERVER_ERROR,
            "detail": (
                "An unexpected error occurred.  "
                "Our team has been notified.  "
                f"Reference: {request_id}"
            ),
            "path": str(request.url.path),
        },
    )


# ─── Routers ──────────────────────────────────────────────────────────────────
#
# Each module's APIRouter already carries its own sub-prefix (e.g. /auth),
# so including with prefix="/api/v1" produces:
#   /api/v1/auth/signup, /api/v1/auth/login, ...

app.include_router(
    auth_router,
    prefix="/api/v1",
)

app.include_router(
    files_router,
    prefix="/api/v1",
)

app.include_router(
    ocr_router,
    prefix="/api/v1",
)

app.include_router(
    evaluation_router,
    prefix="/api/v1",
)

app.include_router(
    manual_evaluation_router,
    prefix="/api/v1",
)

app.include_router(
    exam_router,
    prefix="/api/v1",
)

app.include_router(
    paper_generator_router,
    prefix="/api/v1",
)

app.include_router(
    evaluation_pipeline_router,
    prefix="/api/v1",
)

app.include_router(
    debug_router,
    prefix="/api/v1",
)

app.include_router(
    result_router,
    prefix="/api/v1",
)

app.include_router(
    admin_router,
    prefix="/api/v1",
)

app.include_router(
    student_router,
    prefix="/api/v1",
)

app.include_router(
    teacher_router,
    prefix="/api/v1",
)

app.include_router(
    payment_router,
    prefix="/api/v1",
)

app.include_router(
    subscription_router,
    prefix="/api/v1",
)

# Serve uploaded files for direct browser access (development / static preview).
# Authenticated access remains available via GET /api/v1/files/{file_id}.
app.mount(
    "/uploads",
    StaticFiles(directory=str(get_upload_root())),
    name="uploads",
)


# ─── Health check endpoints ───────────────────────────────────────────────────


@app.get(
    "/",
    tags=["Health"],
    summary="Root — API liveness check",
    response_description="API is running.",
    include_in_schema=True,
)
async def root() -> dict[str, str]:
    """
    Lightweight liveness probe.
    Returns immediately without touching the database.
    Suitable for load-balancer health checks that must complete in < 10 ms.
    """
    return {"message": "TopperGrade API Running Successfully"}


@app.get(
    "/health",
    tags=["Health"],
    summary="Detailed health check with database ping",
    response_description="Service and dependency health status.",
    responses={
        200: {"description": "All systems healthy."},
        503: {"description": "One or more dependencies are unavailable."},
    },
)
async def health_check() -> JSONResponse:
    """
    Readiness probe — verifies that the application can serve real traffic.

    Checks:
    - Database connectivity (SELECT 1)

    Returns 200 if healthy, 503 if any dependency is degraded.
    """
    db_status = "healthy"
    db_error: str | None = None

    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
    except Exception as exc:
        db_status = "unhealthy"
        db_error = str(exc)
        logger.error("Health check: database ping failed — %s", exc)

    overall = "healthy" if db_status == "healthy" else "degraded"
    http_status_code = (
        status.HTTP_200_OK
        if overall == "healthy"
        else status.HTTP_503_SERVICE_UNAVAILABLE
    )

    payload: dict[str, Any] = {
        "status": overall,
        "version": "1.0.0",
        "dependencies": {
            "database": db_status,
        },
    }
    if db_error:
        payload["dependencies"]["database_error"] = db_error

    return JSONResponse(status_code=http_status_code, content=payload)
