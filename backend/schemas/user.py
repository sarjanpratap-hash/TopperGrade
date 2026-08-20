"""
backend/schemas/user.py

Pydantic v2 request and response schemas for the authentication module.

Schemas are organized in three groups:
  1. Enums          – shared across models and schemas
  2. Request        – data coming IN  (create / update / action)
  3. Response       – data going  OUT (never expose sensitive fields)
"""

import re
from datetime import datetime
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

# UserRole is defined in the ORM model so DB and API share one enum.
from models.user import UserRole  # noqa: E402  (import after std-lib)

# ─── Constants ────────────────────────────────────────────────────────────────

_PASSWORD_MIN_LENGTH = 8
_PASSWORD_MAX_LENGTH = 128
_NAME_MIN_LENGTH = 2
_NAME_MAX_LENGTH = 100

# Regex: at least one uppercase, one lowercase, one digit, one special character
_PASSWORD_PATTERN = re.compile(
    r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[!@#$%^&*()_+\-=\[\]{};':\"\\|,.<>\/?]).+$"
)


# ─── Re-export ────────────────────────────────────────────────────────────────
# UserRole is imported above from models.user and re-exported here so that
# any code that imports from schemas.user keeps working without change.
__all__ = ["UserRole"]


# ─── Shared config ────────────────────────────────────────────────────────────

class _BaseSchema(BaseModel):
    """
    Common configuration inherited by all schemas.
    - from_attributes   : allows constructing from SQLAlchemy ORM instances
    - populate_by_name  : accepts both alias and field name
    - str_strip_whitespace: auto-strip leading/trailing whitespace from strings
    """

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# REQUEST SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class UserCreate(_BaseSchema):
    """
    Payload for POST /auth/signup.

    Example JSON
    ------------
    {
        "name":     "Arjun Sharma",
        "email":    "arjun@school.edu",
        "password": "SecurePass@123",
        "role":     "student"
    }
    """

    name: Annotated[
        str,
        Field(
            min_length=_NAME_MIN_LENGTH,
            max_length=_NAME_MAX_LENGTH,
            description="Full display name of the user.",
            examples=["Arjun Sharma"],
        ),
    ]

    email: Annotated[
        EmailStr,
        Field(
            description="Unique email address used for login.",
            examples=["arjun@school.edu"],
        ),
    ]

    password: Annotated[
        str,
        Field(
            min_length=_PASSWORD_MIN_LENGTH,
            max_length=_PASSWORD_MAX_LENGTH,
            description=(
                "Password must be 8–128 characters and contain at least: "
                "one uppercase letter, one lowercase letter, one digit, "
                "one special character (!@#$%^&* …)."
            ),
            examples=["SecurePass@123"],
        ),
    ]

    role: Annotated[
        UserRole,
        Field(
            description="Role assigned to this user account.",
            examples=["student"],
        ),
    ]

    # ── Validators ────────────────────────────────────────────────────────────

    @field_validator("email", mode="before")
    @classmethod
    def normalise_email(cls, v: Any) -> str:
        """Lowercase and strip the email before further validation."""
        if isinstance(v, str):
            return v.strip().lower()
        return v

    @field_validator("name", mode="before")
    @classmethod
    def normalise_name(cls, v: Any) -> str:
        """Collapse internal whitespace to a single space."""
        if isinstance(v, str):
            return " ".join(v.split())
        return v

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        """
        Enforce password complexity rules.
        Raises ValueError with a descriptive message on failure.
        """
        if not _PASSWORD_PATTERN.match(v):
            raise ValueError(
                "Password must contain at least one uppercase letter, "
                "one lowercase letter, one digit, and one special character "
                "(!@#$%^&*()_+-=[]{};\\':\"|,.<>/?)"
            )
        return v


# ──────────────────────────────────────────────────────────────────────────────


class UserLogin(_BaseSchema):
    """
    Payload for POST /auth/login.

    Example JSON
    ------------
    {
        "email":    "arjun@school.edu",
        "password": "SecurePass@123"
    }
    """

    email: Annotated[
        EmailStr,
        Field(
            description="Registered email address.",
            examples=["arjun@school.edu"],
        ),
    ]

    password: Annotated[
        str,
        Field(
            min_length=1,
            max_length=_PASSWORD_MAX_LENGTH,
            description="Account password.",
        ),
    ]

    @field_validator("email", mode="before")
    @classmethod
    def normalise_email(cls, v: Any) -> str:
        if isinstance(v, str):
            return v.strip().lower()
        return v


# ──────────────────────────────────────────────────────────────────────────────


class GoogleAuthRequest(_BaseSchema):
    """
    Payload for POST /auth/google.

    The frontend obtains a Google ID token (via the Google Sign-In SDK or
    OAuth2 code flow) and sends it here for server-side verification.

    Example JSON
    ------------
    {
        "id_token": "eyJhbGciOiJSUzI1NiIsImtpZCI6..."
    }
    """

    id_token: Annotated[
        str,
        Field(
            min_length=1,
            description="Google ID token obtained from the client-side Sign-In flow.",
        ),
    ]


# ──────────────────────────────────────────────────────────────────────────────


class RefreshTokenRequest(_BaseSchema):
    """
    Payload for POST /auth/refresh.

    Example JSON
    ------------
    {
        "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
    }
    """

    refresh_token: Annotated[
        str,
        Field(
            min_length=1,
            description="Valid refresh token issued by POST /auth/login.",
        ),
    ]


# ──────────────────────────────────────────────────────────────────────────────


class ForgotPasswordRequest(_BaseSchema):
    """
    Payload for POST /auth/forgot-password.

    Example JSON
    ------------
    {
        "email": "arjun@school.edu"
    }
    """

    email: Annotated[
        EmailStr,
        Field(
            description="Email address of the account to recover.",
            examples=["arjun@school.edu"],
        ),
    ]

    @field_validator("email", mode="before")
    @classmethod
    def normalise_email(cls, v: Any) -> str:
        if isinstance(v, str):
            return v.strip().lower()
        return v


# ──────────────────────────────────────────────────────────────────────────────


class ResetPasswordRequest(_BaseSchema):
    """
    Payload for POST /auth/reset-password.

    Example JSON
    ------------
    {
        "token":            "abc123...",
        "new_password":     "NewSecure@456",
        "confirm_password": "NewSecure@456"
    }
    """

    token: Annotated[
        str,
        Field(
            min_length=1,
            description="Reset token received via the forgot-password email.",
        ),
    ]

    new_password: Annotated[
        str,
        Field(
            min_length=_PASSWORD_MIN_LENGTH,
            max_length=_PASSWORD_MAX_LENGTH,
            description="New password (same complexity rules as signup).",
        ),
    ]

    confirm_password: Annotated[
        str,
        Field(
            min_length=_PASSWORD_MIN_LENGTH,
            max_length=_PASSWORD_MAX_LENGTH,
            description="Must exactly match new_password.",
        ),
    ]

    @field_validator("new_password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if not _PASSWORD_PATTERN.match(v):
            raise ValueError(
                "Password must contain at least one uppercase letter, "
                "one lowercase letter, one digit, and one special character."
            )
        return v

    @model_validator(mode="after")
    def passwords_match(self) -> "ResetPasswordRequest":
        if self.new_password != self.confirm_password:
            raise ValueError("new_password and confirm_password do not match.")
        return self


# ═══════════════════════════════════════════════════════════════════════════════
# RESPONSE SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class UserResponse(_BaseSchema):
    """
    Public representation of a user account.

    Sensitive fields (hashed_password, reset tokens, google_id)
    are intentionally excluded from this schema.
    """

    id: Annotated[
        str,
        Field(description="Unique identifier of the user."),
    ]

    name: Annotated[
        str,
        Field(description="Full display name."),
    ]

    email: Annotated[
        str,
        Field(description="Email address."),
    ]

    role: Annotated[
        UserRole,
        Field(description="Role assigned to this account."),
    ]

    is_active: Annotated[
        bool,
        Field(description="Whether the account is active."),
    ]

    is_verified: Annotated[
        bool,
        Field(description="Whether the email address has been verified."),
    ]

    created_at: Annotated[
        datetime,
        Field(description="UTC timestamp when the account was created."),
    ]

    updated_at: Annotated[
        datetime,
        Field(description="UTC timestamp of the last account update."),
    ]


# ──────────────────────────────────────────────────────────────────────────────


class TokenResponse(_BaseSchema):
    """
    JWT token pair returned after successful login or token refresh.

    access_token  – short-lived  (15 minutes)   used for API authorization
    refresh_token – long-lived   (7 days)        used only to obtain a new access_token
    """

    access_token: Annotated[
        str,
        Field(description="JWT access token. Include as: Authorization: Bearer <token>."),
    ]

    refresh_token: Annotated[
        str,
        Field(description="JWT refresh token. Store securely (HttpOnly cookie recommended)."),
    ]

    token_type: Annotated[
        str,
        Field(
            default="bearer",
            description="OAuth2 token type — always 'bearer'.",
        ),
    ]

    expires_in: Annotated[
        int,
        Field(
            description="Access token lifetime in seconds (900 = 15 minutes).",
            examples=[900],
        ),
    ]


# ──────────────────────────────────────────────────────────────────────────────


class LoginUserResponse(_BaseSchema):
    """Minimal user profile returned on successful login."""

    email: Annotated[
        str,
        Field(description="Email address."),
    ]

    role: Annotated[
        UserRole,
        Field(description="Role assigned to this account."),
    ]


class LoginResponse(_BaseSchema):
    """
    Response returned by POST /auth/login: JWT token pair plus user profile.
    """

    access_token: Annotated[
        str,
        Field(description="JWT access token. Include as: Authorization: Bearer <token>."),
    ]

    refresh_token: Annotated[
        str,
        Field(description="JWT refresh token. Store securely (HttpOnly cookie recommended)."),
    ]

    token_type: Annotated[
        str,
        Field(
            default="bearer",
            description="OAuth2 token type — always 'bearer'.",
        ),
    ]

    expires_in: Annotated[
        int,
        Field(
            description="Access token lifetime in seconds (900 = 15 minutes).",
            examples=[900],
        ),
    ]

    user: LoginUserResponse


# ──────────────────────────────────────────────────────────────────────────────


class AuthResponse(_BaseSchema):
    """
    Combined response returned on successful login or Google sign-in:
    the token pair plus the authenticated user's public profile.
    """

    tokens: TokenResponse
    user: UserResponse


# ──────────────────────────────────────────────────────────────────────────────


class MessageResponse(_BaseSchema):
    """
    Generic success/informational response for operations that do not
    return entity data (forgot-password, logout, etc.).

    Example JSON
    ------------
    {
        "message": "Password reset link has been sent to your email."
    }
    """

    message: Annotated[
        str,
        Field(description="Human-readable status message."),
    ]

    success: Annotated[
        bool,
        Field(
            default=True,
            description="Whether the operation succeeded.",
        ),
    ]
