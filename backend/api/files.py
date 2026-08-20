"""
backend/api/files.py

Secure file serving for uploaded answer sheets.

GET /api/v1/files/{file_id}
    Streams the raw file bytes to authenticated owners only.
"""

import logging
import mimetypes

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy import select

from core.paths import resolve_stored_file_path
from database.config import DBSession
from models.answer_sheet import AnswerSheet
from models.user import User, UserRole
from services.auth_service import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/files", tags=["Files"])


def _role_str(role) -> str:
    return role.value if hasattr(role, "value") else str(role)


def _can_access_sheet(user: User, sheet: AnswerSheet) -> bool:
    role = _role_str(user.role)
    if role == UserRole.ADMIN.value:
        return True
    if sheet.user_id is None:
        return False
    return str(sheet.user_id) == str(user.id)


@router.get(
    "/{file_id}",
    summary="Download / view an uploaded answer sheet file",
    response_class=FileResponse,
    responses={
        401: {"description": "Not authenticated."},
        403: {"description": "Not authorized to access this file."},
        404: {"description": "File not found."},
    },
)
async def get_file(
    file_id: str,
    db: DBSession,
    current_user: User = Depends(get_current_user),
) -> FileResponse:
    """
    Securely serve an uploaded answer sheet.

    Only the teacher who uploaded the sheet (owner) or an admin may access it.
    """
    result = await db.execute(select(AnswerSheet).where(AnswerSheet.id == file_id))
    sheet: AnswerSheet | None = result.scalar_one_or_none()

    if sheet is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Answer sheet not found.",
        )

    if not _can_access_sheet(current_user, sheet):
        logger.warning(
            "get_file: denied user=%s sheet=%s owner=%s",
            current_user.id,
            file_id,
            sheet.user_id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this file.",
        )

    disk_path = resolve_stored_file_path(sheet.file_path)
    if not disk_path.is_file():
        logger.error(
            "get_file: missing on disk stored=%r resolved=%s sheet=%s",
            sheet.file_path,
            disk_path,
            file_id,
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File is missing on the server.",
        )

    media_type = (
        sheet.file_type
        or mimetypes.guess_type(sheet.original_filename)[0]
        or "application/octet-stream"
    )

    return FileResponse(
        path=str(disk_path),
        media_type=media_type,
        filename=sheet.original_filename,
        headers={
            "Cache-Control": "private, no-store",
            "Accept-Ranges": "bytes",
        },
    )
