"""
backend/services/auth_service.py

Complete authentication service for TopperGrade.

Public interface
----------------
Standalone utilities (importable anywhere):
    hash_password(plain)          -> str
    verify_password(plain, hash)  -> bool
    create_access_token(user)     -> str   (15 min)
    create_refresh_token(user)    -> str   (7 days)
    decode_token(token)           -> dict
    get_current_user(token, db)   -> User  (FastAPI dependency)

Service class (requires AsyncSession):
    AuthService(db).signup(data)               -> (User, TokenPair)
    AuthService(db).login(data)                -> (User, TokenPair)
    AuthService(db).google_login(id_token_str) -> (User, TokenPair)
    AuthService(db).refresh_tokens(token)      -> (User, TokenPair)
    AuthService(db).forgot_password(email)     -> str | None
    AuthService(db).reset_password(token, pwd) -> None
"""

import asyncio
import hashlib
import logging
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from google.auth.exceptions import GoogleAuthError as _GoogleLibError
from google.auth.transport import requests as _google_transport
from google.oauth2 import id_token as _google_id_token
from jose import ExpiredSignatureError, JWTError, jwt
from passlib.context import CryptContext
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from database.config import DBSession
from models.user import User, UserRole
from schemas.user import UserCreate, UserLogin

# ─── Logger ───────────────────────────────────────────────────────────────────

logger = logging.getLogger(__name__)


def _role_str(role: UserRole | str) -> str:
    """Return the role string whether stored as UserRole enum or plain str (SQLite)."""
    return role.value if isinstance(role, UserRole) else str(role)


# ─── Auth settings ────────────────────────────────────────────────────────────


class AuthSettings(BaseSettings):
    """
    Environment variables consumed by the auth service.

    Required
    --------
    SECRET_KEY            Long random string used to sign JWTs.
                          Generate with: python -c "import secrets; print(secrets.token_hex(64))"

    GOOGLE_CLIENT_ID      OAuth 2.0 Client ID from Google Cloud Console.
    GOOGLE_CLIENT_SECRET  OAuth 2.0 Client Secret (kept server-side only).

    Optional (with safe defaults)
    ----------------------------
    ALGORITHM                    HS256
    ACCESS_TOKEN_EXPIRE_MINUTES  15
    REFRESH_TOKEN_EXPIRE_DAYS    7
    RESET_TOKEN_EXPIRE_HOURS     1
    BCRYPT_ROUNDS                12
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    secret_key: str = Field(..., alias="SECRET_KEY")

    algorithm: str = Field(default="HS256", alias="ALGORITHM")

    access_token_expire_minutes: int = Field(
        default=15, alias="ACCESS_TOKEN_EXPIRE_MINUTES", ge=1, le=60
    )
    refresh_token_expire_days: int = Field(
        default=7, alias="REFRESH_TOKEN_EXPIRE_DAYS", ge=1, le=90
    )
    reset_token_expire_hours: int = Field(
        default=1, alias="RESET_TOKEN_EXPIRE_HOURS", ge=1, le=24
    )
    bcrypt_rounds: int = Field(
        default=12, alias="BCRYPT_ROUNDS", ge=10, le=14
    )

    google_client_id: str = Field(default="", alias="GOOGLE_CLIENT_ID")
    google_client_secret: str = Field(default="", alias="GOOGLE_CLIENT_SECRET")


# Module-level singleton — loaded once at import time.
_settings = AuthSettings()  # type: ignore[call-arg]

# ─── Password context ─────────────────────────────────────────────────────────

_pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto",
    bcrypt__rounds=_settings.bcrypt_rounds,
)

# ─── OAuth2 scheme (used by get_current_user dependency) ─────────────────────

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")

# ─── Custom exceptions ────────────────────────────────────────────────────────


class _AuthHTTPError(HTTPException):
    """Thin base so callers can catch all auth errors with a single except clause."""


class DuplicateEmailError(_AuthHTTPError):
    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        )


class InvalidCredentialsError(_AuthHTTPError):
    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email address or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )


class AccountDisabledError(_AuthHTTPError):
    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been disabled. Contact support to restore access.",
        )


class InvalidTokenError(_AuthHTTPError):
    def __init__(self, detail: str = "Token is invalid or has expired.") -> None:
        super().__init__(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=detail,
            headers={"WWW-Authenticate": "Bearer"},
        )


class GoogleAuthFailed(_AuthHTTPError):
    def __init__(self, detail: str = "Google authentication failed.") -> None:
        super().__init__(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=detail,
        )


# ─── Token pair dataclass ─────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class TokenPair:
    """
    Immutable container for an access/refresh token pair.
    Maps directly to schemas.user.TokenResponse.
    """

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = field(
        default_factory=lambda: _settings.access_token_expire_minutes * 60
    )


# ═══════════════════════════════════════════════════════════════════════════════
# PASSWORD UTILITIES
# ═══════════════════════════════════════════════════════════════════════════════


def hash_password(plain_password: str) -> str:
    """
    Hash a plain-text password with bcrypt.

    Uses passlib's CryptContext so the algorithm and cost factor are
    configurable via BCRYPT_ROUNDS without changing call sites.

    Args:
        plain_password: The raw password string from the user.

    Returns:
        A bcrypt hash string suitable for storage in the database.
    """
    return _pwd_context.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verify a plain-text password against a bcrypt hash.

    passlib handles constant-time comparison internally, so this
    function is safe against timing side-channel attacks.

    Args:
        plain_password:  The raw password to check.
        hashed_password: The bcrypt hash retrieved from the database.

    Returns:
        True if the password matches, False otherwise.
    """
    return _pwd_context.verify(plain_password, hashed_password)


# ═══════════════════════════════════════════════════════════════════════════════
# JWT UTILITIES
# ═══════════════════════════════════════════════════════════════════════════════


def create_access_token(user: User) -> str:
    """
    Create a signed JWT access token for the given user.

    Payload claims
    --------------
    sub   : str(user.id)      — subject (user UUID)
    email : str               — user's email address
    role  : str               — user role (teacher | student | admin)
    type  : "access"          — prevents a refresh token being used as access
    iat   : datetime          — issued-at timestamp
    exp   : datetime          — expiry (now + ACCESS_TOKEN_EXPIRE_MINUTES)
    jti   : str(uuid4)        — unique token ID for future revocation support

    Expiry: ACCESS_TOKEN_EXPIRE_MINUTES (default: 15 minutes).
    """
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=_settings.access_token_expire_minutes)

    payload: dict[str, Any] = {
        "sub":   str(user.id),
        "email": user.email,
        "role":  _role_str(user.role),
        "type":  "access",
        "iat":   now,
        "exp":   expire,
        "jti":   str(uuid.uuid4()),
    }

    return jwt.encode(payload, _settings.secret_key, algorithm=_settings.algorithm)


def create_refresh_token(user: User) -> str:
    """
    Create a signed JWT refresh token for the given user.

    Payload claims
    --------------
    sub  : str(user.id)   — subject
    type : "refresh"      — prevents an access token being used as refresh
    iat  : datetime
    exp  : datetime       — expiry (now + REFRESH_TOKEN_EXPIRE_DAYS)
    jti  : str(uuid4)     — unique ID; stored hash enables single-use revocation

    Expiry: REFRESH_TOKEN_EXPIRE_DAYS (default: 7 days).
    """
    now = datetime.now(timezone.utc)
    expire = now + timedelta(days=_settings.refresh_token_expire_days)

    payload: dict[str, Any] = {
        "sub":  str(user.id),
        "type": "refresh",
        "iat":  now,
        "exp":  expire,
        "jti":  str(uuid.uuid4()),
    }

    return jwt.encode(payload, _settings.secret_key, algorithm=_settings.algorithm)


def decode_token(token: str) -> dict[str, Any]:
    """
    Decode and verify a JWT token.

    Raises:
        InvalidTokenError: if the token is expired, malformed, or signature
                           verification fails.

    Returns:
        The decoded payload dictionary.
    """
    try:
        return jwt.decode(
            token,
            _settings.secret_key,
            algorithms=[_settings.algorithm],
        )
    except ExpiredSignatureError:
        raise InvalidTokenError("Token has expired. Please log in again.")
    except JWTError as exc:
        logger.debug("JWT decode error: %s", exc)
        raise InvalidTokenError("Token is invalid or has been tampered with.")


async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: DBSession,
) -> User:
    """
    FastAPI dependency that extracts and validates the Bearer token,
    then loads and returns the authenticated User from the database.

    Usage in a route:
        @router.get("/me")
        async def me(user: Annotated[User, Depends(get_current_user)]):
            ...

    Raises:
        InvalidTokenError: for any token issue.
        AccountDisabledError: if the account is deactivated.
    """
    payload = decode_token(token)

    if payload.get("type") != "access":
        raise InvalidTokenError("Provided token is not an access token.")

    user_id_str: str | None = payload.get("sub")
    if not user_id_str:
        raise InvalidTokenError("Token is missing the subject claim.")

    result = await db.execute(select(User).where(User.id == user_id_str))
    user = result.scalars().first()

    if user is None:
        raise InvalidTokenError("User associated with this token no longer exists.")

    if not user.is_active:
        raise AccountDisabledError()

    return user


# ─── Private reset-token helpers ──────────────────────────────────────────────


def _generate_reset_token() -> tuple[str, str]:
    """
    Generate a cryptographically secure one-time password-reset token.

    Returns:
        (raw_token, hashed_token)
        raw_token    — URL-safe 32-byte token to be emailed to the user.
        hashed_token — SHA-256 hex digest stored in the database.

    Why SHA-256 (not bcrypt)?
        Reset tokens are high-entropy random values, not user-chosen passwords.
        SHA-256 is sufficient and fast for single lookups, whereas bcrypt is
        intentionally slow and unnecessary here.
    """
    raw_token = secrets.token_urlsafe(32)
    hashed_token = hashlib.sha256(raw_token.encode()).hexdigest()
    return raw_token, hashed_token


def _hash_reset_token(raw_token: str) -> str:
    """Hash an incoming raw reset token for database lookup."""
    return hashlib.sha256(raw_token.encode()).hexdigest()


# ═══════════════════════════════════════════════════════════════════════════════
# AUTH SERVICE
# ═══════════════════════════════════════════════════════════════════════════════


class AuthService:
    """
    Encapsulates all authentication business logic for TopperGrade.

    Every public method is an async coroutine and requires the caller to
    commit (or roll back) the session after the call.  The FastAPI `get_db`
    dependency in database/config.py auto-commits on success and rolls back
    on any SQLAlchemyError, so no manual session management is needed in routes.

    Example usage in a route:
        service = AuthService(db)
        user, tokens = await service.login(payload)
    """

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # ── Private query helpers ─────────────────────────────────────────────────

    async def _get_by_email(self, email: str) -> User | None:
        result = await self._db.execute(
            select(User).where(User.email == email.lower().strip())
        )
        return result.scalars().first()

    async def _get_by_id(self, user_id: str) -> User | None:
        result = await self._db.execute(
            select(User).where(User.id == user_id)
        )
        return result.scalars().first()

    async def _get_by_google_id(self, google_id: str) -> User | None:
        result = await self._db.execute(
            select(User).where(User.google_id == google_id)
        )
        return result.scalars().first()

    def _issue_token_pair(self, user: User) -> TokenPair:
        """
        Mint a fresh access + refresh token pair and atomically update
        the user's refresh_token_hash so the old token is invalidated.
        The caller's session must be flushed/committed to persist the hash.
        """
        access_token = create_access_token(user)
        refresh_token = create_refresh_token(user)
        # Store a bcrypt hash of the refresh token for single-use verification.
        user.refresh_token_hash = hash_password(refresh_token)
        return TokenPair(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=_settings.access_token_expire_minutes * 60,
        )

    # ── 1. Signup ─────────────────────────────────────────────────────────────

    async def signup(self, data: UserCreate) -> tuple[User, TokenPair]:
        """
        Register a new user with email and password.

        Steps:
            1. Check for duplicate email.
            2. Hash the password with bcrypt.
            3. Persist the User row.
            4. Issue an initial token pair.

        Args:
            data: Validated UserCreate payload (name, email, password, role).

        Returns:
            (User, TokenPair) — the new user object and their first token pair.

        Raises:
            DuplicateEmailError: if the email is already registered.
        """
        existing = await self._get_by_email(data.email)
        if existing is not None:
            raise DuplicateEmailError()

        user = User(
            name=data.name,
            email=data.email.lower().strip(),
            hashed_password=hash_password(data.password),
            role=_role_str(data.role),
            is_active=True,
            is_verified=False,
        )

        try:
            self._db.add(user)
            # flush to get the DB-generated UUID before building the token
            await self._db.flush()
        except IntegrityError:
            # Race condition: another request registered the same email between
            # our SELECT and INSERT.
            await self._db.rollback()
            raise DuplicateEmailError()

        token_pair = self._issue_token_pair(user)
        logger.info(
            "signup: new user id=%s email=%s role=%s",
            user.id,
            user.email,
            _role_str(user.role),
        )
        return user, token_pair

    # ── 2. Login ──────────────────────────────────────────────────────────────

    async def login(self, data: UserLogin) -> tuple[User, TokenPair]:
        """
        Authenticate a user with email and password.

        Timing-attack mitigation: bcrypt is always called, even when the
        user does not exist, so the response time does not reveal whether
        an email is registered.

        Args:
            data: Validated UserLogin payload (email, password).

        Returns:
            (User, TokenPair)

        Raises:
            InvalidCredentialsError: wrong email or wrong password.
            AccountDisabledError: account has been deactivated.
        """
        email = data.email
        user = await self._get_by_email(email)

        # Always run bcrypt to prevent timing-based email enumeration.
        _DUMMY_HASH = "$2b$12$" + "A" * 53  # valid bcrypt structure, never matches
        candidate_hash = (
            user.hashed_password
            if (user is not None and user.hashed_password is not None)
            else _DUMMY_HASH
        )
        password_ok = verify_password(data.password, candidate_hash)

        # Collapse "user not found" and "wrong password" into one error
        # to prevent leaking which accounts exist.
        if user is None or not password_ok:
            raise InvalidCredentialsError()

        if not user.is_active:
            raise AccountDisabledError()

        token_pair = self._issue_token_pair(user)
        logger.info("login: success email=%s", user.email)
        return user, token_pair

    # ── 3 & 4. Token creation (standalone functions above) ────────────────────
    # create_access_token() and create_refresh_token() are module-level
    # functions defined earlier in this file for standalone use.

    # ── 5. Google login ───────────────────────────────────────────────────────

    async def google_login(self, id_token_str: str) -> tuple[User, TokenPair]:
        """
        Authenticate or register a user via a Google ID token.

        The Flutter/React frontend performs the Google Sign-In flow and
        obtains an ID token.  This method verifies that token server-side
        using Google's public keys, then finds or creates the matching user.

        Account linking: if an account already exists for the same email
        (registered via password), the Google ID is attached to it.

        Args:
            id_token_str: The raw Google ID token from the client.

        Returns:
            (User, TokenPair)

        Raises:
            GoogleAuthFailed: if the token cannot be verified.
            AccountDisabledError: if the account is deactivated.
        """
        if not _settings.google_client_id:
            raise GoogleAuthFailed("Google Sign-In is not configured on this server.")

        # google-auth library is synchronous — run in a thread pool to avoid
        # blocking the event loop while it makes an HTTP request to Google.
        try:
            id_info: dict[str, Any] = await asyncio.to_thread(
                _google_id_token.verify_oauth2_token,
                id_token_str,
                _google_transport.Request(),
                _settings.google_client_id,
            )
        except _GoogleLibError as exc:
            logger.warning("google_login: verification failed — %s", exc)
            raise GoogleAuthFailed(f"Google token verification failed: {exc}")
        except ValueError as exc:
            logger.warning("google_login: malformed token — %s", exc)
            raise GoogleAuthFailed("Google ID token is malformed or has expired.")

        google_id: str = id_info.get("sub", "")
        email: str = id_info.get("email", "").lower().strip()
        name: str = id_info.get("name", "") or email.split("@")[0]
        email_verified: bool = id_info.get("email_verified", False)

        if not google_id or not email:
            raise GoogleAuthFailed("Google token is missing required claims (sub, email).")

        # 1. Try to find by google_id (fastest path for returning users)
        user = await self._get_by_google_id(google_id)

        if user is None:
            # 2. Try to find by email (account linking)
            user = await self._get_by_email(email)
            if user is not None:
                # Link the Google identity to the existing account
                user.google_id = google_id
                logger.info("google_login: linked google_id to existing account email=%s", email)
            else:
                # 3. Brand-new user — create with is_verified=True (Google vouches for email)
                user = User(
                    name=name,
                    email=email,
                    hashed_password=None,
                    role=UserRole.STUDENT.value,
                    google_id=google_id,
                    is_active=True,
                    is_verified=email_verified,
                )
                self._db.add(user)
                await self._db.flush()
                logger.info("google_login: created new user email=%s google_id=%s", email, google_id)

        if not user.is_active:
            raise AccountDisabledError()

        token_pair = self._issue_token_pair(user)
        return user, token_pair

    # ── Refresh tokens ────────────────────────────────────────────────────────

    async def refresh_tokens(self, refresh_token: str) -> tuple[User, TokenPair]:
        """
        Validate a refresh token and rotate to a new access + refresh pair.

        Rotation strategy
        -----------------
        After issuing new tokens, the old refresh token's bcrypt hash is
        overwritten, making any replay of the old token fail immediately.
        This prevents stolen-token reuse after a single successful rotation.

        Args:
            refresh_token: The JWT refresh token from the client.

        Returns:
            (User, TokenPair) — the user and a freshly rotated token pair.

        Raises:
            InvalidTokenError: expired, malformed, wrong type, or revoked.
            AccountDisabledError: account is deactivated.
        """
        payload = decode_token(refresh_token)

        if payload.get("type") != "refresh":
            raise InvalidTokenError("The provided token is not a refresh token.")

        subject: str = payload.get("sub", "")
        if not subject:
            raise InvalidTokenError("Refresh token contains an invalid subject claim.")

        user = await self._get_by_id(subject)
        if user is None:
            raise InvalidTokenError("The user associated with this token no longer exists.")

        if not user.is_active:
            raise AccountDisabledError()

        # Verify the stored hash — this is what prevents token reuse after rotation.
        if not user.refresh_token_hash:
            raise InvalidTokenError("No active session found. Please log in again.")

        if not verify_password(refresh_token, user.refresh_token_hash):
            # Possible token theft: the stored hash does not match the presented token.
            # Revoke the stored token as a precaution.
            user.revoke_refresh_token()
            logger.warning(
                "refresh_tokens: hash mismatch for user=%s — possible token theft, session revoked.",
                user.email,
            )
            raise InvalidTokenError("Refresh token has already been used or revoked.")

        # Rotate: issue new pair (also overwrites refresh_token_hash)
        new_pair = self._issue_token_pair(user)
        logger.info("refresh_tokens: rotated for user=%s", user.email)
        return user, new_pair

    # ── 6. Forgot password ────────────────────────────────────────────────────

    async def forgot_password(self, email: str) -> str | None:
        """
        Generate a one-time password-reset token for the given email.

        Security: this method always returns 200 to the client regardless of
        whether the email is registered, preventing email-enumeration attacks.
        The API layer must mirror this behaviour — never 404 on unknown email.

        Args:
            email: The email address submitted by the user.

        Returns:
            The raw (plain-text) reset token if the account exists, else None.
            The caller (API layer) must email the raw token to the user.
            Only the SHA-256 hash is stored in the database.
        """
        user = await self._get_by_email(email)

        if user is None:
            logger.info("forgot_password: no account for email=%s (silent no-op)", email)
            return None

        if not user.is_active:
            logger.info("forgot_password: account disabled for email=%s (silent no-op)", email)
            return None

        raw_token, hashed_token = _generate_reset_token()

        user.reset_password_token = hashed_token
        user.reset_password_expires_at = (
            datetime.now(timezone.utc)
            + timedelta(hours=_settings.reset_token_expire_hours)
        )

        logger.info(
            "forgot_password: reset token issued for email=%s expires_hours=%d",
            user.email,
            _settings.reset_token_expire_hours,
        )
        return raw_token

    # ── 7. Reset password ─────────────────────────────────────────────────────

    async def reset_password(self, raw_token: str, new_password: str) -> None:
        """
        Validate a reset token and apply a new password.

        After a successful reset:
        - The new password is stored as a bcrypt hash.
        - The reset token is cleared (cannot be reused).
        - The active refresh token is revoked (forces re-login on all devices).

        Args:
            raw_token:    The plain-text token the user received via email.
            new_password: The validated new password (strength checks done in schema).

        Raises:
            InvalidTokenError: token not found, already used, or expired.
        """
        token_hash = _hash_reset_token(raw_token)

        result = await self._db.execute(
            select(User).where(User.reset_password_token == token_hash)
        )
        user: User | None = result.scalars().first()

        if user is None:
            raise InvalidTokenError("Password reset token is invalid.")

        if not user.is_reset_token_valid:
            raise InvalidTokenError(
                "Password reset token has expired. Please request a new reset link."
            )

        user.hashed_password = hash_password(new_password)
        user.clear_reset_token()      # sets both token fields to None
        user.revoke_refresh_token()   # invalidates any active sessions

        logger.info("reset_password: password updated for email=%s", user.email)

    # ── 8 & 9. verify_password / hash_password (standalone functions above) ───
    # These are module-level functions defined earlier in this file.
    # They are also accessible as:
    #   from backend.services.auth_service import hash_password, verify_password
