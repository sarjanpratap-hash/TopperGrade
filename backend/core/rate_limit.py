"""
backend/core/rate_limit.py

Application-level rate limiting for TopperGrade.

Two strategies
--------------
1. **Nginx rate limiting** (preferred) — configured in nginx/nginx.conf.
   Handled before the request even reaches Python.  Zero overhead.

2. **FastAPI rate limiting** (this file) — used for fine-grained per-user
   (not per-IP) limits and for endpoints served directly without Nginx
   (e.g. local dev, internal APIs).  Uses Redis as the shared state store
   so limits work correctly across multiple Gunicorn workers / replicas.

Algorithm: Sliding Window Counter
  For each (key, window_seconds) pair, a Redis key stores the request count.
  The key expires automatically after the window.  Atomic INCR + EXPIRE.

FastAPI integration
-------------------
Use as a dependency on any route:

    from core.rate_limit import RateLimiter

    limiter = RateLimiter(requests=10, window_seconds=60)

    @router.post("/grade-answer")
    async def grade(
        payload: GradeRequest,
        _:       None = Depends(limiter),
    ):
        ...

Per-endpoint presets
--------------------
    from core.rate_limit import (
        auth_limiter,        # 5 req / 60 s per IP
        upload_limiter,      # 3 req / 60 s per IP
        grading_limiter,     # 10 req / 60 s per user
        general_limiter,     # 60 req / 60 s per IP
    )
"""

import logging
import os
from typing import Optional

import redis.asyncio as aioredis
from fastapi import HTTPException, Request, status

logger = logging.getLogger("toppergrade.rate_limit")

# ─── Redis client (shared, lazy-initialised) ──────────────────────────────────

_REDIS_URL       = os.getenv("REDIS_URL", "redis://redis:6379/0")
_REDIS_PASSWORD  = os.getenv("REDIS_PASSWORD", "")
_RL_ENABLED      = os.getenv("RATE_LIMIT_ENABLED", "true").lower() != "false"

_redis_client: Optional[aioredis.Redis] = None  # type: ignore[type-arg]


async def _get_redis() -> aioredis.Redis:  # type: ignore[type-arg]
    global _redis_client
    if _redis_client is None:
        url = _REDIS_URL
        if _REDIS_PASSWORD and "://:@" not in url and "@" not in url:
            url = url.replace("redis://", f"redis://:{_REDIS_PASSWORD}@")
        _redis_client = aioredis.from_url(
            url,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=3,
            retry_on_timeout=True,
        )
    return _redis_client


# ─── Core algorithm ───────────────────────────────────────────────────────────

async def _sliding_window_check(
    key:            str,
    max_requests:   int,
    window_seconds: int,
) -> tuple[bool, int, int]:
    """
    Atomic sliding-window rate-limit check using Redis.

    Returns (allowed, current_count, ttl_seconds).
    allowed = True  → request can proceed
    allowed = False → limit exceeded
    """
    try:
        redis = await _get_redis()

        pipe   = redis.pipeline(transaction=True)
        pipe.incr(key)
        pipe.expire(key, window_seconds)
        results = await pipe.execute()

        count = int(results[0])
        ttl   = await redis.ttl(key)
        if ttl < 0:
            await redis.expire(key, window_seconds)
            ttl = window_seconds

        return count <= max_requests, count, ttl
    except Exception as exc:
        # Redis failure → fail open (allow request, log warning)
        logger.warning("Rate-limit Redis error (failing open): %s", exc)
        return True, 0, window_seconds


def _extract_ip(request: Request) -> str:
    """
    Extract the real client IP, respecting X-Forwarded-For set by Nginx.
    Falls back to the direct connection IP.
    """
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _extract_user_id(request: Request) -> Optional[str]:
    """
    Attempt to extract user ID from the request state (set by auth middleware).
    Returns None if the request is unauthenticated.
    """
    return getattr(request.state, "user_id", None)


# ═══════════════════════════════════════════════════════════════════════════════
# RATE LIMITER DEPENDENCY
# ═══════════════════════════════════════════════════════════════════════════════

class RateLimiter:
    """
    FastAPI dependency class for rate limiting.

    Parameters
    ----------
    requests        : Maximum requests allowed in the time window.
    window_seconds  : Time window duration in seconds.
    key_func        : "ip" (default) | "user" | "ip+user"
                      Determines how the rate-limit bucket is identified.
    identifier      : Human-readable name for logging (e.g. "login", "upload").

    Usage
    -----
        limiter = RateLimiter(requests=5, window_seconds=60, identifier="login")

        @router.post("/login")
        async def login(payload, _=Depends(limiter)):
            ...
    """

    def __init__(
        self,
        requests:       int,
        window_seconds: int,
        key_func:       str = "ip",
        identifier:     str = "api",
    ):
        self.max_requests    = requests
        self.window_seconds  = window_seconds
        self.key_func        = key_func
        self.identifier      = identifier

    async def __call__(self, request: Request) -> None:
        if not _RL_ENABLED:
            return

        # ── Build bucket key ──────────────────────────────────────────────────
        path = request.url.path.replace("/", "_")

        if self.key_func == "user":
            user_id = _extract_user_id(request)
            bucket  = f"uid:{user_id or _extract_ip(request)}"
        elif self.key_func == "ip+user":
            ip      = _extract_ip(request)
            user_id = _extract_user_id(request)
            bucket  = f"ip:{ip}:uid:{user_id or 'anon'}"
        else:
            bucket  = f"ip:{_extract_ip(request)}"

        redis_key = f"rl:{self.identifier}:{path}:{bucket}"

        # ── Check ─────────────────────────────────────────────────────────────
        allowed, count, ttl = await _sliding_window_check(
            redis_key, self.max_requests, self.window_seconds
        )

        # ── Rate-limit headers ────────────────────────────────────────────────
        request.state.rl_limit     = self.max_requests
        request.state.rl_remaining = max(0, self.max_requests - count)
        request.state.rl_reset     = ttl

        if not allowed:
            logger.warning(
                "Rate limit exceeded: identifier=%s bucket=%s count=%d limit=%d ttl=%ds",
                self.identifier, bucket, count, self.max_requests, ttl,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    f"Too many requests.  "
                    f"Limit: {self.max_requests} per {self.window_seconds}s.  "
                    f"Retry after {ttl} seconds."
                ),
                headers={
                    "X-RateLimit-Limit":     str(self.max_requests),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset":     str(ttl),
                    "Retry-After":           str(ttl),
                },
            )


# ═══════════════════════════════════════════════════════════════════════════════
# PRESET LIMITERS  — import and use as FastAPI Depends
# ═══════════════════════════════════════════════════════════════════════════════

#: POST /login, /signup, /forgot-password  — very strict
auth_limiter = RateLimiter(
    requests=5,
    window_seconds=60,
    key_func="ip",
    identifier="auth",
)

#: POST /google-login  — slightly more generous
google_auth_limiter = RateLimiter(
    requests=10,
    window_seconds=60,
    key_func="ip",
    identifier="google_auth",
)

#: POST /upload-answer-sheet  — limited by file size on nginx; here per-user
upload_limiter = RateLimiter(
    requests=20,
    window_seconds=60,
    key_func="user",
    identifier="upload",
)

#: POST /ocr/extract-text  — very CPU-heavy (PaddleOCR/Tesseract); strict per-user
ocr_limiter = RateLimiter(
    requests=5,
    window_seconds=60,
    key_func="user",
    identifier="ocr",
)

#: POST /grade-answer  — CPU-heavy; strict per-user
grading_limiter = RateLimiter(
    requests=30,
    window_seconds=60,
    key_func="user",
    identifier="grading",
)

#: POST /evaluation/evaluate  — grades all questions in a paper; most expensive endpoint
evaluation_limiter = RateLimiter(
    requests=10,
    window_seconds=60,
    key_func="user",
    identifier="evaluation",
)

#: POST /send-result-email  — prevent spam
email_limiter = RateLimiter(
    requests=10,
    window_seconds=300,   # 5-minute window
    key_func="user",
    identifier="email",
)

#: GET /export/excel, GET /export/csv  — expensive DB + pandas operations
export_limiter = RateLimiter(
    requests=20,
    window_seconds=60,
    key_func="user",
    identifier="export",
)

#: General API endpoints
general_limiter = RateLimiter(
    requests=120,
    window_seconds=60,
    key_func="ip",
    identifier="general",
)


# ═══════════════════════════════════════════════════════════════════════════════
# MIDDLEWARE (adds rate-limit headers to all responses)
# ═══════════════════════════════════════════════════════════════════════════════

class RateLimitHeadersMiddleware:
    """
    Starlette ASGI middleware that appends X-RateLimit-* headers to every
    response where the RateLimiter dependency has populated request.state.

    Add to the FastAPI app AFTER adding CORSMiddleware:
        app.add_middleware(RateLimitHeadersMiddleware)
    """

    def __init__(self, app):  # type: ignore[type-arg]
        self.app = app

    async def __call__(self, scope, receive, send):  # type: ignore[type-arg]
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        responses_started = False

        async def send_wrapper(message):  # type: ignore[type-arg]
            nonlocal responses_started
            if message["type"] == "http.response.start" and not responses_started:
                responses_started = True
                headers = dict(message.get("headers", []))
                limit     = getattr(request.state, "rl_limit",     None)
                remaining = getattr(request.state, "rl_remaining",  None)
                reset     = getattr(request.state, "rl_reset",     None)
                if limit is not None:
                    headers[b"x-ratelimit-limit"]     = str(limit).encode()
                    headers[b"x-ratelimit-remaining"] = str(remaining).encode()
                    headers[b"x-ratelimit-reset"]     = str(reset).encode()
                message = {**message, "headers": list(headers.items())}
            await send(message)

        await self.app(scope, receive, send_wrapper)
