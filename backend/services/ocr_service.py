"""
services/ocr_service.py

High-level OCR service for TopperGrade.

Responsibility
--------------
This service bridges the HTTP API layer and the low-level OCR engine
(`ocr/ocr_service.py`).  It handles:

  1. File validation  — extension + magic-byte check before any heavy work.
  2. Temporary I/O   — safely writes UploadFile bytes to a tempfile, cleans up.
  3. Engine dispatch — calls the async `ocr.ocr_service.OcrService.get_raw_lines()`.
  4. Aggregation     — groups raw text lines by page, computes per-page stats.
  5. Schema mapping  — returns typed `OcrPage` and `OcrResponse` objects ready
                       to be serialised by the FastAPI response model.

Layer diagram
-------------
    api/ocr.py
       │  UploadFile
       ▼
    services/ocr_service.py          ← YOU ARE HERE
       │  file_path (tmp)
       ▼
    ocr/ocr_service.py               ← low-level engine (PaddleOCR + Tesseract)
       │  list[_RawLine]
       ▼
    schemas/ocr.py  (OcrPage / OcrResponse)

Public interface
----------------
    OcrService().process(file: UploadFile, *, timer_start: float) -> OcrResponse

Custom exceptions (all inherit HTTPException so FastAPI handles them natively)
--------------------------------------------------------------------------------
    UnsupportedFileTypeError  415
    EmptyFileError            400
    FileTooLargeError         413
    OcrProcessingError        422
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
import time
from pathlib import Path
from typing import Optional

from fastapi import HTTPException, UploadFile, status

from schemas.ocr import OcrPage, OcrResponse

logger = logging.getLogger("toppergrade.services.ocr")

# ─── Constants ────────────────────────────────────────────────────────────────

ALLOWED_EXTENSIONS: frozenset[str] = frozenset({"pdf", "png", "jpg", "jpeg"})

# Extension → canonical MIME type
_EXT_MIME: dict[str, str] = {
    "pdf":  "application/pdf",
    "png":  "image/png",
    "jpg":  "image/jpeg",
    "jpeg": "image/jpeg",
}

# Magic-byte signatures for server-side content verification
_MAGIC_BYTES: dict[str, bytes] = {
    "pdf":  b"%PDF",
    "png":  b"\x89PNG\r\n\x1a\n",
    "jpg":  b"\xff\xd8\xff",
    "jpeg": b"\xff\xd8\xff",
}

MAX_FILE_BYTES: int = 50 * 1_024 * 1_024   # 50 MB
_CHUNK_SIZE:    int = 256 * 1_024           # 256 KB streaming chunk


# ─── Custom HTTP exceptions ───────────────────────────────────────────────────

class UnsupportedFileTypeError(HTTPException):
    def __init__(self, filename: str) -> None:
        super().__init__(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=(
                f"'{filename}' has an unsupported file type.  "
                f"Allowed: PDF, PNG, JPG, JPEG."
            ),
        )


class EmptyFileError(HTTPException):
    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The uploaded file is empty.  Please upload a valid document.",
        )


class FileTooLargeError(HTTPException):
    def __init__(self, actual_mb: float) -> None:
        super().__init__(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=(
                f"File size ({actual_mb:.1f} MB) exceeds the 50 MB limit."
            ),
        )


class OcrProcessingError(HTTPException):
    def __init__(self, detail: str) -> None:
        super().__init__(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"OCR processing failed: {detail}",
        )


# ═══════════════════════════════════════════════════════════════════════════════
# OCR SERVICE
# ═══════════════════════════════════════════════════════════════════════════════

class OcrService:
    """
    High-level, async OCR service.

    Accepts a raw FastAPI UploadFile, validates it, and returns a structured
    OcrResponse with per-page text and confidence percentages.

    Usage
    -----
        service = OcrService()
        result  = await service.process(upload_file)
    """

    # ── Public entry point ────────────────────────────────────────────────────

    async def process(
        self,
        file: UploadFile,
        *,
        timer_start: Optional[float] = None,
    ) -> OcrResponse:
        """
        Full pipeline:  validate → buffer → temp-write → OCR → aggregate.

        Args
        ----
        file         : FastAPI UploadFile from the multipart request.
        timer_start  : Optional start time from time.perf_counter().
                       When provided, processing_time_ms is measured end-to-end.

        Returns
        -------
        OcrResponse with per-page text, confidence (%), and word counts.

        Raises
        ------
        UnsupportedFileTypeError  (415)  — bad extension or magic bytes.
        EmptyFileError            (400)  — zero bytes received.
        FileTooLargeError         (413)  — exceeds MAX_FILE_BYTES.
        OcrProcessingError        (422)  — OCR engine failure.
        HTTPException             (500)  — unexpected I/O error.
        """
        if timer_start is None:
            timer_start = time.perf_counter()

        original_name = (file.filename or "upload").strip()
        ext           = self._extract_extension(original_name)

        # ── 1. Extension check ────────────────────────────────────────────────
        if ext not in ALLOWED_EXTENSIONS:
            raise UnsupportedFileTypeError(original_name)

        # ── 2. Read file bytes (enforce size limit while streaming) ───────────
        content = await self._read_file(file)

        # ── 3. Magic-byte check (content ≠ extension) ─────────────────────────
        self._check_magic_bytes(content, ext, original_name)

        # ── 4. Write to temp file, run OCR, clean up ──────────────────────────
        raw_lines = await self._run_ocr(content, ext)

        # ── 5. Group raw lines by page ────────────────────────────────────────
        pages = self._aggregate_pages(raw_lines)

        if not pages:
            raise OcrProcessingError(
                "OCR produced no readable text.  "
                "The file may be blank, severely corrupted, or image quality is too low."
            )

        elapsed_ms = round((time.perf_counter() - timer_start) * 1_000, 2)

        logger.info(
            "OCR complete: file=%r pages=%d elapsed=%.0fms",
            original_name, len(pages), elapsed_ms,
        )

        return OcrResponse(
            status             = "success",
            file_name          = original_name,
            file_type          = ext,
            total_pages        = len(pages),
            processing_time_ms = elapsed_ms,
            pages              = pages,
        )

    # ── Static helpers ────────────────────────────────────────────────────────

    @staticmethod
    def _extract_extension(filename: str) -> str:
        """Return the lowercase file extension without a leading dot."""
        parts = filename.rsplit(".", 1)
        return parts[-1].strip().lower() if len(parts) == 2 else ""

    @staticmethod
    def _check_magic_bytes(content: bytes, ext: str, filename: str) -> None:
        """Raise UnsupportedFileTypeError if leading bytes mismatch the extension."""
        expected = _MAGIC_BYTES.get(ext)
        if expected and not content.startswith(expected):
            raise UnsupportedFileTypeError(
                f"{filename} (content does not match the declared '{ext}' type)"
            )

    @staticmethod
    async def _read_file(file: UploadFile) -> bytes:
        """
        Stream UploadFile into memory, enforcing size limit and non-empty check.

        Uses chunked reading so large files fail-fast without consuming full memory
        before the limit is detected.
        """
        await file.seek(0)

        chunks: list[bytes] = []
        total  = 0

        while True:
            chunk = await file.read(_CHUNK_SIZE)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_FILE_BYTES:
                raise FileTooLargeError(actual_mb=total / (1_024 * 1_024))
            chunks.append(chunk)

        if total == 0:
            raise EmptyFileError()

        return b"".join(chunks)

    @staticmethod
    async def _run_ocr(content: bytes, ext: str) -> list[dict]:
        """
        Write bytes to a named temp file, run the OCR engine, then delete the file.

        The OCR engine (`ocr.ocr_service.OcrService`) requires a filesystem path
        (not raw bytes) because pdf2image and PaddleOCR both need a seekable file.
        `delete=False` is used for Windows compatibility — we clean up manually.

        All CPU-bound work inside the engine already runs in asyncio.to_thread(),
        so this coroutine yields control back to the event loop during processing.
        """
        # Import here (lazy) — avoids model initialisation at startup for every
        # worker process; the engine only loads PaddleOCR on first real request.
        from ocr.ocr_service import OcrService as _Engine  # noqa: PLC0415

        tmp_path: Optional[Path] = None

        try:
            # Write to a named temp file (delete=False for Windows compatibility)
            with tempfile.NamedTemporaryFile(
                suffix=f".{ext}",
                delete=False,
            ) as tmp:
                tmp.write(content)
                tmp_path = Path(tmp.name)

            logger.debug("OCR temp file: %s (%d bytes)", tmp_path, len(content))

            engine = _Engine()
            raw_lines: list[dict] = await engine.get_raw_lines(str(tmp_path))
            return raw_lines

        except (ValueError, RuntimeError) as exc:
            # Engine raises ValueError (bad path) or RuntimeError (engine failure)
            raise OcrProcessingError(str(exc)) from exc

        except HTTPException:
            raise  # Re-raise our own exceptions unchanged

        except Exception as exc:
            logger.exception("Unexpected OCR error: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="An unexpected error occurred during OCR processing.",
            ) from exc

        finally:
            # Always delete the temp file
            if tmp_path and tmp_path.exists():
                await asyncio.to_thread(tmp_path.unlink, missing_ok=True)

    @staticmethod
    def _aggregate_pages(raw_lines: list[dict]) -> list[OcrPage]:
        """
        Convert a flat list of per-line OCR dicts into per-page OcrPage objects.

        Input line format (from ocr.ocr_service.OcrService.get_raw_lines):
            { "text": str, "confidence": float (0–1), "page": int }

        Output:
            One OcrPage per unique page number, sorted by page number.
            - text       : lines joined with "\\n", preserving reading order
                           (the engine already sorts lines top-to-bottom).
            - confidence : arithmetic mean of per-line confidences × 100
                           (converted from 0–1 fraction to 0–100 percentage).
            - word_count : whitespace-split count of the joined text.
        """
        # Group lines by page
        page_buckets: dict[int, list[dict]] = {}
        for line in raw_lines:
            page_num = int(line.get("page", 1))
            page_buckets.setdefault(page_num, []).append(line)

        pages: list[OcrPage] = []
        for page_num in sorted(page_buckets.keys()):
            lines       = page_buckets[page_num]
            joined_text = "\n".join(ln["text"] for ln in lines if ln.get("text"))

            confidences = [
                float(ln["confidence"])
                for ln in lines
                if ln.get("confidence") is not None
            ]
            avg_conf_pct = (
                round(sum(confidences) / len(confidences) * 100, 2)
                if confidences
                else 0.0
            )
            word_count = len(joined_text.split())

            pages.append(
                OcrPage(
                    page       = page_num,
                    text       = joined_text,
                    confidence = avg_conf_pct,
                    word_count = word_count,
                )
            )

        return pages
