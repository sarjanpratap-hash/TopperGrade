"""Tests for the Question Mapping Engine."""

from __future__ import annotations

from types import SimpleNamespace

from services.question_mapping_engine import (
    MAPPING_AUTO_GRADE_MIN,
    apply_manual_mappings,
    extract_answer_blocks,
    run_question_mapping_engine,
    OcrLine,
)


def _q(num: int, text: str = "", answer: str = "expected", keywords: str = "") -> SimpleNamespace:
    return SimpleNamespace(
        question_number=num,
        question_text=text or f"Question {num} about photosynthesis and plants",
        correct_answer=answer,
        max_marks=5.0,
        keywords=keywords or f"keyword{num},topic{num}",
        topic=f"topic{num}",
        chapter="ch1",
        notes="",
    )


def _lines_from_text(text: str) -> list[dict]:
    rows = []
    for i, ln in enumerate(text.splitlines()):
        if not ln.strip():
            continue
        rows.append({
            "text": ln.strip(),
            "page": 1,
            "confidence": 0.92,
            "y_pos": i * 0.05,
            "x_pos": 0.1,
        })
    return rows


class TestPerfectNumbering:
    def test_marker_based_mapping_high_confidence(self):
        ocr = """
Ans 1. Photosynthesis converts light energy into glucose.
Ans 2. Mitochondria produce ATP through cellular respiration.
"""
        questions = [_q(1), _q(2)]
        result = run_question_mapping_engine(ocr, questions, raw_lines=_lines_from_text(ocr))
        assert len(result.mappings) == 2
        assert result.mappings[0].answer_text
        assert "photosynthesis" in result.mappings[0].answer_text.lower()
        assert result.mappings[0].confidence >= MAPPING_AUTO_GRADE_MIN
        assert result.marker_count >= 2


class TestMissingNumbering:
    def test_sequential_fallback_flags_review_or_lower_confidence(self):
        ocr = """
Photosynthesis is the process plants use to make food.
Mitochondria are the powerhouse of the cell.
"""
        questions = [_q(1), _q(2)]
        result = run_question_mapping_engine(ocr, questions, raw_lines=_lines_from_text(ocr))
        assert result.sequential_fallback
        assert len(result.blocks) >= 1
        mapped = [m for m in result.mappings if m.answer_text.strip()]
        assert len(mapped) >= 1


class TestOcrErrors:
    def test_ocr_digit_confusion_still_maps(self):
        ocr = "Ans L. The process of photosynthesis in green plants."
        questions = [_q(1)]
        result = run_question_mapping_engine(ocr, questions, raw_lines=_lines_from_text(ocr))
        assert result.mappings[0].answer_text
        assert result.marker_count >= 1


class TestMultiPage:
    def test_blocks_preserve_page_numbers(self):
        raw = [
            {"text": "Ans 1. Page one answer about algebra.", "page": 1, "confidence": 0.9, "y_pos": 0.1, "x_pos": 0.1},
            {"text": "Ans 2. Page two answer about geometry.", "page": 2, "confidence": 0.88, "y_pos": 0.2, "x_pos": 0.1},
        ]
        questions = [_q(1), _q(2)]
        result = run_question_mapping_engine("", questions, raw_lines=raw)
        pages = {m.question_number: m.page for m in result.mappings if m.answer_text}
        assert pages.get(1) == 1
        assert pages.get(2) == 2


class TestMixedFormats:
    def test_subpart_markers_create_blocks(self):
        audit: list[str] = []
        lines = [
            OcrLine("(a) Define velocity.", 1, 0.9, 0.1, 0.1, 0),
            OcrLine("(b) Define acceleration.", 1, 0.9, 0.2, 0.1, 1),
        ]
        blocks, markers, seq = extract_answer_blocks(lines, audit)
        assert len(blocks) >= 1
        assert any("velocity" in b.text for b in blocks)


class TestLowConfidence:
    def test_unmapped_questions_need_review(self):
        ocr = "Ans 1. Only one answer present."
        questions = [_q(1), _q(2), _q(3)]
        result = run_question_mapping_engine(ocr, questions, raw_lines=_lines_from_text(ocr))
        unmapped = [m for m in result.mappings if not m.answer_text.strip()]
        assert len(unmapped) >= 2
        assert all(m.needs_review for m in unmapped)

    def test_manual_override_sets_full_confidence(self):
        ocr = "Ans 1. Partial."
        questions = [_q(1), _q(2)]
        initial = run_question_mapping_engine(ocr, questions, raw_lines=_lines_from_text(ocr))
        updated = apply_manual_mappings(initial, [
            {"question_number": 2, "answer_text": "Teacher pasted the correct answer for Q2."},
        ])
        q2 = next(m for m in updated.mappings if m.question_number == 2)
        assert q2.confidence == 1.0
        assert q2.needs_review is False
        assert "Teacher pasted" in q2.answer_text


class TestEmptySubmission:
    def test_empty_ocr_yields_zero_confidence(self):
        questions = [_q(1)]
        result = run_question_mapping_engine("", questions, raw_lines=[])
        assert result.global_confidence == 0.0
        assert result.unanswered == [1]
