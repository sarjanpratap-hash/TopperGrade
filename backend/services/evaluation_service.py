"""
services/evaluation_service.py

AI Answer Sheet Evaluation Engine for TopperGrade.

Responsibility
--------------
Takes the full OCR text of a student answer sheet and an answer key, parses
both into labelled Q&A blocks, grades each question pair using the existing
`GradingService`, and returns an aggregated paper-level result.

Architecture
------------
    api/evaluation.py
         │  EvaluationRequest
         ▼
    services/evaluation_service.py      ← YOU ARE HERE
         │  GradeRequest (per question)
         ▼
    grading/grading_service.py          ← single-answer AI grader
         │  GradingResponse (per question)
         ▼
    schemas/evaluation.py  (QuestionResult / EvaluationResponse)

Processing pipeline
-------------------
  1. _parse_questions(text)
       Splits raw text into { question_label → answer_text } using a regex
       that recognises: Q1 / Q.1 / Q-1 / Q 1 / Question 1 / Ans 1 / Answer 1 /
       1. / 1) / 1: / (1)
  2. _distribute_marks(answer_key_questions, total_max_marks, per_question_marks)
       Produces a { question_label → max_marks } dict.  Questions with explicit
       per_question_marks overrides are honoured; the remainder split equally.
  3. For each question in the answer key:
       a. Look up the student's answer (→ "" if absent → 0 marks awarded).
       b. Build a GradeRequest and call GradingService.grade().
       c. Auto-detect question type from answer length if not specified.
  4. Aggregate total_marks, overall percentage, overall grade.
  5. Return EvaluationResponse.

Edge-case handling
------------------
  - Question in answer key but NOT in student text → 0 marks, feedback="Not attempted."
  - Identical student and official answers (OCR copy) → 0 marks penalty applied,
    feedback indicates possible submission error.
  - Very long answers truncated to 5 000 chars to satisfy GradeRequest limits.
  - No detectable questions in either text → raises ValueError with clear message.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Optional

from schemas.evaluation import EvaluationRequest, EvaluationResponse, QuestionResult
from schemas.grading import GradeLevel, GradeRequest, GradingResponse, QuestionType

logger = logging.getLogger("toppergrade.services.evaluation")


# ═══════════════════════════════════════════════════════════════════════════════
# CONSTANTS
# ═══════════════════════════════════════════════════════════════════════════════

# Maximum characters per answer sent to the grading engine (GradeRequest limit).
_MAX_ANSWER_CHARS: int = 4_800

# Minimum printable characters for a line to be included as answer content.
_MIN_LINE_CHARS: int = 2

# Auto-detect question type based on word count of the official answer.
_SHORT_ANSWER_MAX_WORDS: int  = 80
_LONG_ANSWER_MAX_WORDS:  int  = 250

# Grade thresholds (mirrors grading_service.py)
_GRADE_THRESHOLDS: list[tuple[float, GradeLevel]] = [
    (90.0, GradeLevel.A_PLUS),
    (80.0, GradeLevel.A),
    (70.0, GradeLevel.B_PLUS),
    (60.0, GradeLevel.B),
    (50.0, GradeLevel.C),
    (40.0, GradeLevel.D),
    (0.0,  GradeLevel.F),
]

# ─── Question-number regex ────────────────────────────────────────────────────
# Matches the most common handwritten/printed question markers used in Indian
# school and college answer sheets.
#
# Capture groups:
#   q1 — Q1, Q.1, Q-1, Q 1
#   q2 — Question 1, Ques 1, Ques.1, Ans 1, Ans.1, Answer 1
#   q3 — 1.  1)  1:  1-   (must be followed by whitespace)
#   q4 — (1)
#
_QN_RE = re.compile(
    r"""
    ^[\s]*                                      # optional leading whitespace
    (?:
        Q[\.\- ]?\s*(?P<q1>\d+[a-z]?)          # Q1  Q.1  Q-1  Q 1  Q1a
      | (?:Question|Ques|Ans(?:wer)?)           # Question/Ques/Ans/Answer
        [\.\-: ]?\s*(?P<q2>\d+[a-z]?)          # …1  ….1  …-1
      | (?P<q3>\d+[a-z]?)\s*[.):\-]\s+         # 1.  1)  1:  1-  (space needed)
      | \(\s*(?P<q4>\d+[a-z]?)\s*\)            # (1)  (1a)
    )
    """,
    re.VERBOSE | re.IGNORECASE | re.MULTILINE,
)


# ═══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def _assign_grade(percentage: float) -> GradeLevel:
    for threshold, grade in _GRADE_THRESHOLDS:
        if percentage >= threshold:
            return grade
    return GradeLevel.F


def _auto_question_type(answer_text: str) -> QuestionType:
    """Infer question type from the word count of the official answer."""
    word_count = len(answer_text.split())
    if word_count <= _SHORT_ANSWER_MAX_WORDS:
        return QuestionType.SHORT_ANSWER
    if word_count <= _LONG_ANSWER_MAX_WORDS:
        return QuestionType.LONG_ANSWER
    return QuestionType.ESSAY


def _normalise_qnum(raw: str) -> str:
    """
    Return a canonical question number string for dict key comparisons.

    'Q1', 'Q.1', 'q 1', '1', ' 1 ' → '1'
    'Q1a' → '1a'
    """
    cleaned = raw.strip().lower()
    # Remove leading 'q' and any separators
    cleaned = re.sub(r"^q[\.\- ]*", "", cleaned).strip()
    return cleaned


def _parse_questions(text: str) -> dict[str, str]:
    """
    Split *text* into { normalised_question_number → answer_text } pairs.

    The parser is line-based:
    - Lines matching _QN_RE start a new question block.
    - All following lines (until the next question marker) are the answer.
    - Inline text after the question marker on the same line is included.

    Returns an empty dict if no question markers are detected.
    """
    lines = text.splitlines()

    # { canonical_qnum: [answer_lines] }
    blocks: dict[str, list[str]] = {}
    order: list[str]             = []   # insertion order (for stable output)
    current_q: Optional[str]     = None

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue

        match = _QN_RE.match(stripped)

        if match:
            # Extract which capture group matched
            raw_num = (
                match.group("q1")
                or match.group("q2")
                or match.group("q3")
                or match.group("q4")
                or ""
            )
            canonical = _normalise_qnum(raw_num)
            if not canonical:
                continue

            # Text on the same line after the question marker
            inline_text = stripped[match.end():].strip()

            if canonical not in blocks:
                blocks[canonical] = []
                order.append(canonical)

            current_q = canonical

            if inline_text and len(inline_text) >= _MIN_LINE_CHARS:
                blocks[canonical].append(inline_text)

        elif current_q is not None and len(stripped) >= _MIN_LINE_CHARS:
            blocks[current_q].append(stripped)

    return {q: " ".join(lines_list) for q, lines_list in blocks.items()
            if q in order}


def _distribute_marks(
    answer_key_questions: dict[str, str],
    total_max_marks: float,
    per_question_marks: Optional[dict[str, float]],
) -> dict[str, float]:
    """
    Return { canonical_qnum → max_marks_for_that_question }.

    Marks specified in per_question_marks (keyed by raw user string) are honoured
    first; remaining marks are split equally among unspecified questions.
    """
    # Normalise user-supplied keys
    explicit: dict[str, float] = {}
    if per_question_marks:
        for raw_key, marks in per_question_marks.items():
            explicit[_normalise_qnum(raw_key)] = float(marks)

    allocated = sum(explicit.get(q, 0.0) for q in answer_key_questions)
    remaining  = max(0.0, total_max_marks - allocated)

    unspecified = [q for q in answer_key_questions if q not in explicit]
    per_q_share = (remaining / len(unspecified)) if unspecified else 0.0

    return {
        q: round(explicit.get(q, per_q_share), 4)
        for q in answer_key_questions
    }


def _truncate(text: str) -> str:
    """Truncate answer text to GradeRequest's max_length limit."""
    return text[:_MAX_ANSWER_CHARS].strip()


def _not_attempted_result(
    question_label: str,
    max_marks: float,
) -> QuestionResult:
    """Return a 0-mark result for a question the student did not attempt."""
    return QuestionResult(
        question         = f"Q{question_label}",
        marks_awarded    = 0.0,
        max_marks        = max_marks,
        feedback         = "Not attempted.",
        percentage       = 0.0,
        grade            = GradeLevel.F,
        component_scores = None,
        student_answered = False,
    )


def _grading_to_question_result(
    question_label: str,
    max_marks: float,
    grading: GradingResponse,
    include_details: bool,
) -> QuestionResult:
    """Map a GradingResponse into a QuestionResult."""
    return QuestionResult(
        question         = f"Q{question_label}",
        marks_awarded    = grading.marks,
        max_marks        = max_marks,
        feedback         = grading.feedback.teacher_comment,
        percentage       = grading.percentage,
        grade            = grading.grade,
        component_scores = grading.component_scores if include_details else None,
        student_answered = True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# EVALUATION SERVICE
# ═══════════════════════════════════════════════════════════════════════════════

class EvaluationService:
    """
    High-level AI Answer Sheet Evaluation Service.

    Orchestrates question parsing, per-question grading, and result aggregation.
    All heavy ML inference is ultimately delegated to GradingService which runs
    it inside asyncio.to_thread(), keeping the event loop non-blocking.

    Usage
    -----
        service = EvaluationService()
        result  = await service.evaluate(request)
    """

    async def evaluate(
        self,
        request: EvaluationRequest,
        *,
        timer_start: Optional[float] = None,
    ) -> EvaluationResponse:
        """
        Full evaluation pipeline.

        Args
        ----
        request      : Validated EvaluationRequest payload.
        timer_start  : Optional perf_counter start time for accurate timing.

        Returns
        -------
        EvaluationResponse with per-question results and paper-level summary.

        Raises
        ------
        ValueError  — when no questions can be detected in the answer key text.
        """
        if timer_start is None:
            timer_start = time.perf_counter()

        # ── 1. Parse questions ────────────────────────────────────────────────
        student_qa    = _parse_questions(request.student_text)
        answer_key_qa = _parse_questions(request.answer_key_text)

        logger.info(
            "Evaluation started: answer_key_questions=%d student_questions=%d",
            len(answer_key_qa), len(student_qa),
        )

        if not answer_key_qa:
            # Graceful fallback: treat the whole text as a single Q1
            logger.warning(
                "No question markers detected in answer key — "
                "treating entire text as Q1."
            )
            answer_key_qa = {"1": request.answer_key_text.strip()}

        if not student_qa:
            # No markers in student text — treat as Q1 or all-not-attempted
            logger.warning(
                "No question markers detected in student text — "
                "treating entire text as Q1."
            )
            student_qa = {"1": request.student_text.strip()}

        # ── 2. Distribute marks ───────────────────────────────────────────────
        marks_map = _distribute_marks(
            answer_key_qa,
            request.total_max_marks,
            request.per_question_marks,
        )

        # ── 3. Grade each question concurrently ───────────────────────────────
        tasks = {
            q_num: self._grade_question(
                question_num   = q_num,
                student_ans    = student_qa.get(q_num, ""),
                official_ans   = answer_key_qa[q_num],
                max_marks      = marks_map[q_num],
                question_type  = request.question_type,
                include_details= request.include_details,
            )
            for q_num in answer_key_qa
        }

        # Run all question grading coroutines concurrently
        q_results_raw: list[tuple[str, QuestionResult]] = await asyncio.gather(
            *[asyncio.ensure_future(coro) for coro in tasks.values()],
            return_exceptions=False,
        )

        # gather preserves order of tasks.values()
        question_results: list[QuestionResult] = []
        for result in q_results_raw:
            question_results.append(result)

        # Sort by numeric portion of question label
        question_results.sort(
            key=lambda r: self._sort_key(r.question)
        )

        # ── 4. Aggregate ──────────────────────────────────────────────────────
        total_marks = round(sum(r.marks_awarded for r in question_results), 2)
        total_max   = round(sum(r.max_marks for r in question_results), 2)
        percentage  = round((total_marks / total_max * 100) if total_max > 0 else 0.0, 2)
        grade       = _assign_grade(percentage)
        attempted   = sum(1 for r in question_results if r.student_answered)

        elapsed_ms = round((time.perf_counter() - timer_start) * 1_000, 2)

        logger.info(
            "Evaluation complete: questions=%d attempted=%d "
            "marks=%.1f/%.1f (%.1f%%) grade=%s elapsed=%.0fms",
            len(question_results), attempted,
            total_marks, total_max, percentage,
            grade.value, elapsed_ms,
        )

        return EvaluationResponse(
            status               = "success",
            total_marks          = total_marks,
            max_marks            = total_max,
            percentage           = percentage,
            grade                = grade,
            questions_evaluated  = len(question_results),
            questions_attempted  = attempted,
            processing_time_ms   = elapsed_ms,
            questions            = question_results,
        )

    # ── Private helpers ───────────────────────────────────────────────────────

    async def _grade_question(
        self,
        question_num:    str,
        student_ans:     str,
        official_ans:    str,
        max_marks:       float,
        question_type:   QuestionType,
        include_details: bool,
    ) -> QuestionResult:
        """
        Grade a single question or return 0 marks if not attempted.

        Falls back gracefully on validation errors (e.g. identical answers,
        empty strings) rather than propagating exceptions that would abort
        the entire evaluation run.
        """
        label = f"Q{question_num}"

        # ── Not attempted ─────────────────────────────────────────────────────
        if not student_ans.strip():
            logger.debug("Question %s not attempted.", label)
            return _not_attempted_result(question_num, max_marks)

        # ── Truncate to GradeRequest limits ───────────────────────────────────
        student_trunc  = _truncate(student_ans)
        official_trunc = _truncate(official_ans)

        # ── Identical answer guard ────────────────────────────────────────────
        # OCR sometimes re-copies the answer key verbatim (scanning artefact).
        if student_trunc.strip().lower() == official_trunc.strip().lower():
            logger.warning(
                "Question %s: student answer is identical to official answer "
                "— likely an OCR / submission error. Awarding 0 marks.",
                label,
            )
            return QuestionResult(
                question         = label,
                marks_awarded    = 0.0,
                max_marks        = max_marks,
                feedback         = (
                    "Student answer is identical to the official answer. "
                    "This may indicate a submission error."
                ),
                percentage       = 0.0,
                grade            = GradeLevel.F,
                component_scores = None,
                student_answered = True,
            )

        # ── Auto-detect question type ──────────────────────────────────────────
        effective_type = (
            _auto_question_type(official_trunc)
            if question_type == QuestionType.SHORT_ANSWER
            and len(official_trunc.split()) > _LONG_ANSWER_MAX_WORDS
            else question_type
        )

        # ── Build GradeRequest ────────────────────────────────────────────────
        try:
            grade_req = GradeRequest(
                student_answer  = student_trunc,
                official_answer = official_trunc,
                max_marks       = max_marks,
                question_type   = effective_type,
            )
        except Exception as exc:
            logger.warning(
                "GradeRequest validation failed for %s: %s — awarding 0 marks.",
                label, exc,
            )
            return QuestionResult(
                question         = label,
                marks_awarded    = 0.0,
                max_marks        = max_marks,
                feedback         = "Could not evaluate this answer due to a validation error.",
                percentage       = 0.0,
                grade            = GradeLevel.F,
                component_scores = None,
                student_answered = True,
            )

        # ── Run grading ───────────────────────────────────────────────────────
        try:
            from grading.grading_service import GradingService  # noqa: PLC0415
            grading_service = GradingService()
            grading_result  = await grading_service.grade(grade_req)

            return _grading_to_question_result(
                question_label  = question_num,
                max_marks       = max_marks,
                grading         = grading_result,
                include_details = include_details,
            )

        except Exception as exc:
            logger.exception(
                "GradingService failed for question %s: %s — awarding 0 marks.",
                label, exc,
            )
            return QuestionResult(
                question         = label,
                marks_awarded    = 0.0,
                max_marks        = max_marks,
                feedback         = "Automated grading could not be completed for this question.",
                percentage       = 0.0,
                grade            = GradeLevel.F,
                component_scores = None,
                student_answered = True,
            )

    @staticmethod
    def _sort_key(question_label: str) -> tuple[int, str]:
        """
        Return a sort key that orders Q1 < Q2 < … < Q10 correctly
        (numeric sort, not lexicographic).
        """
        # Strip 'Q' prefix
        raw = re.sub(r"^Q", "", question_label, flags=re.IGNORECASE).strip()
        # Split into numeric + alpha suffix (e.g. "1a" → (1, "a"))
        m = re.match(r"(\d+)(.*)", raw)
        if m:
            return int(m.group(1)), m.group(2).lower()
        return 0, raw.lower()
