"""
services/answer_segmentation_service.py

Intelligent answer segmentation between OCR and AI grading.

Delegates to question_mapping_engine for block extraction, multi-signal
matching, and composite confidence scoring.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

from models.exam import ExamQuestion
from services.question_mapping_engine import run_question_mapping_engine

logger = logging.getLogger("toppergrade.services.answer_segmentation")

@dataclass
class SegmentedAnswer:
    question_number: int
    answer_text:     str
    page:            int
    confidence:      float  # 0.0–1.0 mapping confidence
    confidence_pct:  int = 0
    answer_block_id: Optional[str] = None
    needs_review:    bool = False
    mapping_method:  str = ""
    signals:         Optional[dict[str, float]] = None


@dataclass
class SegmentationResult:
    segments:            list[SegmentedAnswer] = field(default_factory=list)
    unanswered:          list[int] = field(default_factory=list)
    mapping_confidence:  float = 0.0
    marker_count:        int = 0
    sequential_fallback: bool = False
    mapping_audit:       Optional[dict[str, Any]] = None
    engine_blocks:       list[dict[str, Any]] = field(default_factory=list)


def segment_answers(
    ocr_text: str,
    exam_questions: list[ExamQuestion],
    raw_lines: Optional[list[dict[str, Any]]] = None,
) -> SegmentationResult:
    """
    Segment OCR output into per-question student answers via Question Mapping Engine.
    """
    engine_result = run_question_mapping_engine(ocr_text, exam_questions, raw_lines=raw_lines)

    from services.question_mapping_engine import mapping_audit_payload

    segments: list[SegmentedAnswer] = []
    for m in engine_result.mappings:
        if not m.answer_text.strip():
            continue
        segments.append(SegmentedAnswer(
            question_number=m.question_number,
            answer_text=m.answer_text,
            page=m.page,
            confidence=m.confidence,
            confidence_pct=m.confidence_pct,
            answer_block_id=m.answer_block_id,
            needs_review=m.needs_review,
            mapping_method=m.mapping_method,
            signals={
                "numbering": m.signals.numbering,
                "position": m.signals.position,
                "keyword": m.signals.keyword,
                "semantic": m.signals.semantic,
            },
        ))

    return SegmentationResult(
        segments=segments,
        unanswered=engine_result.unanswered,
        mapping_confidence=engine_result.global_confidence,
        marker_count=engine_result.marker_count,
        sequential_fallback=engine_result.sequential_fallback,
        mapping_audit=mapping_audit_payload(engine_result),
        engine_blocks=mapping_audit_payload(engine_result).get("blocks", []),
    )


def segments_to_dicts(segments: list[SegmentedAnswer]) -> list[dict[str, Any]]:
    """Serialise segments for JSON storage."""
    return [
        {
            "question_number": s.question_number,
            "answer_text":     s.answer_text,
            "page":            s.page,
            "confidence":      round(s.confidence, 4),
            "confidence_pct":  s.confidence_pct or int(round(s.confidence * 100)),
            "answer_block_id": s.answer_block_id,
            "needs_review":    s.needs_review,
            "mapping_method":  s.mapping_method,
            "signals":         s.signals,
        }
        for s in segments
    ]


def segments_to_answer_map(segments: list[SegmentedAnswer], question_numbers: list[int]) -> dict[int, str]:
    """Convert segments to {question_number: answer_text} for grading."""
    by_q = {s.question_number: s.answer_text for s in segments}
    return {q: by_q.get(q, "") for q in question_numbers}
