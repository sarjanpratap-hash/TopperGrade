"""
backend/core/monitoring.py

Production monitoring for TopperGrade API.

Responsibilities
----------------
1. Prometheus-compatible metrics collection
   • HTTP request counts / latency histograms
   • Active DB connections
   • Redis ping latency
   • Celery queue depths
   • OCR / AI grading job counters

2. Extended /health endpoint data
   • Database connectivity + query latency
   • Redis connectivity + memory usage
   • Disk space (upload volume)
   • CPU / memory (process-level, psutil)
   • Celery worker count

3. Sentry integration (error tracking)

4. FastAPI middleware that records per-request metrics

Usage
-----
    # In main.py lifespan:
    from core.monitoring import setup_monitoring, MetricsMiddleware

    setup_monitoring(app)
    app.add_middleware(MetricsMiddleware)

    # GET /metrics — Prometheus scrape endpoint
    # GET /health  — extended readiness probe

    # From service code:
    from core.monitoring import (
        record_upload, record_ocr_job, record_grading_job
    )
    record_upload(file_size_bytes=1_200_000, success=True)
"""

import asyncio
import logging
import os
import time
from typing import Any, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

logger = logging.getLogger("toppergrade.monitoring")

# ─── Optional imports (graceful degradation) ──────────────────────────────────
try:
    import psutil
    _PSUTIL = True
except ImportError:
    _PSUTIL = False
    logger.warning("psutil not installed — CPU/memory metrics unavailable.")

try:
    import sentry_sdk
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
    from sentry_sdk.integrations.celery import CeleryIntegration
    _SENTRY = True
except ImportError:
    _SENTRY = False

try:
    from prometheus_client import (
        Counter, Gauge, Histogram,
        generate_latest, CONTENT_TYPE_LATEST,
        REGISTRY as _DEFAULT_REGISTRY,
    )
    _PROMETHEUS = True
except ImportError:
    _PROMETHEUS = False
    logger.warning("prometheus_client not installed — /metrics endpoint disabled.")


# ─── Settings ─────────────────────────────────────────────────────────────────

_SENTRY_DSN   = os.getenv("SENTRY_DSN", "")
_ENVIRONMENT  = os.getenv("ENVIRONMENT", "production")
_APP_VERSION  = os.getenv("APP_VERSION", "1.0.0")
_REDIS_URL    = os.getenv("REDIS_URL", "redis://redis:6379/0")


# ═══════════════════════════════════════════════════════════════════════════════
# PROMETHEUS METRICS
# ═══════════════════════════════════════════════════════════════════════════════

if _PROMETHEUS:
    # ── HTTP ──────────────────────────────────────────────────────────────────
    HTTP_REQUESTS_TOTAL = Counter(
        "toppergrade_http_requests_total",
        "Total HTTP requests",
        ["method", "endpoint", "status_code"],
    )
    HTTP_REQUEST_DURATION = Histogram(
        "toppergrade_http_request_duration_seconds",
        "HTTP request duration in seconds",
        ["method", "endpoint"],
        buckets=[0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0],
    )
    HTTP_REQUESTS_IN_FLIGHT = Gauge(
        "toppergrade_http_requests_in_flight",
        "Concurrent HTTP requests being processed",
    )

    # ── Business metrics ──────────────────────────────────────────────────────
    UPLOAD_TOTAL = Counter(
        "toppergrade_uploads_total",
        "Total file uploads",
        ["status"],   # success | failed
    )
    UPLOAD_BYTES = Counter(
        "toppergrade_upload_bytes_total",
        "Total bytes uploaded",
    )
    OCR_JOBS_TOTAL = Counter(
        "toppergrade_ocr_jobs_total",
        "Total OCR jobs",
        ["status", "engine"],   # engine: paddle | tesseract
    )
    OCR_DURATION = Histogram(
        "toppergrade_ocr_duration_seconds",
        "OCR processing duration per page",
        buckets=[0.5, 1, 2, 5, 10, 20, 30, 60],
    )
    GRADING_JOBS_TOTAL = Counter(
        "toppergrade_grading_jobs_total",
        "Total AI grading jobs",
        ["status", "question_type"],
    )
    GRADING_DURATION = Histogram(
        "toppergrade_grading_duration_seconds",
        "AI grading duration per question",
        buckets=[0.1, 0.25, 0.5, 1, 2, 5, 10],
    )
    EMAIL_SENT_TOTAL = Counter(
        "toppergrade_emails_sent_total",
        "Total emails sent",
        ["status", "provider"],
    )

    # ── Infrastructure ────────────────────────────────────────────────────────
    DB_CONNECTION_POOL_SIZE = Gauge(
        "toppergrade_db_pool_size",
        "SQLAlchemy async pool current size",
    )
    REDIS_PING_LATENCY = Gauge(
        "toppergrade_redis_ping_latency_seconds",
        "Redis PING round-trip latency",
    )
    CELERY_QUEUE_DEPTH = Gauge(
        "toppergrade_celery_queue_depth",
        "Number of pending tasks in a Celery queue",
        ["queue"],
    )


# ─── Public helpers (safe to import even without prometheus_client) ───────────

def record_upload(file_size_bytes: int = 0, success: bool = True) -> None:
    if not _PROMETHEUS:
        return
    status = "success" if success else "failed"
    UPLOAD_TOTAL.labels(status=status).inc()
    if file_size_bytes > 0:
        UPLOAD_BYTES.inc(file_size_bytes)


def record_ocr_job(success: bool = True, engine: str = "paddle", duration_s: float = 0.0) -> None:
    if not _PROMETHEUS:
        return
    OCR_JOBS_TOTAL.labels(status="success" if success else "failed", engine=engine).inc()
    if duration_s > 0:
        OCR_DURATION.observe(duration_s)


def record_grading_job(
    success:       bool  = True,
    question_type: str   = "short_answer",
    duration_s:    float = 0.0,
) -> None:
    if not _PROMETHEUS:
        return
    GRADING_JOBS_TOTAL.labels(
        status="success" if success else "failed",
        question_type=question_type,
    ).inc()
    if duration_s > 0:
        GRADING_DURATION.observe(duration_s)


def record_email_sent(success: bool = True, provider: str = "resend") -> None:
    if not _PROMETHEUS:
        return
    EMAIL_SENT_TOTAL.labels(status="success" if success else "failed", provider=provider).inc()


# ═══════════════════════════════════════════════════════════════════════════════
# MIDDLEWARE
# ═══════════════════════════════════════════════════════════════════════════════

class MetricsMiddleware:
    """
    ASGI middleware that instruments every HTTP request with Prometheus metrics.
    Attach as: app.add_middleware(MetricsMiddleware)
    """

    def __init__(self, app: Any):
        self.app = app

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:  # type: ignore[type-arg]
        if scope["type"] != "http" or not _PROMETHEUS:
            await self.app(scope, receive, send)
            return

        path   = scope.get("path", "")
        method = scope.get("method", "GET")

        # Normalise dynamic path segments to avoid high-cardinality label sets
        endpoint = _normalise_path(path)

        HTTP_REQUESTS_IN_FLIGHT.inc()
        start = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: dict) -> None:  # type: ignore[type-arg]
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message.get("status", 500)
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration = time.perf_counter() - start
            HTTP_REQUESTS_IN_FLIGHT.dec()
            HTTP_REQUESTS_TOTAL.labels(
                method=method, endpoint=endpoint, status_code=str(status_code)
            ).inc()
            HTTP_REQUEST_DURATION.labels(method=method, endpoint=endpoint).observe(duration)


def _normalise_path(path: str) -> str:
    """Replace UUID and numeric path segments with placeholders."""
    import re
    path = re.sub(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        "{uuid}", path, flags=re.IGNORECASE,
    )
    path = re.sub(r"/\d+", "/{id}", path)
    return path


# ═══════════════════════════════════════════════════════════════════════════════
# HEALTH CHECKS
# ═══════════════════════════════════════════════════════════════════════════════

async def _check_database() -> dict[str, Any]:
    """Ping the database and measure latency."""
    try:
        from database.config import AsyncSessionLocal  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        start = time.perf_counter()
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {"status": "healthy", "latency_ms": latency_ms}
    except Exception as exc:
        return {"status": "unhealthy", "error": str(exc)}


async def _check_redis() -> dict[str, Any]:
    """Ping Redis and gather memory info."""
    try:
        import redis.asyncio as aioredis  # noqa: PLC0415

        start  = time.perf_counter()
        client = aioredis.from_url(_REDIS_URL, socket_connect_timeout=3)
        await client.ping()
        latency_ms = round((time.perf_counter() - start) * 1000, 2)

        info       = await client.info("memory")
        used_mb    = round(info.get("used_memory", 0) / 1024 / 1024, 2)
        peak_mb    = round(info.get("used_memory_peak", 0) / 1024 / 1024, 2)

        await client.aclose()

        if _PROMETHEUS:
            REDIS_PING_LATENCY.set(latency_ms / 1000)

        return {
            "status":         "healthy",
            "latency_ms":     latency_ms,
            "used_memory_mb": used_mb,
            "peak_memory_mb": peak_mb,
        }
    except Exception as exc:
        return {"status": "unhealthy", "error": str(exc)}


def _check_disk() -> dict[str, Any]:
    """Check the uploads volume disk usage."""
    if not _PSUTIL:
        return {"status": "unknown", "reason": "psutil not installed"}
    try:
        import shutil
        upload_path = os.getenv("UPLOAD_DIR", "/app/uploads")
        total, used, free = shutil.disk_usage(upload_path)
        pct_used = round(used / total * 100, 1) if total > 0 else 0
        status   = "healthy" if pct_used < 90 else "warning"
        return {
            "status":         status,
            "total_gb":       round(total / 1e9, 2),
            "used_gb":        round(used  / 1e9, 2),
            "free_gb":        round(free  / 1e9, 2),
            "used_percent":   pct_used,
        }
    except Exception as exc:
        return {"status": "unknown", "error": str(exc)}


def _check_process() -> dict[str, Any]:
    """Read CPU and memory usage from the current process."""
    if not _PSUTIL:
        return {"status": "unknown", "reason": "psutil not installed"}
    try:
        proc       = psutil.Process()
        mem        = proc.memory_info()
        cpu_pct    = proc.cpu_percent(interval=None)
        sys_mem    = psutil.virtual_memory()
        return {
            "status":           "healthy",
            "process_rss_mb":   round(mem.rss / 1024 / 1024, 2),
            "process_vms_mb":   round(mem.vms / 1024 / 1024, 2),
            "process_cpu_pct":  cpu_pct,
            "system_mem_pct":   sys_mem.percent,
            "system_mem_free_mb": round(sys_mem.available / 1024 / 1024, 2),
        }
    except Exception as exc:
        return {"status": "unknown", "error": str(exc)}


async def _check_celery_queues() -> dict[str, Any]:
    """Check pending task counts in Celery queues via Redis LLEN."""
    try:
        import redis.asyncio as aioredis  # noqa: PLC0415

        client = aioredis.from_url(_REDIS_URL, socket_connect_timeout=3)
        queues = ["ocr", "grading", "email", "celery"]
        depths: dict[str, int] = {}
        for q in queues:
            depth = await client.llen(q) or 0
            depths[q] = int(depth)
            if _PROMETHEUS:
                CELERY_QUEUE_DEPTH.labels(queue=q).set(depth)
        await client.aclose()
        return {"status": "healthy", "queues": depths}
    except Exception as exc:
        return {"status": "unhealthy", "error": str(exc)}


async def get_health_report(full: bool = False) -> dict[str, Any]:
    """
    Run all health checks concurrently and return a single dict.

    Parameters
    ----------
    full : bool
        If True, include process metrics and queue depths.
        Set to False for the fast liveness probe.
    """
    db_check, redis_check = await asyncio.gather(
        _check_database(),
        _check_redis(),
    )

    report: dict[str, Any] = {
        "version":  _APP_VERSION,
        "env":      _ENVIRONMENT,
        "database": db_check,
        "redis":    redis_check,
    }

    if full:
        celery_check = await _check_celery_queues()
        report["celery"] = celery_check
        report["disk"]   = _check_disk()
        report["process"]= _check_process()

    # ── Overall status ────────────────────────────────────────────────────────
    critical = [db_check, redis_check]
    if any(c["status"] == "unhealthy" for c in critical):
        report["status"] = "unhealthy"
    elif any(c.get("status") == "warning" for c in report.values() if isinstance(c, dict)):
        report["status"] = "degraded"
    else:
        report["status"] = "healthy"

    return report


# ═══════════════════════════════════════════════════════════════════════════════
# SENTRY
# ═══════════════════════════════════════════════════════════════════════════════

def setup_sentry() -> None:
    """Initialise Sentry SDK if SENTRY_DSN is configured."""
    if not _SENTRY or not _SENTRY_DSN:
        logger.info("Sentry not configured (SENTRY_DSN not set).")
        return
    sentry_sdk.init(
        dsn=_SENTRY_DSN,
        environment=_ENVIRONMENT,
        release=f"toppergrade@{_APP_VERSION}",
        traces_sample_rate=0.1,   # 10 % of transactions for performance monitoring
        profiles_sample_rate=0.05,
        integrations=[
            FastApiIntegration(transaction_style="url"),
            SqlalchemyIntegration(),
            CeleryIntegration(),
        ],
        ignore_errors=[
            "KeyboardInterrupt",
            "SystemExit",
        ],
    )
    logger.info("Sentry initialised for environment=%s", _ENVIRONMENT)


# ═══════════════════════════════════════════════════════════════════════════════
# FASTAPI SETUP HELPER
# ═══════════════════════════════════════════════════════════════════════════════

def setup_monitoring(app: FastAPI) -> None:
    """
    Wire up monitoring endpoints and middleware into the FastAPI app.
    Call from main.py before including routers.

        setup_monitoring(app)
    """
    setup_sentry()

    # ── /metrics — Prometheus scrape endpoint ─────────────────────────────────
    if _PROMETHEUS:
        @app.get("/metrics", include_in_schema=False, tags=["Monitoring"])
        async def prometheus_metrics(request: Request) -> Response:
            """
            Prometheus scrape endpoint.
            Restrict access to internal network in production (via Nginx allow/deny).
            """
            return Response(
                content=generate_latest(_DEFAULT_REGISTRY),
                media_type=CONTENT_TYPE_LATEST,
            )

    # ── /health/full — detailed readiness probe ───────────────────────────────
    @app.get("/health/full", include_in_schema=True, tags=["Health"])
    async def full_health() -> JSONResponse:
        """
        Full readiness probe — checks DB, Redis, Celery queues, disk, and process.
        Intended for internal monitoring (not the load-balancer liveness probe).
        """
        report = await get_health_report(full=True)
        http_status = 200 if report["status"] == "healthy" else 503
        return JSONResponse(content=report, status_code=http_status)

    logger.info(
        "Monitoring configured. Prometheus=%s, Sentry=%s",
        _PROMETHEUS,
        bool(_SENTRY and _SENTRY_DSN),
    )
