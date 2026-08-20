"""
services/question_mapping_service.py

Backward-compatible facade — delegates to answer_segmentation_service.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from models.exam import ExamQuestion
from services.answer_segmentation_service import (
    segment_answers,
    segments_to_answer_map,
)

logger = logging.getLogger("toppergrade.services.question_mapping")


def map_ocr_to_questions(
    ocr_text: str,
    question_numbers: list[int],
    raw_lines: Optional[list[dict[str, Any]]] = None,
) -> dict[int, str]:
    """Split OCR text into per-question student answer strings."""
    class _Q:
        def __init__(self, n: int):
            self.question_number = n

    questions = [_Q(n) for n in question_numbers]
    result = segment_answers(ocr_text, questions, raw_lines=raw_lines)
    return segments_to_answer_map(result.segments, question_numbers)


def map_ocr_to_exam_questions(
    ocr_text: str,
    questions: list[ExamQuestion],
    raw_lines: Optional[list[dict[str, Any]]] = None,
) -> dict[int, str]:
    """Convenience wrapper using ExamQuestion rows from the answer key."""
    sorted_qs = sorted(questions, key=lambda q: q.question_number)
    q_numbers = [q.question_number for q in sorted_qs]
    result = segment_answers(ocr_text, sorted_qs, raw_lines=raw_lines)
    mapped = segments_to_answer_map(result.segments, q_numbers)

    found = sum(1 for v in mapped.values() if v.strip())
    logger.info(
        "map_ocr_to_exam_questions: %d questions, %d answers mapped, ocr_chars=%d",
        len(q_numbers), found, len(ocr_text or ""),
    )
    return mapped
