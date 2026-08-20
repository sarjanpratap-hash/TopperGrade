"""
services/exam_ocr_service.py

Real OCR extraction for exam question papers and answer keys.
Uses the shared PaddleOCR/Tesseract engine — never fabricates answers.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from ocr.ocr_service import OcrService

logger = logging.getLogger("toppergrade.services.exam_ocr")

# Below this confidence (0–100) extracted text is left blank for teacher review.
OCR_POPULATE_THRESHOLD = 70.0

_DIFFICULTY_CYCLE = ("easy", "medium", "hard", "medium")


def _parse_question_number(raw: str) -> int | None:
    if not raw:
        return None
    cleaned = re.sub(r"[^0-9]", "", str(raw).strip())
    if not cleaned:
        return None
    num = int(cleaned)
    return num if 1 <= num <= 100 else None


def distribute_marks(n_questions: int, total_marks: float) -> list[float]:
    """Split total marks evenly; last question absorbs rounding remainder."""
    if n_questions <= 0:
        return []
    base = round(total_marks / n_questions, 1)
    marks: list[float] = []
    allocated = 0.0
    for i in range(1, n_questions + 1):
        if i == n_questions:
            marks.append(round(total_marks - allocated, 1))
        else:
            marks.append(base)
            allocated += base
    return marks


def _blocks_from_ocr_results(results: list[Any]) -> list[dict[str, Any]]:
    """Convert OcrResult rows into numbered blocks."""
    blocks: list[dict[str, Any]] = []
    for r in results:
        num = _parse_question_number(r.question_number)
        if num is None:
            continue
        text = (r.answer or "").strip()
        if not text:
            continue
        blocks.append({
            "question_number": num,
            "text": text,
            "confidence": round(float(r.confidence or 0) * 100, 1),
            "page": int(r.page or 1),
        })
    return blocks


def _merge_blocks_by_question(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Merge OCR blocks that share a question number (e.g. text split across pages).

    Concatenates text, keeps the earliest page, and uses the minimum confidence.
    """
    merged: dict[int, dict[str, Any]] = {}
    for block in blocks:
        num = int(block["question_number"])
        if num not in merged:
            merged[num] = dict(block)
            continue
        existing = merged[num]
        existing["text"] = f"{existing['text']} {block['text']}".strip()
        existing["confidence"] = min(
            float(existing.get("confidence") or 0),
            float(block.get("confidence") or 0),
        )
        existing["page"] = min(
            int(existing.get("page") or 1),
            int(block.get("page") or 1),
        )
    return sorted(merged.values(), key=lambda b: b["question_number"])


_Q_LINE_PATTERN = re.compile(
    r"""
    ^[\s]*
    (?:
        Q[\.\- ]?\s*(\d{1,2})
      | (?:Question|Ques)[\.\- ]?\s*(\d{1,2})
      | (\d{1,2})[.)]\s+
      | \((\d{1,2})\)\s*
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)


def _blocks_from_raw_lines_per_page(raw_lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Page-aware fallback parser when cross-page Q&A grouping misses later pages.

    Scans each page independently for question-number markers.
    """
    by_page: dict[int, list[dict[str, Any]]] = {}
    for line in raw_lines:
        page = int(line.get("page") or 1)
        by_page.setdefault(page, []).append(line)

    blocks: list[dict[str, Any]] = []
    for page in sorted(by_page):
        current_num: int | None = None
        parts: list[str] = []
        conf_values: list[float] = []

        def _flush() -> None:
            nonlocal current_num, parts, conf_values
            if current_num is None or not parts:
                return
            text = " ".join(parts).strip()
            if len(text.replace(" ", "")) < 2:
                parts = []
                conf_values = []
                return
            avg_conf = sum(conf_values) / len(conf_values) if conf_values else 0.0
            blocks.append({
                "question_number": current_num,
                "text": text,
                "confidence": round(avg_conf * 100, 1),
                "page": page,
            })
            parts = []
            conf_values = []

        for line in by_page[page]:
            text = (line.get("text") or "").strip()
            if not text:
                continue
            match = _Q_LINE_PATTERN.match(text)
            if match:
                _flush()
                num_raw = next(g for g in match.groups() if g)
                current_num = int(num_raw)
                inline = text[match.end():].strip()
                if inline:
                    parts.append(inline)
                    conf_values.append(float(line.get("confidence") or 0))
            elif current_num is not None:
                parts.append(text)
                conf_values.append(float(line.get("confidence") or 0))

        _flush()

    return _merge_blocks_by_question(blocks)


async def extract_document_blocks(pdf_path: Path) -> list[dict[str, Any]]:
    """
    OCR a PDF and return numbered text blocks from ALL pages.

    Each block: question_number, text, confidence (0–100), page.

    Pipeline
    --------
    1. Full-document OCR (every page rasterised and processed).
    2. Parse Q&A blocks and merge duplicates across pages.
    3. If too few blocks vs page count, run per-page raw-line fallback and merge.
    """
    if not pdf_path.is_file():
        return []

    svc = OcrService()

    raw_lines = await svc.get_raw_lines(str(pdf_path))
    pages_seen = {int(ln.get("page") or 1) for ln in raw_lines}
    logger.info(
        "extract_document_blocks: pdf=%s raw_lines=%d pages=%d",
        pdf_path.name, len(raw_lines), len(pages_seen),
    )

    results = await svc.extract_text(str(pdf_path))
    blocks = _merge_blocks_by_question(_blocks_from_ocr_results(results))

    if len(pages_seen) > 1:
        page_fallback = _blocks_from_raw_lines_per_page(raw_lines)
        if len(page_fallback) > len(blocks):
            logger.info(
                "extract_document_blocks: using per-page fallback "
                "(qa=%d fallback=%d pages=%d)",
                len(blocks), len(page_fallback), len(pages_seen),
            )
            blocks = _merge_blocks_by_question(blocks + page_fallback)

    blocks.sort(key=lambda b: b["question_number"])
    logger.info(
        "extract_document_blocks: pdf=%s blocks=%d pages=%d",
        pdf_path.name, len(blocks), len(pages_seen),
    )
    return blocks


def _page_for_index(index: int, total: int, page_count: int) -> int:
    if total <= 1 or page_count <= 1:
        return 1
    return max(1, round(1 + (index - 1) * (page_count - 1) / (total - 1)))


def build_questions_from_question_paper(
    blocks: list[dict[str, Any]],
    *,
    total_marks: float,
    page_count: int = 1,
    fallback_count: int = 0,
) -> list[dict[str, Any]]:
    """
    Build question rows from question-paper OCR blocks.

    Populates question_text only when confidence is high enough.
    correct_answer is always left empty (filled from answer-key OCR later).
    """
    if not blocks and fallback_count > 0:
        blocks = [
            {
                "question_number": i,
                "text": "",
                "confidence": 0.0,
                "page": _page_for_index(i, fallback_count, page_count),
            }
            for i in range(1, fallback_count + 1)
        ]

    if not blocks:
        return []

    numbers = sorted({b["question_number"] for b in blocks})
    marks_list = distribute_marks(len(numbers), total_marks)
    by_num = {b["question_number"]: b for b in blocks}

    rows: list[dict[str, Any]] = []
    for idx, num in enumerate(numbers):
        block = by_num[num]
        conf = float(block.get("confidence") or 0)
        raw_text = (block.get("text") or "").strip()

        if conf >= OCR_POPULATE_THRESHOLD and raw_text:
            question_text = raw_text[:4000]
            teacher_notes = None
        else:
            question_text = ""
            teacher_notes = (
                f"Review required — question OCR confidence {conf:.0f}% "
                f"(below {OCR_POPULATE_THRESHOLD:.0f}%). Enter question text manually."
            )

        rows.append({
            "question_number": num,
            "question_text": question_text,
            "correct_answer": "",
            "max_marks": marks_list[idx],
            "difficulty": _DIFFICULTY_CYCLE[idx % len(_DIFFICULTY_CYCLE)],
            "keywords": None,
            "page_number": block.get("page") or _page_for_index(idx + 1, len(numbers), page_count),
            "notes": None,
            "teacher_notes": teacher_notes,
            "ocr_confidence": conf,
        })

    return rows


def map_answer_key_blocks_to_questions(
    existing_rows: list[dict[str, Any]],
    blocks: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int, int]:
    """
    Map answer-key OCR blocks onto existing question rows by question_number.

    Returns (updated_rows, populated_count, review_required_count).
    """
    if not existing_rows:
        return existing_rows, 0, 0

    by_num = {b["question_number"]: b for b in blocks}
    populated = review = 0

    updated: list[dict[str, Any]] = []
    for row in existing_rows:
        num = int(row["question_number"])
        block = by_num.get(num)
        new_row = dict(row)

        if not block:
            updated.append(new_row)
            continue

        conf = float(block.get("confidence") or 0)
        text = (block.get("text") or "").strip()

        if conf >= OCR_POPULATE_THRESHOLD and text:
            new_row["correct_answer"] = text[:2000]
            populated += 1
        else:
            new_row["correct_answer"] = ""
            new_row["teacher_notes"] = (
                new_row.get("teacher_notes")
                or f"Review required — answer OCR confidence {conf:.0f}% "
                   f"(below {OCR_POPULATE_THRESHOLD:.0f}%). Enter expected answer manually."
            )
            review += 1

        new_row["answer_ocr_confidence"] = conf
        updated.append(new_row)

    return updated, populated, review


def build_legacy_questions_from_answer_key(
    blocks: list[dict[str, Any]],
    *,
    total_marks: float,
    page_count: int = 1,
    fallback_count: int = 0,
) -> list[dict[str, Any]]:
    """
    Backward-compatible path when no question paper was uploaded.

    Creates questions from answer-key OCR only. question_text defaults to
    'Question N' when stems were not extracted separately.
    """
    if not blocks and fallback_count > 0:
        blocks = [
            {
                "question_number": i,
                "text": "",
                "confidence": 0.0,
                "page": _page_for_index(i, fallback_count, page_count),
            }
            for i in range(1, fallback_count + 1)
        ]

    if not blocks:
        return []

    numbers = sorted({b["question_number"] for b in blocks})
    marks_list = distribute_marks(len(numbers), total_marks)
    by_num = {b["question_number"]: b for b in blocks}

    rows: list[dict[str, Any]] = []
    for idx, num in enumerate(numbers):
        block = by_num[num]
        conf = float(block.get("confidence") or 0)
        text = (block.get("text") or "").strip()

        if conf >= OCR_POPULATE_THRESHOLD and text:
            correct_answer = text[:2000]
            teacher_notes = None
        else:
            correct_answer = ""
            teacher_notes = (
                f"Review required — answer OCR confidence {conf:.0f}% "
                f"(below {OCR_POPULATE_THRESHOLD:.0f}%). Enter expected answer manually."
            )

        rows.append({
            "question_number": num,
            "question_text": f"Question {num}",
            "correct_answer": correct_answer,
            "max_marks": marks_list[idx],
            "difficulty": _DIFFICULTY_CYCLE[idx % len(_DIFFICULTY_CYCLE)],
            "keywords": None,
            "page_number": block.get("page") or _page_for_index(idx + 1, len(numbers), page_count),
            "notes": None,
            "teacher_notes": teacher_notes,
            "ocr_confidence": conf,
        })

    return rows
