"""
backend/api/auth.py

FastAPI router for the TopperGrade Authentication module.

All routes are prefixed with /api/v1/auth and tagged "Authentication"
so they appear as a single group in Swagger UI.

Endpoints
---------
POST /signup          — Register a new user account
POST /login           — Login and receive JWT token pair
POST /refresh         — Rotate to a new access + refresh token pair
POST /google-login    — Authenticate via Google ID token
POST /forgot-password — Request a password-reset email
POST /reset-password  — Apply a new password using the reset token
GET  /me              — Return the currently authenticated user's profile
"""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, status

from database.config import DBSession
from schemas.user import (
    AuthResponse,
    ForgotPasswordRequest,
    GoogleAuthRequest,
    LoginResponse,
    LoginUserResponse,
    MessageResponse,
    RefreshTokenRequest,
    ResetPasswordRequest,
    TokenResponse,
    UserCreate,
    UserLogin,
    UserResponse,
)
from services.auth_service import AuthService, get_current_user
from models.user import User, UserRole

logger = logging.getLogger(__name__)

# ─── Router ───────────────────────────────────────────────────────────────────

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
    responses={
        422: {
            "description": "Validation Error — invalid field values, missing fields, etc.",
            "content": {
                "application/json": {
                    "example": {
                        "detail": [
                            {
                                "loc": ["body", "email"],
                                "msg": "value is not a valid email address",
                                "type": "value_error.email",
                            }
                        ]
                    }
                }
            },
        },
    },
)

# ─── Shared dependency alias ──────────────────────────────────────────────────
# CurrentUser injects the authenticated User from the Bearer token.
# Use it on any protected endpoint:
#   async def endpoint(current_user: CurrentUser): ...

CurrentUser = Annotated[User, Depends(get_current_user)]


# ═══════════════════════════════════════════════════════════════════════════════
# 1. SIGNUP
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/signup",
    status_code=status.HTTP_201_CREATED,
    response_model=MessageResponse,
    summary="Register a new user account",
    description="""
Create a new TopperGrade account with email and password.

**Password requirements:**
- Minimum 8 characters, maximum 128
- At least one uppercase letter (A–Z)
- At least one lowercase letter (a–z)
- At least one digit (0–9)
- At least one special character (`!@#$%^&*…`)

**Roles available:** `teacher` · `student` · `admin`

After signup, use **POST /auth/login** to obtain a JWT token pair.
""",
    response_description="User account created successfully.",
    responses={
        409: {
            "description": "Email already registered.",
            "content": {
                "application/json": {
                    "example": {
                        "detail": "An account with this email address already exists."
                    }
                }
            },
        },
    },
)
async def signup(
    payload: UserCreate,
    db: DBSession,
) -> MessageResponse:
    """
    Register a new user.

    - Validates password strength and email format (Pydantic v2).
    - Hashes the password with bcrypt (12 rounds).
    - Raises 409 Conflict if the email is already taken.
    """
    service = AuthService(db)
    user, _tokens = await service.signup(payload)
    logger.info("signup: new account created id=%s email=%s", user.id, user.email)
    return MessageResponse(
        message="Account created successfully. Please log in.",
        success=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# 2. LOGIN
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/login",
    status_code=status.HTTP_200_OK,
    response_model=LoginResponse,
    summary="Login with email and password",
    description="""
Authenticate with email and password and receive a JWT token pair.

**Response tokens:**
- `access_token`  — Include in every API request as `Authorization: Bearer <token>`.  Expires in **15 minutes**.
- `refresh_token` — Use with **POST /auth/refresh** to get a new access token.  Expires in **7 days**.

Store the refresh token in an HttpOnly cookie or secure storage — never in `localStorage`.
""",
    response_description="JWT access and refresh token pair.",
    responses={
        401: {
            "description": "Incorrect email or password.",
            "content": {
                "application/json": {
                    "example": {"detail": "Incorrect email address or password."}
                }
            },
        },
        403: {
            "description": "Account has been disabled.",
            "content": {
                "application/json": {
                    "example": {
                        "detail": "Your account has been disabled. Contact support to restore access."
                    }
                }
            },
        },
    },
)
async def login(
    payload: UserLogin,
    db: DBSession,
) -> LoginResponse:
    """
    Authenticate with email and password.

    - Timing-safe: bcrypt is always called to prevent email enumeration.
    - Returns 401 for both unknown email and wrong password (no distinction).
    """
    service = AuthService(db)
    user, tokens = await service.login(payload)
    logger.info("login: success email=%s", user.email)
    role = user.role if isinstance(user.role, UserRole) else UserRole(user.role)
    return LoginResponse(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        token_type=tokens.token_type,
        expires_in=tokens.expires_in,
        user=LoginUserResponse(email=user.email, role=role),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# 3. REFRESH TOKEN
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/refresh",
    status_code=status.HTTP_200_OK,
    response_model=TokenResponse,
    summary="Rotate to a new access and refresh token pair",
    description="""
Exchange a valid **refresh token** for a freshly rotated token pair.

**Token rotation (security):**
The old refresh token is immediately invalidated after this call succeeds.
Replaying the old refresh token will return **401 Unauthorized**.
If a replay is detected, the session is fully revoked as a theft precaution.

Call this endpoint before the access token expires (every 14 minutes is a safe schedule).
""",
    response_description="New JWT access and refresh token pair.",
    responses={
        401: {
            "description": "Refresh token expired, revoked, or invalid.",
            "content": {
                "application/json": {
                    "example": {
                        "detail": "Refresh token has already been used or revoked."
                    }
                }
            },
        },
    },
)
async def refresh_token(
    payload: RefreshTokenRequest,
    db: DBSession,
) -> TokenResponse:
    """
    Rotate to a new token pair using a valid refresh token.

    - Verifies token signature and expiry.
    - Verifies stored bcrypt hash (single-use revocation).
    - Issues new pair and overwrites the stored hash atomically.
    """
    service = AuthService(db)
    _user, tokens = await service.refresh_tokens(payload.refresh_token)
    return TokenResponse(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        token_type=tokens.token_type,
        expires_in=tokens.expires_in,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# 4. GOOGLE LOGIN
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/google-login",
    status_code=status.HTTP_200_OK,
    response_model=AuthResponse,
    summary="Authenticate via Google Sign-In",
    description="""
Authenticate using a **Google ID token** obtained from the Google Sign-In SDK.

**Client-side flow:**
1. Call `google.accounts.id.initialize()` (or Expo AuthSession on mobile).
2. Receive the `credential` (ID token) from Google.
3. POST it here as `{ "id_token": "<credential>" }`.

**Account behaviour:**
- If the Google account is new → a `student` account is auto-created and verified.
- If an account already exists with the same email → the Google identity is linked to it.
- Returns the same `AuthResponse` as login (tokens + user profile).
""",
    response_description="JWT token pair and user profile.",
    responses={
        401: {
            "description": "Google token invalid, expired, or for the wrong client.",
            "content": {
                "application/json": {
                    "example": {"detail": "Google token verification failed."}
                }
            },
        },
    },
)
async def google_login(
    payload: GoogleAuthRequest,
    db: DBSession,
) -> AuthResponse:
    """
    Authenticate or register via Google ID token.

    - Verifies the token with Google's public keys server-side.
    - Runs in a thread pool so the sync google-auth library doesn't
      block the async event loop.
    """
    service = AuthService(db)
    user, tokens = await service.google_login(payload.id_token)
    logger.info("google_login: authenticated email=%s", user.email)
    return AuthResponse(
        tokens=TokenResponse(
            access_token=tokens.access_token,
            refresh_token=tokens.refresh_token,
            token_type=tokens.token_type,
            expires_in=tokens.expires_in,
        ),
        user=UserResponse(
            id=user.id,
            name=user.name,
            email=user.email,
            role=user.role,
            is_active=user.is_active,
            is_verified=user.is_verified,
            created_at=user.created_at,
            updated_at=user.updated_at,
        ),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# 5. FORGOT PASSWORD
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/forgot-password",
    status_code=status.HTTP_200_OK,
    response_model=MessageResponse,
    summary="Request a password-reset email",
    description="""
Submit an email address to receive a one-time password-reset link.

**Security — email enumeration protection:**
This endpoint **always** returns `200 OK` with the same message, whether or not
the email is registered.  This prevents attackers from discovering which
addresses have accounts.

**What happens internally:**
1. A cryptographically secure random token is generated.
2. A SHA-256 hash of the token is stored in the database with a **1-hour expiry**.
3. The raw token is passed to the notification service to be emailed.
   *(Email dispatch is handled by the Email module — not yet implemented in this phase.)*

Use the token you receive via email with **POST /auth/reset-password**.
""",
    response_description="Always returns 200, regardless of whether the email is registered.",
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    db: DBSession,
) -> MessageResponse:
    """
    Generate and store a password-reset token.

    NOTE: The returned `reset_token` from the service must be forwarded to the
    email/notification service to dispatch a reset link to the user.
    Email dispatch is outside the scope of this file.
    """
    service = AuthService(db)
    raw_token = await service.forgot_password(payload.email)

    if raw_token:
        # TODO: Forward raw_token to the email service here.
        # e.g.: await email_service.send_reset_email(payload.email, raw_token)
        logger.info(
            "forgot_password: reset token generated for email=%s [EMAIL DISPATCH PENDING]",
            payload.email,
        )
    else:
        # No account found or account inactive — silent no-op (prevents email enumeration)
        logger.info("forgot_password: no-op for email=%s", payload.email)

    # Always return the same message regardless of outcome
    return MessageResponse(
        message=(
            "If an account with that email exists, "
            "a password-reset link has been sent."
        ),
        success=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# 6. RESET PASSWORD
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/reset-password",
    status_code=status.HTTP_200_OK,
    response_model=MessageResponse,
    summary="Reset password using a reset token",
    description="""
Apply a new password using the one-time token received via email.

**Steps:**
1. Call **POST /auth/forgot-password** to receive the token by email.
2. Submit the token + new password here.
3. The token is invalidated immediately after use — it cannot be reused.
4. All active sessions are revoked.  The user must log in again.

**Password requirements:**
- Minimum 8 characters
- At least one uppercase, lowercase, digit, and special character
- `new_password` and `confirm_password` must match exactly
""",
    response_description="Password updated successfully.",
    responses={
        401: {
            "description": "Token is invalid, already used, or expired.",
            "content": {
                "application/json": {
                    "example": {
                        "detail": "Password reset token has expired. Please request a new reset link."
                    }
                }
            },
        },
    },
)
async def reset_password(
    payload: ResetPasswordRequest,
    db: DBSession,
) -> MessageResponse:
    """
    Apply a new password from a valid reset token.

    - Looks up the SHA-256 hash of the incoming token in the database.
    - Validates token expiry via the ORM model property.
    - Hashes the new password with bcrypt.
    - Clears the reset token and revokes the active refresh token.
    """
    service = AuthService(db)
    await service.reset_password(
        raw_token=payload.token,
        new_password=payload.new_password,
    )
    logger.info("reset_password: password updated successfully")
    return MessageResponse(
        message="Your password has been updated. Please log in with your new password.",
        success=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# 7. GET CURRENT USER  (protected)
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/me",
    status_code=status.HTTP_200_OK,
    response_model=UserResponse,
    summary="Get the authenticated user's profile",
    description="""
Return the full profile of the user who owns the Bearer token in the
`Authorization` header.

**Authorization:** `Bearer <access_token>`

Use this endpoint to verify token validity and fetch up-to-date profile data.
""",
    response_description="Authenticated user's profile.",
    responses={
        401: {
            "description": "Token missing, expired, or invalid.",
            "content": {
                "application/json": {
                    "example": {"detail": "Token has expired. Please log in again."}
                }
            },
        },
    },
)
async def get_me(
    current_user: CurrentUser,
) -> UserResponse:
    """
    Return the current user's profile.
    Authentication is handled entirely by the `get_current_user` dependency.
    """
    return UserResponse(
        id=current_user.id,
        name=current_user.name,
        email=current_user.email,
        role=current_user.role,
        is_active=current_user.is_active,
        is_verified=current_user.is_verified,
        created_at=current_user.created_at,
        updated_at=current_user.updated_at,
    )
