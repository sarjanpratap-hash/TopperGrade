"""
services/student_info_extraction_service.py

Extract student metadata from the first page of an answer sheet using OCR + patterns.

Manual teacher entries always take priority over OCR-derived values.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from core.paths import resolve_stored_file_path
from models.answer_sheet import AnswerSheet
from models.evaluation_job import EvaluationJob
from models.manual_evaluation import ManualEvaluation

logger = logging.getLogger("toppergrade.services.student_info_extraction")

# ─── Label patterns (value group 1) ───────────────────────────────────────────

_NAME_LABELS = re.compile(
    r"(?:student\s*)?name\s*[:\-]\s*(.+)",
    re.IGNORECASE,
)
_ROLL_LABELS = re.compile(
    r"(?:roll(?:\s*(?:no|number))?|admission\s*no)\s*[:\-]\s*([A-Za-z0-9][A-Za-z0-9\-/_]*)",
    re.IGNORECASE,
)
_CLASS_LABELS = re.compile(
    r"class\s*[:\-]\s*([^\n\r|]+)",
    re.IGNORECASE,
)
_SECTION_LABELS = re.compile(
    r"section\s*[:\-]\s*([A-Za-z0-9]+)",
    re.IGNORECASE,
)
_EMAIL_INLINE = re.compile(
    r"(?:email|e-?mail)\s*[:\-]\s*([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})",
    re.IGNORECASE,
)
_EMAIL_ANY = re.compile(
    r"\b([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})\b",
)

_CLASS_HEURISTIC = re.compile(
    r"\b(?:class\s*)?(?:VIII|IX|X|XI|XII|8|9|10|11|12)\b",
    re.IGNORECASE,
)
_ROMAN_CLASS = {"VIII": "8", "IX": "9", "X": "10", "XI": "11", "XII": "12"}

_NAME_NOISE = re.compile(
    r"^(?:answer\s*sheet|examination|exam|subject|date|time|school|college|"
    r"instructions|total\s*marks|max(?:imum)?\s*marks|roll|class|section|email).*$",
    re.IGNORECASE,
)


def format_student_display_label(
    name: Optional[str],
    roll: Optional[str],
) -> str:
    """Human label: 'Rahul Sharma — Roll 24CS101' or 'Unknown Student'."""
    label = (name or "").strip() or "Unknown Student"
    roll_s = (roll or "").strip()
    if roll_s:
        return f"{label} — Roll {roll_s}"
    return label


def _clean_value(value: str, max_len: int = 120) -> str:
    v = re.sub(r"\s+", " ", (value or "").strip(" :|-\t"))
    return v[:max_len]


def _line_confidence(line: dict[str, Any]) -> float:
    raw = float(line.get("confidence") or 0)
    if raw <= 1.0:
        return round(raw * 100, 1)
    return round(raw, 1)


def _first_page_lines(raw_lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [ln for ln in raw_lines if int(ln.get("page") or 1) == 1] or list(raw_lines)


def _parse_from_text(full_text: str) -> dict[str, tuple[Optional[str], float, str]]:
    """Return field -> (value, confidence, source)."""
    out: dict[str, tuple[Optional[str], float, str]] = {
        "student_name": (None, 0.0, ""),
        "roll_number":  (None, 0.0, ""),
        "class_name":   (None, 0.0, ""),
        "section":      (None, 0.0, ""),
        "email":        (None, 0.0, ""),
    }

    for raw_line in full_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        m = _NAME_LABELS.search(line)
        if m and not out["student_name"][0]:
            out["student_name"] = (_clean_value(m.group(1), 80), 0.92, "label")

        m = _ROLL_LABELS.search(line)
        if m and not out["roll_number"][0]:
            out["roll_number"] = (_clean_value(m.group(1), 40), 0.90, "label")

        m = _CLASS_LABELS.search(line)
        if m and not out["class_name"][0]:
            out["class_name"] = (_clean_value(m.group(1), 40), 0.88, "label")

        m = _SECTION_LABELS.search(line)
        if m and not out["section"][0]:
            out["section"] = (_clean_value(m.group(1), 20), 0.88, "label")

        m = _EMAIL_INLINE.search(line)
        if m and not out["email"][0]:
            out["email"] = (m.group(1).strip().lower(), 0.90, "label")

    if not out["email"][0]:
        m = _EMAIL_ANY.search(full_text)
        if m:
            out["email"] = (m.group(1).strip().lower(), 0.72, "heuristic")

    return out


def _heuristic_name(lines: list[dict[str, Any]]) -> tuple[Optional[str], float]:
    """Top-of-page, large-ish alphabetic line as possible student name."""
    if not lines:
        return None, 0.0

    ys = [float(ln.get("y_pos") or 0) for ln in lines if ln.get("y_pos") is not None]
    y_cut = min(ys) + (max(ys) - min(ys)) * 0.35 if ys and max(ys) > min(ys) else float("inf")

    candidates: list[tuple[str, float, float]] = []
    for ln in lines:
        text = (ln.get("text") or "").strip()
        if len(text) < 3 or len(text) > 60:
            continue
        if _NAME_NOISE.match(text):
            continue
        if not re.search(r"[A-Za-z]{2,}", text):
            continue
        if re.fullmatch(r"[\d\W]+", text):
            continue
        y = float(ln.get("y_pos") or 0)
        if y > y_cut:
            continue
        conf = _line_confidence(ln)
        alpha_ratio = sum(c.isalpha() or c.isspace() for c in text) / max(len(text), 1)
        score = conf * (0.6 + 0.4 * alpha_ratio)
        candidates.append((text, score, y))

    if not candidates:
        return None, 0.0

    candidates.sort(key=lambda c: (-c[1], c[2]))
    best = _clean_value(candidates[0][0], 80)
    return best, round(min(0.68, candidates[0][1] / 100), 2)


def _heuristic_roll(lines: list[dict[str, Any]], full_text: str) -> tuple[Optional[str], float]:
    for ln in lines:
        text = (ln.get("text") or "").strip()
        m = re.search(r"\b([A-Z]{0,4}\d{2,}[A-Z0-9\-/_]{0,12})\b", text)
        if m and not _NAME_NOISE.match(text):
            return m.group(1), 0.58
        m = re.search(r"\b(\d{4,12})\b", text)
        if m and "marks" not in text.lower():
            return m.group(1), 0.50

    m = re.search(r"\b([A-Z]{1,4}\d{3,}[A-Z0-9]*)\b", full_text)
    if m:
        return m.group(1), 0.48
    return None, 0.0


def _heuristic_class(full_text: str) -> tuple[Optional[str], float]:
    m = _CLASS_HEURISTIC.search(full_text)
    if not m:
        return None, 0.0
    token = m.group(0).replace("class", "").strip().upper()
    for roman, num in _ROMAN_CLASS.items():
        if roman in token.upper():
            return num, 0.55
    digits = re.search(r"\b(8|9|10|11|12)\b", token)
    if digits:
        return digits.group(1), 0.55
    return _clean_value(token, 20), 0.50


def parse_student_info(
    raw_lines: list[dict[str, Any]],
    *,
    page: int = 1,
) -> dict[str, Any]:
    """
    Parse student fields + per-field confidence from first-page OCR lines.
    """
    lines = _first_page_lines(raw_lines)
    full_text = "\n".join((ln.get("text") or "").strip() for ln in lines if ln.get("text"))

    parsed = _parse_from_text(full_text)

    if not parsed["student_name"][0]:
        name, conf = _heuristic_name(lines)
        if name:
            parsed["student_name"] = (name, conf, "heuristic")

    if not parsed["roll_number"][0]:
        roll, conf = _heuristic_roll(lines, full_text)
        if roll:
            parsed["roll_number"] = (roll, conf, "heuristic")

    if not parsed["class_name"][0]:
        cls, conf = _heuristic_class(full_text)
        if cls:
            parsed["class_name"] = (cls, conf, "heuristic")

    payload: dict[str, Any] = {
        "page": page,
        "extracted_at": datetime.now(timezone.utc).isoformat(),
        "confidence": {},
        "source": {},
    }
    for field, (value, conf, source) in parsed.items():
        if value:
            payload[field] = value
            payload["confidence"][field] = round(float(conf), 2)
            payload["source"][field] = source

    logger.info(
        "parse_student_info: name=%r roll=%r class=%r section=%r email=%r",
        payload.get("student_name"),
        payload.get("roll_number"),
        payload.get("class_name"),
        payload.get("section"),
        payload.get("email"),
    )
    return payload


async def ocr_first_page_lines(file_path: Path) -> list[dict[str, Any]]:
    """Run OCR on page 1 only."""
    from ocr.ocr_service import OcrService  # noqa: PLC0415

    engine = OcrService()
    return await engine.get_first_page_raw_lines(str(file_path))


async def extract_student_info_from_file(file_path: Path) -> dict[str, Any]:
    """OCR first page + parse student metadata."""
    if not file_path.is_file():
        logger.warning("extract_student_info_from_file: missing %s", file_path)
        return {}
    try:
        raw_lines = await ocr_first_page_lines(file_path)
        return parse_student_info(raw_lines, page=1)
    except Exception:
        logger.exception("extract_student_info_from_file: failed path=%s", file_path)
        return {}


def pick_value(
    manual: Optional[str],
    extracted: Optional[str],
) -> Optional[str]:
    """Manual value wins over OCR."""
    if manual is not None and str(manual).strip():
        return str(manual).strip()
    if extracted is not None and str(extracted).strip():
        return str(extracted).strip()
    return None


def merged_student_fields(
    *,
    manual: Optional[dict[str, Any]] = None,
    extracted: Optional[dict[str, Any]] = None,
) -> dict[str, Optional[str]]:
    """Merge manual + OCR with manual priority."""
    ext = extracted or {}
    man = manual or {}
    return {
        "student_name": pick_value(man.get("student_name"), ext.get("student_name")),
        "roll_number":  pick_value(man.get("roll_number"),  ext.get("roll_number")),
        "class_name":   pick_value(man.get("class_name"),   ext.get("class_name")),
        "section":      pick_value(man.get("section"),      ext.get("section")),
        "email":        pick_value(man.get("student_email") or man.get("email"), ext.get("email")),
    }


async def extract_and_persist_sheet_info(
    db: AsyncSession,
    sheet: AnswerSheet,
) -> dict[str, Any]:
    """OCR first page of a sheet and store JSON on the row."""
    disk = resolve_stored_file_path((sheet.file_path or "").replace("\\", "/"))
    info = await extract_student_info_from_file(disk)
    if info:
        sheet.extracted_student_info = info
        await db.flush()
        logger.info("extract_and_persist_sheet_info: sheet=%s fields=%s", sheet.id, list(info.keys()))
    return info


def apply_extracted_to_job(job: EvaluationJob, extracted: dict[str, Any]) -> None:
    """Fill empty evaluation-job student fields from OCR (never overwrite)."""
    if not extracted:
        return
    if not (job.student_name or "").strip() and extracted.get("student_name"):
        job.student_name = extracted["student_name"]
    if not (job.student_roll or "").strip() and extracted.get("roll_number"):
        job.student_roll = extracted["roll_number"]
    if not (job.student_class or "").strip() and extracted.get("class_name"):
        job.student_class = extracted["class_name"]
    if not (job.student_section or "").strip() and extracted.get("section"):
        job.student_section = extracted["section"]


def apply_extracted_to_manual(ev: ManualEvaluation, extracted: dict[str, Any]) -> None:
    """Fill empty manual-evaluation fields from OCR (never overwrite)."""
    if not extracted:
        return
    if not (ev.student_name or "").strip() and extracted.get("student_name"):
        ev.student_name = extracted["student_name"]
    if not (ev.roll_number or "").strip() and extracted.get("roll_number"):
        ev.roll_number = extracted["roll_number"]
    if not (ev.class_name or "").strip() and extracted.get("class_name"):
        ev.class_name = extracted["class_name"]
    if not (ev.section or "").strip() and extracted.get("section"):
        ev.section = extracted["section"]
    if hasattr(ev, "student_email") and not (getattr(ev, "student_email", None) or "").strip():
        if extracted.get("email"):
            ev.student_email = extracted["email"]
