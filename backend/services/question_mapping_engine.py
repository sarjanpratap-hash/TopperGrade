"""
services/question_mapping_engine.py

Dedicated Question Mapping Engine — sits between OCR extraction and AI grading.

Segments OCR output into answer blocks, matches blocks to exam questions using
numbering, layout position, keyword overlap, and semantic token similarity.
Computes a composite mapping confidence (0–100%) and flags low-confidence pairs
for teacher review before automatic grading.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from models.exam import ExamQuestion
from services.exam_readiness_service import effective_question_text

logger = logging.getLogger("toppergrade.services.question_mapping_engine")

# Minimum composite confidence (0.0–1.0) to auto-grade without teacher review.
MAPPING_AUTO_GRADE_MIN = 0.80

_OCR_DIGIT_MAP = str.maketrans({
    "l": "1", "L": "1", "|": "1", "I": "1",
    "O": "0", "o": "0",
    "S": "5", "s": "5",
    "B": "8",
    "y": "4", "Y": "4",
})

_ROMAN_VALUES: dict[str, int] = {
    "i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5,
    "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10,
}

# Pattern indices used by _detect_marker for sub-part vs question-number markers.
_SUBPART_ALPHA_PATTERN_IDX = {5, 6}
_ROMAN_SUBPART_PATTERN_IDX = {7}

_MARKER_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^(?:Ans|Answer)\.?\s*([lLI|oO0-9yY]{1,2})\s*[:\-.)]?\s*(.*)$", re.IGNORECASE),
    re.compile(r"^(?:Question|Ques)\.?\s*([lLI|0-9yY]{1,2})\s*[:\-.)]?\s*(.*)$", re.IGNORECASE),
    re.compile(r"^Q\.?\s*([lLI|0-9yY]{1,2})\s*[:\-.)]?\s*(.*)$", re.IGNORECASE),
    re.compile(r"^([0-9]{1,2})\s*[.)]\s+(.*)$"),
    re.compile(r"^([0-9]{1,2})\s*:\s+(.*)$"),
    re.compile(r"^\(([a-zA-Z])\)\s*(.*)$"),
    re.compile(r"^([a-zA-Z])\)\s+(.*)$"),
    re.compile(r"^\(([ivxIVX]+)\)\s*(.*)$"),
]

_NOISE_LINE_RES: list[re.Pattern[str]] = [
    re.compile(r"^\s*page\s+\d+\s*(?:of\s+\d+)?\s*$", re.IGNORECASE),
    re.compile(r"^\s*\d+\s*/\s*\d+\s*$"),
    re.compile(r"^\s*(?:answer\s+sheet|exam(?:ination)?|roll\s*no|name\s*:|class\s*:|section\s*:)\b", re.IGNORECASE),
    re.compile(r"^\s*(?:student\s+name|subject|date\s*:)\b", re.IGNORECASE),
    re.compile(r"^\s*topper\s*grade\s*$", re.IGNORECASE),
]

_STOPWORDS = frozenset({
    "the", "a", "an", "is", "are", "was", "were", "of", "in", "on", "at", "to", "for",
    "and", "or", "with", "by", "from", "as", "that", "this", "it", "be", "has", "have",
})


@dataclass
class OcrLine:
    text: str
    page: int
    confidence: float
    y_pos: Optional[float] = None
    x_pos: Optional[float] = None
    line_index: int = 0


@dataclass
class AnswerBlock:
    block_id: str
    text: str
    page: int
    line_indices: list[int] = field(default_factory=list)
    y_start: Optional[float] = None
    y_end: Optional[float] = None
    detected_label: Optional[str] = None
    detected_q_number: Optional[int] = None
    ocr_confidence: float = 0.0
    source: str = "marker"  # marker | layout | sequential


@dataclass
class MappingSignals:
    numbering: float = 0.0
    position: float = 0.0
    keyword: float = 0.0
    semantic: float = 0.0

    @property
    def composite(self) -> float:
        score = (
            0.40 * self.numbering
            + 0.20 * self.position
            + 0.20 * self.keyword
            + 0.20 * self.semantic
        )
        # Exact question-number markers are a strong signal for auto-grading.
        if self.numbering >= 1.0:
            score = max(score, 0.82)
        return round(score, 4)


@dataclass
class QuestionMapping:
    question_number: int
    question_text: str
    answer_block_id: Optional[str]
    answer_text: str
    confidence: float
    confidence_pct: int
    signals: MappingSignals
    needs_review: bool
    mapping_method: str
    page: int = 1


@dataclass
class MappingEngineResult:
    mappings: list[QuestionMapping] = field(default_factory=list)
    blocks: list[AnswerBlock] = field(default_factory=list)
    unanswered: list[int] = field(default_factory=list)
    global_confidence: float = 0.0
    marker_count: int = 0
    sequential_fallback: bool = False
    audit_log: list[str] = field(default_factory=list)
    structured_questions: list[dict[str, Any]] = field(default_factory=list)


def _parse_ocr_digit(raw: str) -> Optional[int]:
    cleaned = (raw or "").strip().translate(_OCR_DIGIT_MAP)
    cleaned = re.sub(r"[^0-9]", "", cleaned)
    if not cleaned:
        return None
    num = int(cleaned)
    return num if 1 <= num <= 50 else None


def _parse_roman_subpart(raw: str) -> Optional[str]:
    key = (raw or "").strip().lower()
    if key in _ROMAN_VALUES:
        return f"({key})"
    return None


def _is_noise_line(text: str) -> bool:
    stripped = (text or "").strip()
    if not stripped or len(stripped) <= 1:
        return True
    for pat in _NOISE_LINE_RES:
        if pat.match(stripped):
            return True
    if re.fullmatch(r"\d{1,2}", stripped):
        return True
    return False


def _detect_marker(text: str) -> Optional[tuple[Optional[int], str, str]]:
    """Return (question_number|None, label, remainder)."""
    stripped = (text or "").strip()
    if not stripped:
        return None

    for idx, pat in enumerate(_MARKER_PATTERNS):
        m = pat.match(stripped)
        if not m:
            continue
        label_raw = m.group(1)
        remainder = (m.group(2) or "").strip()
        remainder = re.sub(r"^[\s.:)\-]+", "", remainder).strip()

        if idx in _SUBPART_ALPHA_PATTERN_IDX:
            return None, f"({label_raw.lower()})", remainder

        if idx in _ROMAN_SUBPART_PATTERN_IDX:
            roman = _parse_roman_subpart(label_raw)
            return None, roman or f"({label_raw.lower()})", remainder

        q_num = _parse_ocr_digit(label_raw)
        if q_num is not None:
            return q_num, f"Q{q_num}", remainder

    return None


def _tokenize(text: str) -> set[str]:
    tokens = re.findall(r"[a-zA-Z0-9]{3,}", (text or "").lower())
    return {t for t in tokens if t not in _STOPWORDS}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return round(inter / union, 4) if union else 0.0


def _lines_from_raw(raw_lines: list[dict[str, Any]]) -> list[OcrLine]:
    parsed: list[OcrLine] = []
    for idx, row in enumerate(raw_lines):
        text = (row.get("text") or "").strip()
        if not text:
            continue
        parsed.append(OcrLine(
            text=text,
            page=int(row.get("page") or 1),
            confidence=float(row.get("confidence") or 0),
            y_pos=row.get("y_pos"),
            x_pos=row.get("x_pos"),
            line_index=idx,
        ))
    parsed.sort(key=lambda ln: (ln.page, ln.y_pos if ln.y_pos is not None else 0, ln.x_pos if ln.x_pos is not None else 0))
    return parsed


def _avg_confidence(lines: list[OcrLine]) -> float:
    if not lines:
        return 0.0
    return round(sum(ln.confidence for ln in lines) / len(lines), 4)


def _merge_lines_text(lines: list[OcrLine]) -> str:
    return " ".join(ln.text.strip() for ln in lines if ln.text.strip()).strip()


def _question_keywords(q: ExamQuestion) -> set[str]:
    tokens: set[str] = set()
    for src in (q.keywords, q.correct_answer, effective_question_text(q)):
        if not src:
            continue
        raw = src
        if isinstance(src, str) and src.strip().startswith("["):
            try:
                import json
                parsed = json.loads(src)
                if isinstance(parsed, list):
                    raw = " ".join(str(x) for x in parsed)
            except Exception:
                pass
        tokens |= _tokenize(str(raw))
    return tokens


def build_structured_questions(exam_questions: list[ExamQuestion]) -> list[dict[str, Any]]:
    """Parse exam answer-key questions into structured mapping targets."""
    sorted_qs = sorted(exam_questions, key=lambda q: q.question_number)
    out: list[dict[str, Any]] = []
    for q in sorted_qs:
        q_text = effective_question_text(q)
        out.append({
            "question_number": q.question_number,
            "question_text": q_text,
            "correct_answer": (q.correct_answer or "").strip(),
            "max_marks": float(q.max_marks or 0),
            "keywords": list(_question_keywords(q)),
            "topic": (q.topic or "").strip() or None,
            "chapter": (q.chapter or "").strip() or None,
        })
    return out


def extract_answer_blocks(
    lines: list[OcrLine],
    audit: list[str],
) -> tuple[list[AnswerBlock], int, bool]:
    """Segment OCR lines into answer blocks using markers and layout."""
    blocks: list[AnswerBlock] = []
    marker_count = 0
    current_lines: list[OcrLine] = []
    current_q: Optional[int] = None
    current_label: Optional[str] = None

    def _flush(source: str) -> None:
        nonlocal current_lines, current_q, current_label
        if not current_lines:
            return
        body = _merge_lines_text(current_lines)
        if not body:
            current_lines = []
            return
        block_id = f"block_{len(blocks)}"
        blocks.append(AnswerBlock(
            block_id=block_id,
            text=body,
            page=current_lines[0].page,
            line_indices=[ln.line_index for ln in current_lines],
            y_start=current_lines[0].y_pos,
            y_end=current_lines[-1].y_pos,
            detected_label=current_label,
            detected_q_number=current_q,
            ocr_confidence=_avg_confidence(current_lines),
            source=source,
        ))
        audit.append(
            f"BLOCK {block_id}: q={current_q} label={current_label!r} "
            f"chars={len(body)} ocr_conf={_avg_confidence(current_lines):.2f}"
        )
        current_lines = []
        current_q = None
        current_label = None

    for ln in lines:
        if _is_noise_line(ln.text):
            continue
        marker = _detect_marker(ln.text)
        if marker:
            q_num, label, remainder = marker
            if current_lines:
                _flush("marker")
            if q_num is not None:
                marker_count += 1
                current_q = q_num
            current_label = label
            if remainder:
                current_lines.append(OcrLine(
                    text=remainder, page=ln.page, confidence=ln.confidence,
                    y_pos=ln.y_pos, x_pos=ln.x_pos, line_index=ln.line_index,
                ))
            continue
        current_lines.append(ln)

    if current_lines:
        _flush("marker" if marker_count else "layout")

    sequential = False
    content = [ln for ln in lines if not _is_noise_line(ln.text)]
    needs_sequential = (
        marker_count == 0
        and len(content) > 1
        and (not blocks or len(blocks) == 1)
    )
    if needs_sequential and content:
        sequential = True
        blocks = []
        audit.append("FALLBACK: no markers — layout/sequential block split")
        chunk_lists: list[list[OcrLine]] = []
        chunk: list[OcrLine] = []
        for ln in content:
            if chunk and ln.y_pos is not None and chunk[-1].y_pos is not None:
                gap = ln.y_pos - chunk[-1].y_pos
                if gap > 0.06 and ln.page == chunk[-1].page:
                    chunk_lists.append(chunk)
                    chunk = [ln]
                    continue
            chunk.append(ln)
        if chunk:
            chunk_lists.append(chunk)
        if len(chunk_lists) == 1 and len(content) > 1:
            chunk_lists = [[ln] for ln in content]
        for cl in chunk_lists:
            body = _merge_lines_text(cl)
            if not body:
                continue
            block_id = f"block_{len(blocks)}"
            blocks.append(AnswerBlock(
                block_id=block_id,
                text=body,
                page=cl[0].page,
                line_indices=[ln.line_index for ln in cl],
                y_start=cl[0].y_pos,
                y_end=cl[-1].y_pos,
                ocr_confidence=_avg_confidence(cl),
                source="sequential",
            ))
            audit.append(f"BLOCK {block_id}: sequential chars={len(body)}")

    return blocks, marker_count, sequential


def _position_score(block_idx: int, q_idx: int, n_blocks: int, n_qs: int) -> float:
    if n_blocks <= 1 or n_qs <= 1:
        return 0.5
    b_frac = block_idx / max(n_blocks - 1, 1)
    q_frac = q_idx / max(n_qs - 1, 1)
    return round(max(0.0, 1.0 - abs(b_frac - q_frac) * 1.5), 4)


def _score_block_for_question(
    block: AnswerBlock,
    question: ExamQuestion,
    block_idx: int,
    q_idx: int,
    n_blocks: int,
    n_qs: int,
) -> MappingSignals:
    q_num = question.question_number
    q_text = effective_question_text(question)
    answer_tokens = _tokenize(block.text)
    q_tokens = _tokenize(q_text)
    kw_tokens = _question_keywords(question)

    numbering = 0.0
    if block.detected_q_number is not None:
        if block.detected_q_number == q_num:
            numbering = 1.0
        elif abs(block.detected_q_number - q_num) == 1:
            numbering = 0.35
    elif block.source == "sequential" and block_idx == q_idx:
        numbering = 0.45
    elif block.source == "layout" and block_idx == q_idx:
        numbering = 0.35

    position = _position_score(block_idx, q_idx, n_blocks, n_qs)
    keyword = _jaccard(answer_tokens, kw_tokens)
    semantic = _jaccard(answer_tokens, q_tokens)

    return MappingSignals(numbering=numbering, position=position, keyword=keyword, semantic=semantic)


def _assign_blocks_to_questions(
    blocks: list[AnswerBlock],
    exam_questions: list[ExamQuestion],
    audit: list[str],
) -> dict[int, tuple[AnswerBlock, MappingSignals, str]]:
    """Greedy best-match assignment of blocks to questions."""
    sorted_qs = sorted(exam_questions, key=lambda q: q.question_number)
    n_blocks = len(blocks)
    n_qs = len(sorted_qs)

    candidates: list[tuple[float, int, int, MappingSignals]] = []
    for q_idx, q in enumerate(sorted_qs):
        for b_idx, block in enumerate(blocks):
            signals = _score_block_for_question(block, q, b_idx, q_idx, n_blocks, n_qs)
            ocr_factor = 0.7 + 0.3 * min(1.0, block.ocr_confidence)
            score = round(signals.composite * ocr_factor, 4)
            candidates.append((score, q_idx, b_idx, signals))

    candidates.sort(key=lambda x: x[0], reverse=True)
    assigned_q: set[int] = set()
    assigned_b: set[int] = set()
    result: dict[int, tuple[AnswerBlock, MappingSignals, str]] = {}

    for score, q_idx, b_idx, signals in candidates:
        if q_idx in assigned_q or b_idx in assigned_b:
            continue
        q = sorted_qs[q_idx]
        block = blocks[b_idx]
        method = "numbering" if signals.numbering >= 0.9 else (
            "position" if signals.position >= 0.7 else "similarity"
        )
        result[q.question_number] = (block, signals, method)
        assigned_q.add(q_idx)
        assigned_b.add(b_idx)
        audit.append(
            f"MATCH Q{q.question_number} <- {block.block_id} score={score:.2f} "
            f"method={method} num={signals.numbering:.2f} pos={signals.position:.2f} "
            f"kw={signals.keyword:.2f} sem={signals.semantic:.2f}"
        )

    return result


def run_question_mapping_engine(
    ocr_text: str,
    exam_questions: list[ExamQuestion],
    raw_lines: Optional[list[dict[str, Any]]] = None,
) -> MappingEngineResult:
    """
    Main entry: OCR text + exam questions → mapped answers with confidence scores.
    """
    audit: list[str] = []
    sorted_qs = sorted(exam_questions, key=lambda q: q.question_number)
    q_numbers = [q.question_number for q in sorted_qs]
    structured = build_structured_questions(sorted_qs)

    if raw_lines:
        lines = _lines_from_raw(raw_lines)
    else:
        lines = [
            OcrLine(text=ln, page=1, confidence=0.55, line_index=i)
            for i, ln in enumerate((ocr_text or "").splitlines())
            if ln.strip()
        ]

    audit.append(
        f"START mapping: ocr_chars={len(ocr_text or '')} lines={len(lines)} "
        f"questions={len(q_numbers)}"
    )

    if not lines and not (ocr_text or "").strip():
        audit.append("ABORT: empty OCR input")
        return MappingEngineResult(
            unanswered=list(q_numbers),
            global_confidence=0.0,
            audit_log=audit,
            structured_questions=structured,
        )

    blocks, marker_count, sequential = extract_answer_blocks(lines, audit)
    assignments = _assign_blocks_to_questions(blocks, sorted_qs, audit)

    mappings: list[QuestionMapping] = []
    for q in sorted_qs:
        if q.question_number in assignments:
            block, signals, method = assignments[q.question_number]
            conf = round(signals.composite * (0.7 + 0.3 * min(1.0, block.ocr_confidence)), 4)
            if sequential:
                conf = round(conf * 0.85, 4)
            conf = min(1.0, conf)
            needs_review = conf < MAPPING_AUTO_GRADE_MIN
            mappings.append(QuestionMapping(
                question_number=q.question_number,
                question_text=effective_question_text(q),
                answer_block_id=block.block_id,
                answer_text=block.text,
                confidence=conf,
                confidence_pct=int(round(conf * 100)),
                signals=signals,
                needs_review=needs_review,
                mapping_method=method,
                page=block.page,
            ))
            audit.append(
                f"Q{q.question_number}: conf={conf:.0%} review={needs_review} "
                f"text={block.text[:80]!r}"
            )
        else:
            mappings.append(QuestionMapping(
                question_number=q.question_number,
                question_text=effective_question_text(q),
                answer_block_id=None,
                answer_text="",
                confidence=0.0,
                confidence_pct=0,
                signals=MappingSignals(),
                needs_review=True,
                mapping_method="unmapped",
                page=1,
            ))
            audit.append(f"Q{q.question_number}: UNMAPPED — no answer block assigned")

    unanswered = [m.question_number for m in mappings if not m.answer_text.strip()]
    mapped_with_text = [m for m in mappings if m.answer_text.strip()]
    global_conf = (
        round(sum(m.confidence for m in mapped_with_text) / len(mapped_with_text), 4)
        if mapped_with_text else 0.0
    )

    audit.append(
        f"DONE: mapped={len(mapped_with_text)} unanswered={unanswered} "
        f"global_conf={global_conf:.0%} markers={marker_count} sequential={sequential}"
    )

    for line in audit:
        logger.info("question_mapping_engine: %s", line)

    return MappingEngineResult(
        mappings=mappings,
        blocks=blocks,
        unanswered=unanswered,
        global_confidence=global_conf,
        marker_count=marker_count,
        sequential_fallback=sequential,
        audit_log=audit,
        structured_questions=structured,
    )


def mappings_to_segments(result: MappingEngineResult) -> list[dict[str, Any]]:
    """Serialise mappings for grading + storage (backward compatible)."""
    return [
        {
            "question_number": m.question_number,
            "answer_text": m.answer_text,
            "page": m.page,
            "confidence": m.confidence,
            "confidence_pct": m.confidence_pct,
            "answer_block_id": m.answer_block_id,
            "needs_review": m.needs_review,
            "mapping_method": m.mapping_method,
            "signals": {
                "numbering": m.signals.numbering,
                "position": m.signals.position,
                "keyword": m.signals.keyword,
                "semantic": m.signals.semantic,
            },
        }
        for m in result.mappings
        if m.answer_text.strip()
    ]


def mapping_audit_payload(result: MappingEngineResult) -> dict[str, Any]:
    """Full audit payload stored alongside OCR text."""
    return {
        "blocks": [
            {
                "block_id": b.block_id,
                "text": b.text,
                "page": b.page,
                "detected_label": b.detected_label,
                "detected_q_number": b.detected_q_number,
                "ocr_confidence": b.ocr_confidence,
                "source": b.source,
                "line_indices": b.line_indices,
            }
            for b in result.blocks
        ],
        "mappings": [
            {
                "question_number": m.question_number,
                "answer_block_id": m.answer_block_id,
                "answer_text": m.answer_text,
                "confidence": m.confidence,
                "confidence_pct": m.confidence_pct,
                "needs_review": m.needs_review,
                "mapping_method": m.mapping_method,
                "signals": {
                    "numbering": m.signals.numbering,
                    "position": m.signals.position,
                    "keyword": m.signals.keyword,
                    "semantic": m.signals.semantic,
                },
            }
            for m in result.mappings
        ],
        "global_confidence": result.global_confidence,
        "global_confidence_pct": int(round(result.global_confidence * 100)),
        "unanswered": result.unanswered,
        "sequential_fallback": result.sequential_fallback,
        "marker_count": result.marker_count,
        "structured_questions": result.structured_questions,
        "audit_log": result.audit_log,
    }


def apply_manual_mappings(
    engine_result: MappingEngineResult,
    assignments: list[dict[str, Any]],
) -> MappingEngineResult:
    """
    Apply teacher manual reassignments.

    Each assignment: { question_number, block_id? , answer_text? }
  Teacher override sets confidence to 1.0 (manual).
    """
    block_by_id = {b.block_id: b for b in engine_result.blocks}
    assign_by_q = {int(a["question_number"]): a for a in assignments}
    audit = list(engine_result.audit_log)
    audit.append("MANUAL OVERRIDE applied")

    new_mappings: list[QuestionMapping] = []
    for m in engine_result.mappings:
        override = assign_by_q.get(m.question_number)
        if not override:
            new_mappings.append(m)
            continue

        block_id = override.get("block_id") or override.get("answer_block_id")
        text = (override.get("answer_text") or "").strip()
        if block_id and block_id in block_by_id:
            block = block_by_id[block_id]
            text = text or block.text
        if not text:
            new_mappings.append(QuestionMapping(
                question_number=m.question_number,
                question_text=m.question_text,
                answer_block_id=block_id,
                answer_text="",
                confidence=0.0,
                confidence_pct=0,
                signals=MappingSignals(),
                needs_review=True,
                mapping_method="manual_empty",
                page=m.page,
            ))
            continue

        signals = MappingSignals(numbering=1.0, position=1.0, keyword=0.5, semantic=0.5)
        new_mappings.append(QuestionMapping(
            question_number=m.question_number,
            question_text=m.question_text,
            answer_block_id=block_id,
            answer_text=text,
            confidence=1.0,
            confidence_pct=100,
            signals=signals,
            needs_review=False,
            mapping_method="manual",
            page=block_by_id[block_id].page if block_id and block_id in block_by_id else m.page,
        ))
        audit.append(f"MANUAL Q{m.question_number} <- {block_id or 'text'} len={len(text)}")

    mapped = [m for m in new_mappings if m.answer_text.strip()]
    global_conf = (
        round(sum(m.confidence for m in mapped) / len(mapped), 4) if mapped else 0.0
    )
    unanswered = [m.question_number for m in new_mappings if not m.answer_text.strip()]

    return MappingEngineResult(
        mappings=new_mappings,
        blocks=engine_result.blocks,
        unanswered=unanswered,
        global_confidence=global_conf,
        marker_count=engine_result.marker_count,
        sequential_fallback=engine_result.sequential_fallback,
        audit_log=audit,
        structured_questions=engine_result.structured_questions,
    )
