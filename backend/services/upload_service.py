"""
backend/services/upload_service.py

File-upload service for TopperGrade answer sheets.

Public interface
---------------
Dataclasses (importable anywhere):
    UploadResult          — returned on a successful upload

Service class (requires AsyncSession):
    UploadService(db).upload_answer_sheet(file, user_id) -> UploadResult
    UploadService(db).get_by_id(answer_sheet_id)         -> AnswerSheet | None

Custom exceptions (all inherit HTTPException — handled by main.py's global handler):
    EmptyFileError          400 — file has zero bytes
    FileTooLargeError       413 — exceeds 50 MB
    InvalidFileTypeError    415 — extension not in allow-list
    CorruptedFileError      400 — magic bytes do not match extension

Upload pipeline
---------------
 1. validate_extension()   — fail-fast before any I/O
 2. read_file()            — stream in 256 KB chunks, enforce size limit
 3. validate_magic_bytes() — compare header bytes against known signatures
 4. write_to_disk()        — asyncio.to_thread() keeps event loop unblocked
 5. save_metadata()        — INSERT + flush to get generated UUID
 6. return UploadResult
"""

import asyncio
import logging
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from fastapi import HTTPException, UploadFile, status
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.answer_sheet import AnswerSheet, ProcessStatus

# ─── Logger ───────────────────────────────────────────────────────────────────

logger = logging.getLogger(__name__)


# ─── Constants ────────────────────────────────────────────────────────────────

MAX_FILE_SIZE_BYTES: int = 50 * 1_024 * 1_024   # 50 MiB
MAX_FILE_SIZE_LABEL: str = "50 MB"

# Extension allow-list (lowercase, no leading dot)
ALLOWED_EXTENSIONS: frozenset[str] = frozenset({"pdf", "png", "jpg", "jpeg"})

# Extension → canonical MIME type
_EXT_TO_MIME: dict[str, str] = {
    "pdf":  "application/pdf",
    "png":  "image/png",
    "jpg":  "image/jpeg",
    "jpeg": "image/jpeg",
}

# File-signature (magic bytes) map.
# Checked against the actual byte content — guards against renamed /
# corrupted files regardless of what the client claims in Content-Type.
_MAGIC_BYTES: dict[str, bytes] = {
    "pdf":  b"%PDF",
    "png":  b"\x89PNG\r\n\x1a\n",
    "jpg":  b"\xff\xd8\xff",
    "jpeg": b"\xff\xd8\xff",
}

# Chunk size used while streaming the incoming file from the ASGI layer.
# 256 KiB is a good balance between memory pressure and number of I/O calls.
_CHUNK_SIZE: int = 256 * 1_024

# Characters that are NOT safe in a display filename.
# Only word characters, dots, hyphens, parentheses, and spaces are kept.
_UNSAFE_CHAR_RE = re.compile(r"[^\w.\-() ]")


# ─── Upload directory settings ────────────────────────────────────────────────


class _UploadSettings(BaseSettings):
    """
    Reads UPLOAD_DIR from the environment / .env file.
    Defaults to the relative path 'uploads' (resolved at request time so
    the working-directory override in tests works correctly).
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    upload_dir: str = Field(default="uploads", alias="UPLOAD_DIR")


_upload_settings = _UploadSettings()


def _get_upload_root() -> Path:
    """Return the upload root directory, creating it if absent."""
    root = Path(_upload_settings.upload_dir)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _user_sheets_dir(user_id: Optional[str]) -> Path:
    """Per-user answer sheet directory: uploads/answer_sheets/{user_id}/"""
    owner = str(user_id) if user_id else "anonymous"
    path = _get_upload_root() / "answer_sheets" / owner
    path.mkdir(parents=True, exist_ok=True)
    return path


# ─── Custom exceptions ────────────────────────────────────────────────────────


class EmptyFileError(HTTPException):
    """Raised when the uploaded file contains zero bytes."""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "The uploaded file is empty.  "
                "Please select a valid file and try again."
            ),
        )


class FileTooLargeError(HTTPException):
    """Raised when accumulated bytes exceed MAX_FILE_SIZE_BYTES."""

    def __init__(self, actual_bytes: int) -> None:
        actual_mb = actual_bytes / (1_024 * 1_024)
        super().__init__(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=(
                f"File size ({actual_mb:.1f} MB) exceeds the maximum "
                f"allowed size of {MAX_FILE_SIZE_LABEL}."
            ),
        )


class InvalidFileTypeError(HTTPException):
    """Raised when the file extension is not in the allow-list."""

    def __init__(self, filename: str) -> None:
        super().__init__(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=(
                f"'{filename}' has an unsupported file type.  "
                f"Allowed types: PDF, PNG, JPG, JPEG."
            ),
        )


class CorruptedFileError(HTTPException):
    """
    Raised when the file's leading bytes do not match the magic-byte
    signature for the declared extension — the file is renamed or corrupted.
    """

    def __init__(self, filename: str) -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"'{filename}' appears to be corrupted or has been renamed.  "
                f"The file content does not match the declared file type."
            ),
        )


# ─── Response dataclass ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class UploadResult:
    """
    Lightweight, immutable response returned by UploadService.upload_answer_sheet().
    """

    id: str
    original_filename: str
    stored_filename: str
    file_path: str
    file_size: int
    status: str = "uploaded"


# ─── Service ──────────────────────────────────────────────────────────────────


class UploadService:
    """
    Validates, stores, and records metadata for uploaded answer-sheet files.

    Each instance is bound to a single SQLAlchemy AsyncSession so it
    participates in the calling HTTP request's database transaction.
    The session is committed (or rolled back) by the `get_db` dependency
    in database/config.py — this service only inserts and flushes.

    Usage
    -----
    service = UploadService(db)
    result  = await service.upload_answer_sheet(file, user_id=current_user.id)
    """

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # ── Public methods ────────────────────────────────────────────────────────

    async def upload_answer_sheet(
        self,
        file: UploadFile,
        user_id: Optional[str] = None,
    ) -> UploadResult:
        """
        Full upload pipeline: validate → read → verify → write → persist.

        Args:
            file:    FastAPI UploadFile from the multipart/form-data request.
            user_id: Authenticated user UUID, or None for anonymous uploads.

        Returns:
            UploadResult(id, filename, status="uploaded").

        Raises:
            EmptyFileError        (400)  — file has zero bytes.
            FileTooLargeError     (413)  — file exceeds 50 MB.
            InvalidFileTypeError  (415)  — unsupported extension.
            CorruptedFileError    (400)  — magic bytes mismatch.
            HTTPException         (500)  — unexpected I/O or DB error.
        """
        original_filename = (file.filename or "").strip() or "unknown"

        # Step 1 — fail fast on obviously bad extension before any I/O
        ext = self._extract_extension(original_filename)
        self._validate_extension(ext, original_filename)

        # Step 2 — stream file into memory, enforce size limit along the way
        content: bytes = await self._read_file(file)

        # Step 3 — verify magic bytes (catches renamed / corrupted files)
        self._validate_magic_bytes(content, ext, original_filename)

        # Step 4 — build path under uploads/answer_sheets/{user_id}/
        stored_filename = f"{uuid.uuid4()}.{ext}"
        dest_path       = _user_sheets_dir(user_id) / stored_filename
        file_path       = str(dest_path).replace("\\", "/")

        # Step 5 — write to disk without blocking the event loop
        await self._write_to_disk(content, dest_path)
        logger.info(
            "upload: file written path=%r size=%d bytes", file_path, len(content)
        )

        # Step 6 — persist metadata row in the database
        record = await self._save_metadata(
            user_id=user_id,
            original_filename=original_filename,
            stored_filename=stored_filename,
            file_path=file_path,
            file_type=_EXT_TO_MIME[ext],
            file_size=len(content),
        )

        # First-page student info extraction (non-fatal)
        try:
            from services.student_info_extraction_service import extract_and_persist_sheet_info  # noqa: PLC0415
            await extract_and_persist_sheet_info(self._db, record)
        except Exception:
            logger.exception("upload: student info extraction failed sheet=%s", record.id)

        logger.info(
            "upload: complete id=%s original=%r user_id=%s",
            record.id,
            original_filename,
            user_id,
        )

        return UploadResult(
            id=record.id,
            original_filename=original_filename,
            stored_filename=stored_filename,
            file_path=file_path,
            file_size=len(content),
            status=ProcessStatus.UPLOADED.value,
        )

    async def get_by_id(
        self, answer_sheet_id: str
    ) -> Optional[AnswerSheet]:
        """
        Fetch an AnswerSheet row by primary key.

        Returns None when the record does not exist so the caller can decide
        whether to raise 404 or handle the missing case differently.
        """
        result = await self._db.execute(
            select(AnswerSheet).where(AnswerSheet.id == answer_sheet_id)
        )
        return result.scalar_one_or_none()

    # ── Private helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _extract_extension(filename: str) -> str:
        """
        Return the lowercase extension without a leading dot.
        Returns an empty string when the filename has no dot.

        Examples:
            'report.PDF'   → 'pdf'
            'photo.JPEG'   → 'jpeg'
            'noextension'  → ''
        """
        parts = filename.rsplit(".", 1)
        return parts[-1].strip().lower() if len(parts) == 2 else ""

    @staticmethod
    def _validate_extension(ext: str, filename: str) -> None:
        """
        Raise InvalidFileTypeError when the extension is not in ALLOWED_EXTENSIONS.

        Checked before any file I/O so the server rejects obviously bad
        requests at minimal cost (no bytes read from the wire).
        """
        if ext not in ALLOWED_EXTENSIONS:
            raise InvalidFileTypeError(filename)

    @staticmethod
    def _validate_magic_bytes(content: bytes, ext: str, filename: str) -> None:
        """
        Compare the file's leading bytes against the expected magic signature.

        Detects:
          - Files renamed to bypass the extension check (e.g. script.sh → doc.pdf)
          - Files whose headers are damaged (partially corrupted uploads)

        Args:
            content:  Full file bytes (already read and size-checked).
            ext:      Lowercase extension used to look up the expected signature.
            filename: Original filename (included in the error message).

        Raises:
            CorruptedFileError when the signature does not match.
        """
        expected = _MAGIC_BYTES.get(ext)
        if expected is None:
            return  # No signature registered for this extension — skip check

        if not content.startswith(expected):
            raise CorruptedFileError(filename)

    @staticmethod
    async def _read_file(file: UploadFile) -> bytes:
        """
        Stream the UploadFile into memory in _CHUNK_SIZE increments.

        Enforces two invariants:
          1. Non-empty: raises EmptyFileError when zero bytes are received.
          2. Size limit: raises FileTooLargeError the moment the accumulated
             byte count exceeds MAX_FILE_SIZE_BYTES — the remaining stream
             bytes are NOT read (fail fast, no wasted I/O).

        Returns:
            Complete file content as a single bytes object.
        """
        await file.seek(0)   # Reset position — some ASGI layers may advance it

        chunks: list[bytes] = []
        total: int = 0

        while True:
            chunk = await file.read(_CHUNK_SIZE)
            if not chunk:
                break

            total += len(chunk)

            if total > MAX_FILE_SIZE_BYTES:
                raise FileTooLargeError(actual_bytes=total)

            chunks.append(chunk)

        if total == 0:
            raise EmptyFileError()

        return b"".join(chunks)

    @staticmethod
    async def _write_to_disk(content: bytes, dest_path: Path) -> None:
        """
        Write the validated file bytes to `dest_path`.

        Uses asyncio.to_thread() so the synchronous open()/write() call runs
        in a thread-pool worker — the event loop remains unblocked during
        the write, which is critical at high upload concurrency.

        The parent directory is created if it does not exist (handles the case
        where UPLOAD_DIR is set to a nested path that hasn't been created yet).

        Raises:
            HTTPException 500 on any OSError / PermissionError.
        """

        def _sync_write() -> None:
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            with open(dest_path, "wb") as fh:
                fh.write(content)

        try:
            await asyncio.to_thread(_sync_write)
        except OSError as exc:
            logger.exception(
                "write_to_disk: OS error writing to path=%s", dest_path
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=(
                    "Failed to save the uploaded file due to a server error.  "
                    "Please try again."
                ),
            ) from exc

    async def _save_metadata(
        self,
        user_id: Optional[str],
        original_filename: str,
        stored_filename: str,
        file_path: str,
        file_type: str,
        file_size: int,
    ) -> AnswerSheet:
        """
        Insert an AnswerSheet row and flush to obtain the PostgreSQL-generated `id`.

        Does NOT commit — the outer transaction is committed by the `get_db`
        dependency in database/config.py when the request completes without error.
        If a downstream exception occurs, the outer transaction rolls back and
        the metadata row is never persisted (the orphaned file on disk would
        need a periodic cleanup job in production).

        Args:
            user_id:           Owner of the upload (nullable).
            original_filename: Raw client-supplied filename (for display/audit).
            stored_filename:   UUID-based on-disk name (e.g. '<uuid>.pdf').
            file_path:         Relative path from project root to the file.
            file_type:         Validated MIME type string.
            file_size:         Exact byte count after reading.

        Returns:
            The newly inserted AnswerSheet ORM instance with a populated `id`.

        Raises:
            HTTPException 500 on any unexpected DB error.
        """
        record = AnswerSheet(
            user_id=user_id,
            original_filename=original_filename,
            stored_filename=stored_filename,
            file_path=file_path,
            file_type=file_type,
            file_size=file_size,
            upload_status=ProcessStatus.UPLOADED.value,
            ocr_status=ProcessStatus.UPLOADED.value,
            grading_status=ProcessStatus.UPLOADED.value,
        )
        self._db.add(record)

        try:
            # flush() sends the INSERT to the DB and populates `record.id`
            # without issuing a COMMIT — the session stays in-transaction.
            await self._db.flush()
            # refresh() re-reads the row so server defaults (created_at etc.)
            # are available on the instance without waiting for the commit.
            await self._db.refresh(record)
        except Exception as exc:
            logger.exception(
                "save_metadata: DB insert failed file=%r user_id=%s",
                original_filename,
                user_id,
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=(
                    "Failed to record upload metadata due to a server error.  "
                    "Please try again."
                ),
            ) from exc

        return record
