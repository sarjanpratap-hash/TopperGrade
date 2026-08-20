"""
services/document_text_service.py

Extract plain text from syllabus / previous-paper uploads.
Supports PDF (OCR + embedded text), TXT, DOCX, images.
"""

from __future__ import annotations

import logging
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

logger = logging.getLogger("toppergrade.services.document_text")


async def extract_text_from_file(file_path: Path, file_type: str) -> tuple[str, int]:
    """
    Return (full_text, page_count).
    """
    ext = file_type.lower().lstrip(".")
    if ext == "txt":
        text = file_path.read_text(encoding="utf-8", errors="ignore")
        return text, 1

    if ext in ("docx",):
        return _extract_docx(file_path), 1

    if ext in ("pdf",):
        return await _extract_pdf(file_path)

    if ext in ("png", "jpg", "jpeg", "webp", "gif"):
        return await _ocr_image(file_path), 1

    raise ValueError(f"Unsupported file type: {file_type}")


def _extract_docx(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as zf:
            xml = zf.read("word/document.xml")
        root = ElementTree.fromstring(xml)
        paragraphs: list[str] = []
        for p in root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"):
            texts = [t.text for t in p.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t") if t.text]
            if texts:
                paragraphs.append("".join(texts))
        return "\n".join(paragraphs)
    except Exception as exc:
        logger.warning("docx extract failed: %s", exc)
        return ""


async def _extract_pdf(path: Path) -> tuple[str, int]:
    content = path.read_bytes()
    embedded = _extract_pdf_embedded_text(content)
    page_count = max(1, embedded.count("\f") + 1) if embedded else 1

    try:
        from ocr.ocr_service import OcrService  # noqa: PLC0415
        svc = OcrService()
        raw_lines = await svc.get_raw_lines(str(path))
        ocr_text = "\n".join(ln["text"] for ln in raw_lines if ln.get("text"))
        pages = {int(ln.get("page") or 1) for ln in raw_lines}
        page_count = max(page_count, len(pages), 1)
        combined = (embedded + "\n\n" + ocr_text).strip() if embedded else ocr_text
        return combined, page_count
    except Exception as exc:
        logger.warning("pdf ocr fallback: %s", exc)
        return embedded or "", page_count


def _extract_pdf_embedded_text(content: bytes) -> str:
    try:
        raw = content.decode("latin-1", errors="ignore")
        chunks = re.findall(
            r'\(([^\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f)]{2,300})\)\s*T[Jj]',
            raw,
        )
        return " ".join(chunks) if chunks else ""
    except Exception:
        return ""


async def _ocr_image(path: Path) -> str:
    from ocr.ocr_service import OcrService  # noqa: PLC0415
    svc = OcrService()
    raw_lines = await svc.get_raw_lines(str(path))
    return "\n".join(ln["text"] for ln in raw_lines if ln.get("text"))
