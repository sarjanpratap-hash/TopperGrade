"""
backend/core/cache.py

Redis-backed caching layer for TopperGrade.

Responsibilities
----------------
• `CacheClient`      — async Redis wrapper with serialise/deserialise helpers
• `cache()`          — decorator for caching async function results (TTL-based)
• `invalidate()`     — decorator / helper to delete related cache keys
• `CacheKeys`        — centralised key namespace (prevents typos)
• Preset TTL constants
• Cache-aside helpers for common queries (subscription plans, exam analytics…)

Usage examples
--------------
    from core.cache import cache, invalidate, CacheKeys, CacheClient

    # 1. Function-level cache decorator
    @cache(ttl=300, key_prefix=CacheKeys.SUBSCRIPTION_PLANS)
    async def get_plans(db: AsyncSession) -> list[PlanResponse]:
        ...

    # 2. Manual get / set
    client = CacheClient()
    cached = await client.get(CacheKeys.user_subscription(user_id))
    if not cached:
        data = await compute_something()
        await client.set(CacheKeys.user_subscription(user_id), data, ttl=120)

    # 3. Invalidation (e.g. when a subscription is updated)
    await client.delete(CacheKeys.user_subscription(user_id))
"""

import functools
import json
import logging
import os
from typing import Any, Callable, Optional, TypeVar

import redis.asyncio as aioredis

logger = logging.getLogger("toppergrade.cache")

# ─── Settings ─────────────────────────────────────────────────────────────────

_REDIS_URL      = os.getenv("REDIS_URL",      "redis://redis:6379/0")
_REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "")
_CACHE_ENABLED  = os.getenv("CACHE_ENABLED",  "true").lower() != "false"
_CACHE_PREFIX   = "tg:"  # Namespace prefix for all cache keys

# ─── TTL presets (seconds) ────────────────────────────────────────────────────

TTL_SHORT   =    60   # 1 minute  — volatile data (queue depths, usage counters)
TTL_MEDIUM  =   300   # 5 minutes — semi-stable (current subscription)
TTL_LONG    =  3600   # 1 hour    — stable (plan list, analytics)
TTL_DAY     = 86400   # 24 hours  — very stable (completed exam results)

# ─── Type alias ───────────────────────────────────────────────────────────────

T = TypeVar("T")

# ═══════════════════════════════════════════════════════════════════════════════
# KEY NAMESPACE
# ═══════════════════════════════════════════════════════════════════════════════

class CacheKeys:
    """
    Centralised cache key namespace.
    All keys are prefixed with `tg:` to isolate TopperGrade data in Redis.

    Usage:
        CacheKeys.SUBSCRIPTION_PLANS          → "tg:sub:plans"
        CacheKeys.user_subscription(user_id)  → "tg:sub:user:<uuid>"
        CacheKeys.exam_analytics(exam_id)     → "tg:analytics:exam:<uuid>"
    """

    # ── Static keys ───────────────────────────────────────────────────────────
    SUBSCRIPTION_PLANS          = f"{_CACHE_PREFIX}sub:plans"
    ADMIN_KPI                   = f"{_CACHE_PREFIX}admin:kpi"
    ADMIN_REVENUE_STATS         = f"{_CACHE_PREFIX}admin:revenue_stats"
    ADMIN_DASHBOARD             = f"{_CACHE_PREFIX}admin:dashboard"
    ADMIN_STATS                 = f"{_CACHE_PREFIX}admin:stats"
    ADMIN_GRADE_DISTRIBUTION    = f"{_CACHE_PREFIX}admin:grade_dist"
    ADMIN_RECENT_UPLOADS        = f"{_CACHE_PREFIX}admin:recent_uploads"

    # ── Dynamic key factories ─────────────────────────────────────────────────
    @staticmethod
    def user_subscription(user_id: Any) -> str:
        return f"{_CACHE_PREFIX}sub:user:{user_id}"

    @staticmethod
    def user_profile(user_id: Any) -> str:
        return f"{_CACHE_PREFIX}profile:{user_id}"

    @staticmethod
    def exam_analytics(exam_id: Any) -> str:
        return f"{_CACHE_PREFIX}analytics:exam:{exam_id}"

    @staticmethod
    def exam_results(exam_id: Any) -> str:
        return f"{_CACHE_PREFIX}results:exam:{exam_id}"

    @staticmethod
    def student_dashboard(user_id: Any) -> str:
        return f"{_CACHE_PREFIX}student:dashboard:{user_id}"

    @staticmethod
    def ocr_result(file_id: Any) -> str:
        return f"{_CACHE_PREFIX}ocr:{file_id}"

    @staticmethod
    def grading_result(sheet_id: Any) -> str:
        return f"{_CACHE_PREFIX}grade:{sheet_id}"

    @staticmethod
    def export(exam_id: Any, fmt: str) -> str:
        return f"{_CACHE_PREFIX}export:{exam_id}:{fmt}"

    @staticmethod
    def password_reset_token(token: str) -> str:
        return f"{_CACHE_PREFIX}pwreset:{token}"

    @staticmethod
    def refresh_token_blocklist(jti: str) -> str:
        """Track revoked refresh tokens (logout / rotation)."""
        return f"{_CACHE_PREFIX}jwt:revoked:{jti}"


# ═══════════════════════════════════════════════════════════════════════════════
# REDIS CLIENT WRAPPER
# ═══════════════════════════════════════════════════════════════════════════════

class CacheClient:
    """
    Async Redis client with transparent JSON serialisation and error handling.

    All methods fail silently (log + return None / False) if Redis is
    unavailable — the application always falls back to the DB.
    """

    _pool: Optional[aioredis.Redis] = None  # type: ignore[type-arg]

    @classmethod
    async def _client(cls) -> Optional[aioredis.Redis]:  # type: ignore[type-arg]
        if not _CACHE_ENABLED:
            return None
        if cls._pool is None:
            url = _REDIS_URL
            if _REDIS_PASSWORD and "@" not in url:
                url = url.replace("redis://", f"redis://:{_REDIS_PASSWORD}@")
            cls._pool = aioredis.from_url(
                url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
                retry_on_timeout=True,
                max_connections=50,
            )
        return cls._pool

    # ── Get ───────────────────────────────────────────────────────────────────

    async def get(self, key: str) -> Optional[Any]:
        """Return a cached Python object, or None on miss / error."""
        try:
            client = await self._client()
            if client is None:
                return None
            raw = await client.get(key)
            if raw is None:
                return None
            return json.loads(raw)
        except Exception as exc:
            logger.debug("Cache GET error key=%s: %s", key, exc)
            return None

    # ── Set ───────────────────────────────────────────────────────────────────

    async def set(self, key: str, value: Any, ttl: int = TTL_MEDIUM) -> bool:
        """
        Serialise `value` to JSON and store it with the given TTL.
        Returns True on success, False on error.
        """
        try:
            client = await self._client()
            if client is None:
                return False
            serialised = json.dumps(value, default=str, ensure_ascii=False)
            await client.setex(key, ttl, serialised)
            return True
        except Exception as exc:
            logger.debug("Cache SET error key=%s: %s", key, exc)
            return False

    # ── Delete ────────────────────────────────────────────────────────────────

    async def delete(self, *keys: str) -> int:
        """Delete one or more keys. Returns count of deleted keys."""
        try:
            client = await self._client()
            if client is None:
                return 0
            return await client.delete(*keys)
        except Exception as exc:
            logger.debug("Cache DELETE error keys=%s: %s", keys, exc)
            return 0

    # ── Delete by pattern ─────────────────────────────────────────────────────

    async def delete_pattern(self, pattern: str) -> int:
        """
        Delete all keys matching a glob pattern (e.g. "tg:analytics:exam:*").
        Uses SCAN to avoid blocking Redis with KEYS.
        Returns count of deleted keys.
        """
        try:
            client = await self._client()
            if client is None:
                return 0
            deleted = 0
            async for key in client.scan_iter(pattern, count=100):
                await client.delete(key)
                deleted += 1
            logger.debug("Cache DELETE_PATTERN %s → %d keys deleted", pattern, deleted)
            return deleted
        except Exception as exc:
            logger.debug("Cache DELETE_PATTERN error pattern=%s: %s", pattern, exc)
            return 0

    # ── Exists ────────────────────────────────────────────────────────────────

    async def exists(self, key: str) -> bool:
        try:
            client = await self._client()
            if client is None:
                return False
            return bool(await client.exists(key))
        except Exception:
            return False

    # ── TTL ───────────────────────────────────────────────────────────────────

    async def ttl(self, key: str) -> int:
        """Return seconds until expiry, or -2 if key does not exist."""
        try:
            client = await self._client()
            if client is None:
                return -2
            return await client.ttl(key)
        except Exception:
            return -2

    # ── Increment (for counters / usage tracking) ─────────────────────────────

    async def incr(self, key: str, amount: int = 1, ttl: Optional[int] = None) -> int:
        """Atomically increment a counter and optionally set TTL on first write."""
        try:
            client = await self._client()
            if client is None:
                return 0
            val = await client.incr(key, amount)
            if ttl and val <= amount:   # First write — set expiry
                await client.expire(key, ttl)
            return val
        except Exception as exc:
            logger.debug("Cache INCR error key=%s: %s", key, exc)
            return 0

    # ── Get-or-set (cache-aside pattern) ──────────────────────────────────────

    async def get_or_set(
        self,
        key:      str,
        factory:  Callable,  # type: ignore[type-arg]
        ttl:      int = TTL_MEDIUM,
        *args:    Any,
        **kwargs: Any,
    ) -> Any:
        """
        Return cached value or call `factory(*args, **kwargs)` and cache the result.

        Example:
            data = await cache_client.get_or_set(
                CacheKeys.exam_analytics(exam_id),
                analytics_service.compute,
                TTL_LONG,
                exam_id,
            )
        """
        cached = await self.get(key)
        if cached is not None:
            return cached
        result = await factory(*args, **kwargs)
        if result is not None:
            await self.set(key, result, ttl=ttl)
        return result

    # ── Ping ──────────────────────────────────────────────────────────────────

    async def ping(self) -> bool:
        try:
            client = await self._client()
            if client is None:
                return False
            return await client.ping()
        except Exception:
            return False

    # ── Close ─────────────────────────────────────────────────────────────────

    @classmethod
    async def close(cls) -> None:
        if cls._pool is not None:
            await cls._pool.aclose()
            cls._pool = None


# ── Singleton instance ────────────────────────────────────────────────────────

cache_client = CacheClient()


# ═══════════════════════════════════════════════════════════════════════════════
# DECORATOR
# ═══════════════════════════════════════════════════════════════════════════════

def cache(
    ttl:        int             = TTL_MEDIUM,
    key_prefix: str             = "",
    key_builder: Optional[Callable] = None,  # type: ignore[type-arg]
) -> Callable:  # type: ignore[type-arg]
    """
    Async function decorator that caches the return value in Redis.

    Parameters
    ----------
    ttl         : Cache expiry in seconds.
    key_prefix  : Prefix for the Redis key (e.g. CacheKeys.SUBSCRIPTION_PLANS).
    key_builder : Optional callable(args, kwargs) → str.
                  Defaults to: "{key_prefix}:{str(args)}:{str(sorted(kwargs.items()))}".

    The decorated function's return value must be JSON-serialisable.
    If Redis is unavailable the function always executes normally.

    Usage
    -----
        @cache(ttl=TTL_LONG, key_prefix=CacheKeys.SUBSCRIPTION_PLANS)
        async def get_plans(db: AsyncSession) -> list[dict]:
            ...
    """
    def decorator(func: Callable) -> Callable:  # type: ignore[type-arg]
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            # Build cache key
            if key_builder:
                key = key_builder(args, kwargs)
            elif key_prefix:
                key = key_prefix
            else:
                key = f"{_CACHE_PREFIX}fn:{func.__module__}.{func.__qualname__}"

            # Try cache hit
            cached = await cache_client.get(key)
            if cached is not None:
                logger.debug("Cache HIT key=%s", key)
                return cached

            # Cache miss — execute and store
            result = await func(*args, **kwargs)
            if result is not None:
                await cache_client.set(key, result, ttl=ttl)
                logger.debug("Cache SET key=%s ttl=%ds", key, ttl)
            return result

        # Attach invalidation helper directly to the decorated function
        async def invalidate(*_args: Any, **_kwargs: Any) -> None:
            key = key_prefix or f"{_CACHE_PREFIX}fn:{func.__module__}.{func.__qualname__}"
            await cache_client.delete(key)

        wrapper.invalidate = invalidate  # type: ignore[attr-defined]
        return wrapper

    return decorator


# ═══════════════════════════════════════════════════════════════════════════════
# COMMON CACHE HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

async def cache_subscription_plans(data: Any) -> None:
    """Cache the plan list.  Invalidated when admin updates a plan."""
    await cache_client.set(CacheKeys.SUBSCRIPTION_PLANS, data, ttl=TTL_LONG)


async def get_cached_subscription_plans() -> Optional[Any]:
    return await cache_client.get(CacheKeys.SUBSCRIPTION_PLANS)


async def invalidate_user_caches(user_id: Any) -> None:
    """Call when a user's subscription, profile, or results change."""
    await cache_client.delete(
        CacheKeys.user_subscription(user_id),
        CacheKeys.user_profile(user_id),
        CacheKeys.student_dashboard(user_id),
    )


async def invalidate_exam_caches(exam_id: Any) -> None:
    """Call when exam results, grades, or exports are updated."""
    await cache_client.delete(
        CacheKeys.exam_analytics(exam_id),
        CacheKeys.exam_results(exam_id),
    )
    await cache_client.delete_pattern(f"{_CACHE_PREFIX}export:{exam_id}:*")


async def store_password_reset_token(token: str, user_id: str, ttl: int = 900) -> None:
    """Store a password reset token with 15-minute expiry."""
    await cache_client.set(
        CacheKeys.password_reset_token(token),
        {"user_id": user_id, "token": token},
        ttl=ttl,
    )


async def get_password_reset_token(token: str) -> Optional[dict]:  # type: ignore[type-arg]
    return await cache_client.get(CacheKeys.password_reset_token(token))


async def revoke_refresh_token(jti: str, ttl: int = 7 * 86400) -> None:
    """Add a JWT ID to the blocklist for 7 days (refresh token lifetime)."""
    await cache_client.set(CacheKeys.refresh_token_blocklist(jti), True, ttl=ttl)


async def is_refresh_token_revoked(jti: str) -> bool:
    return await cache_client.exists(CacheKeys.refresh_token_blocklist(jti))
