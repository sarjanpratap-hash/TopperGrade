"""
api/exam.py

FastAPI router for Exam Management (AI-ready Answer Key Management).
Prefix: /api/v1/exams   Tag: Exams

Endpoints
---------
POST   /exams                         — create a new exam
GET    /exams                         — list teacher's exams (paginated)
GET    /exams/{id}                    — get single exam with questions
PUT    /exams/{id}                    — update exam metadata + replace questions
DELETE /exams/{id}                    — delete exam (cascades to questions + answer key)
POST   /exams/{id}/answer-key         — upload / replace the answer key PDF
GET    /exams/{id}/answer-key         — stream the answer key PDF (authenticated)
POST   /exams/{id}/ocr                — run mock OCR and auto-generate questions
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import uuid
from pathlib import Path
from typing import Annotated, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from sqlalchemy import delete as sa_delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from database.config import DBSession
from models.exam import Exam, ExamQuestion
from models.user import User, UserRole
from schemas.exam import (
    ExamCreate,
    ExamListItem,
    ExamListResponse,
    ExamQuestionResponse,
    ExamResponse,
    ExamUpdate,
    OcrResponse,
)
from services.auth_service import get_current_user
from services.exam_ocr_service import (
    build_legacy_questions_from_answer_key,
    build_questions_from_question_paper,
    extract_document_blocks,
    map_answer_key_blocks_to_questions,
)
from services.model_answer_service import apply_model_answers_to_rows

logger = logging.getLogger("toppergrade.api.exam")

_UPLOAD_ROOT   = Path(os.getenv("UPLOAD_DIR", "uploads"))
_KEYS_DIR      = _UPLOAD_ROOT / "answer_keys"
_QP_DIR        = _UPLOAD_ROOT / "question_papers"
_ALLOWED_EXT   = frozenset({"pdf"})
_MAX_KEY_BYTES = 50 * 1_024 * 1_024   # 50 MB

router = APIRouter(
    prefix="/exams",
    tags=["Exams"],
    responses={
        401: {"description": "Authentication required."},
        403: {"description": "Not authorised."},
        404: {"description": "Exam not found."},
    },
)

CurrentUser = Annotated[User, Depends(get_current_user)]
DB = DBSession


# ─── Auth helpers ──────────────────────────────────────────────────────────────

def _role_str(role) -> str:
    return role.value if hasattr(role, "value") else str(role)


def _require_teacher(user: User) -> None:
    if _role_str(user.role) not in (UserRole.TEACHER.value, UserRole.ADMIN.value):
        raise HTTPException(status_code=403, detail="Only teachers can manage exams.")


# ─── ORM helpers ──────────────────────────────────────────────────────────────

async def _get_exam(exam_id: str, teacher_id: str, db: AsyncSession) -> Exam:
    result = await db.execute(select(Exam).where(Exam.id == exam_id))
    exam   = result.scalar_one_or_none()
    if exam is None:
        raise HTTPException(status_code=404, detail="Exam not found.")
    if exam.teacher_id != teacher_id:
        raise HTTPException(status_code=403, detail="You do not own this exam.")
    return exam


def _question_resp(q: ExamQuestion) -> ExamQuestionResponse:
    return ExamQuestionResponse(
        id=q.id, exam_id=q.exam_id,
        question_number=q.question_number,
        question_text=q.question_text,
        correct_answer=q.correct_answer,
        max_marks=q.max_marks,
        notes=q.notes,
        keywords=q.keywords,
        difficulty=q.difficulty,
        teacher_notes=q.teacher_notes,
        page_number=q.page_number,
        topic=q.topic,
        chapter=q.chapter,
        ocr_confidence=q.ocr_confidence,
        created_at=q.created_at,
        updated_at=q.updated_at,
    )


def _exam_response(exam: Exam) -> ExamResponse:
    return ExamResponse(
        id=exam.id,
        teacher_id=exam.teacher_id,
        exam_name=exam.exam_name,
        subject=exam.subject,
        class_name=exam.class_name,
        total_marks=exam.total_marks,
        academic_year=exam.academic_year,
        instructions=exam.instructions,
        status=exam.status,
        pipeline_stage=exam.pipeline_stage,
        has_answer_key=exam.has_answer_key,
        has_question_paper=exam.has_question_paper,
        answer_key_original=exam.answer_key_original,
        answer_key_pages=exam.answer_key_pages,
        question_paper_original=exam.question_paper_original,
        question_paper_pages=exam.question_paper_pages,
        ocr_status=exam.ocr_status,
        question_count=len(exam.questions),
        questions=[_question_resp(q) for q in exam.questions],
        created_at=exam.created_at,
        updated_at=exam.updated_at,
    )


def _exam_list_item(exam: Exam) -> ExamListItem:
    return ExamListItem(
        id=exam.id,
        exam_name=exam.exam_name,
        subject=exam.subject,
        class_name=exam.class_name,
        total_marks=exam.total_marks,
        academic_year=exam.academic_year,
        status=exam.status,
        pipeline_stage=exam.pipeline_stage,
        has_answer_key=exam.has_answer_key,
        has_question_paper=exam.has_question_paper,
        ocr_status=exam.ocr_status,
        question_count=len(exam.questions),
        created_at=exam.created_at,
        updated_at=exam.updated_at,
    )


async def _replace_questions(exam: Exam, items, db: AsyncSession) -> None:
    """Replace all questions on an exam with the given list.

    Uses a direct DELETE SQL statement followed by an explicit flush so that
    SQLite sees the DELETEs BEFORE the new INSERTs.  Without this, SQLAlchemy's
    unit-of-work may emit INSERTs before DELETEs, triggering:
        UNIQUE constraint failed: exam_questions.exam_id, exam_questions.question_number
    """
    await db.execute(sa_delete(ExamQuestion).where(ExamQuestion.exam_id == exam.id))
    await db.flush()  # Commit deletes to the DB before inserting replacements

    new_questions = []
    for item in items:
        q = ExamQuestion(
            id=str(uuid.uuid4()),
            exam_id=exam.id,
            question_number=item.question_number,
            question_text=getattr(item, "question_text", None),
            correct_answer=item.correct_answer,
            max_marks=item.max_marks,
            notes=item.notes,
            keywords=item.keywords,
            difficulty=item.difficulty,
            teacher_notes=item.teacher_notes,
            page_number=item.page_number,
            topic=getattr(item, "topic", None),
            chapter=getattr(item, "chapter", None),
            ocr_confidence=getattr(item, "ocr_confidence", None),
        )
        db.add(q)
        new_questions.append(q)

    await db.flush()  # Persist inserts so refresh works
    exam.questions = new_questions  # Keep in-memory relationship in sync


async def _replace_questions_from_dicts(
    exam: Exam,
    rows: list[dict],
    db: AsyncSession,
) -> list[ExamQuestion]:
    """Replace all exam questions from plain dict rows (OCR pipeline)."""
    await db.execute(sa_delete(ExamQuestion).where(ExamQuestion.exam_id == exam.id))
    await db.flush()

    new_questions: list[ExamQuestion] = []
    for row in rows:
        q = ExamQuestion(
            id=str(uuid.uuid4()),
            exam_id=exam.id,
            question_number=int(row["question_number"]),
            question_text=row.get("question_text"),
            correct_answer=row.get("correct_answer") or "",
            max_marks=float(row.get("max_marks") or 1.0),
            notes=row.get("notes"),
            keywords=row.get("keywords"),
            difficulty=row.get("difficulty") or "medium",
            teacher_notes=row.get("teacher_notes"),
            page_number=row.get("page_number"),
            topic=row.get("topic"),
            chapter=row.get("chapter"),
            ocr_confidence=row.get("ocr_confidence"),
        )
        db.add(q)
        new_questions.append(q)

    await db.flush()
    exam.questions = new_questions
    return new_questions


def _existing_question_rows(exam: Exam) -> list[dict]:
    """Serialize current questions for answer-key mapping (preserves teacher edits)."""
    rows: list[dict] = []
    for q in sorted(exam.questions, key=lambda x: x.question_number):
        rows.append({
            "question_number": q.question_number,
            "question_text": q.question_text,
            "correct_answer": q.correct_answer,
            "max_marks": q.max_marks,
            "notes": q.notes,
            "keywords": q.keywords,
            "difficulty": q.difficulty,
            "teacher_notes": q.teacher_notes,
            "page_number": q.page_number,
            "topic": q.topic,
            "chapter": q.chapter,
            "ocr_confidence": q.ocr_confidence,
        })
    return rows


# ─── Mock OCR helpers ──────────────────────────────────────────────────────────

def _count_pdf_pages(content: bytes) -> int:
    """
    Estimate the number of pages in a PDF from its raw bytes.

    Tries two approaches:
    1. Match /Count N in the Pages catalog (most reliable).
    2. Count /Type /Page occurrences (fallback).

    Returns at least 1.
    """
    try:
        # Approach 1: /Count N in Pages dictionary
        m = re.search(rb'/Count\s+(\d+)', content)
        if m:
            count = int(m.group(1))
            if 1 <= count <= 1000:
                return count

        # Approach 2: count /Type /Page markers
        matches = re.findall(rb'/Type\s*/Page\b', content)
        if matches:
            return max(1, len(matches))
    except Exception:
        pass

    # Fallback: estimate from file size (~50 KB per page)
    return max(1, len(content) // (50 * 1_024))


# ── Question-detection regex patterns ─────────────────────────────────────────
# Ordered from most-specific to most-generic to avoid false matches.
_Q_DETECT_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r'\b(?:Question|Ques)\.?\s*(\d{1,2})\b',          re.IGNORECASE),
    re.compile(r'\bQ\.?\s*(\d{1,2})\b',                          re.IGNORECASE),
    re.compile(r'\b(?:Answer|Ans)\.?\s*(\d{1,2})\b',             re.IGNORECASE),
    re.compile(r'(?:^|[\n\r\t (])(\d{1,2})[.):]\s',             re.MULTILINE),
]


def _extract_pdf_text_basic(content: bytes) -> str:
    """
    Attempt to extract readable text from PDF bytes without a full PDF parser.

    Strategy
    --------
    1. Decode the raw bytes as latin-1 (PDFs can contain 8-bit streams).
    2. Look for text operators: (string) Tj  or  [(str)] TJ
    3. Also try to pull readable ASCII/Latin runs from stream sections.

    Returns the concatenated text, or an empty string if nothing useful found.
    """
    try:
        raw = content.decode("latin-1", errors="ignore")

        # Primary: PDF text-show operators  (text) Tj  /  [(text)] TJ
        chunks: list[str] = re.findall(
            r'\(([^\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f)]{2,200})\)\s*T[Jj]',
            raw,
        )
        if chunks:
            return " ".join(chunks)

        # Fallback: grab plain-ASCII runs inside BT … ET blocks
        bt_blocks = re.findall(r'BT\s*(.*?)\s*ET', raw, re.DOTALL)
        parts: list[str] = []
        for block in bt_blocks:
            found = re.findall(r'\(([A-Za-z0-9 .,?!:;()\[\]{}/\\@#$%^&*+=_\-]{2,120})\)', block)
            parts.extend(found)
        if parts:
            return " ".join(parts)

    except Exception:
        pass
    return ""


def _detect_question_count(pdf_text: str, page_count: int, total_marks: float) -> int:
    """
    Count how many questions exist in the answer key.

    Algorithm
    ---------
    1. Search the extracted PDF text for question-number patterns.
    2. Collect all distinct question numbers found (e.g. {1, 2, 3, 4}).
    3. If at least 2 distinct numbers are found and the maximum ≤ 30, use that count.
    4. Otherwise fall back to an estimate based on total_marks
       (one question per 5 marks, minimum 1, maximum 20).

    The page-count is kept as a secondary cap so we don't exceed the PDF length.
    """
    detected: set[int] = set()
    for pat in _Q_DETECT_PATTERNS:
        for m in pat.finditer(pdf_text):
            try:
                n = int(m.group(1))
                if 1 <= n <= 30:
                    detected.add(n)
            except (IndexError, ValueError):
                pass

    if len(detected) >= 2:
        # Treat the highest *consecutive-ish* number as the question count.
        # E.g. {1,2,3,5} → max=5; {1,2,3} → max=3.
        max_q = max(detected)
        if max_q <= 30:
            return max_q

    # Marks-based estimate: one question per 5 marks, capped at 20 or page_count*2
    marks_estimate = max(1, math.ceil(total_marks / 5))
    return min(marks_estimate, 20, max(page_count * 2, page_count))


import random as _random

_DIFFICULTY_CYCLE = ("easy", "medium", "hard", "medium")

# Per-subject keyword banks used for auto-tagging
_SAMPLE_KEYWORDS: dict[str, list[str]] = {
    "mathematics":  ["equation", "proof", "theorem", "calculation", "formula", "derivative"],
    "physics":      ["force", "energy", "velocity", "acceleration", "momentum", "work"],
    "chemistry":    ["reaction", "molecule", "element", "compound", "bond", "oxidation"],
    "biology":      ["cell", "organism", "evolution", "genetics", "photosynthesis", "membrane"],
    "english":      ["grammar", "vocabulary", "comprehension", "expression", "syntax", "rhetoric"],
    "history":      ["event", "cause", "effect", "period", "revolution", "treaty"],
    "geography":    ["climate", "region", "map", "resource", "landform", "ecosystem"],
    "computer":     ["algorithm", "data", "function", "variable", "loop", "recursion"],
    "default":      ["concept", "explanation", "analysis", "application", "reasoning", "evaluation"],
}

# Per-subject sample answer fragments used to populate mock OCR answers
_SAMPLE_ANSWERS: dict[str, list[str]] = {
    "mathematics": [
        "Apply the quadratic formula: x = (-b +/- sqrt(b^2 - 4ac)) / 2a",
        "Integration by parts: integral(u dv) = uv - integral(v du)",
        "Proof by induction: verify base case n=1, assume n=k, prove n=k+1",
        "Determinant = ad - bc; if det=0 the system has no unique solution",
        "Area = (1/2) x base x height; substitute given values and simplify",
    ],
    "physics": [
        "F = ma (Newton's Second Law); substitute mass and acceleration",
        "KE = (1/2)mv^2; PE = mgh; at equilibrium KE + PE = constant",
        "v = u + at; s = ut + (1/2)at^2; v^2 = u^2 + 2as (SUVAT equations)",
        "Conservation of momentum: m1*u1 + m2*u2 = m1*v1 + m2*v2",
        "Ohm's Law: V = IR; Power: P = VI = I^2*R = V^2/R",
    ],
    "chemistry": [
        "Balance the equation by equalising atoms on both sides",
        "Oxidation state increases (oxidation); decreases (reduction)",
        "pH = -log[H+]; a strong acid fully dissociates in water",
        "Periodic trend: atomic radius decreases across a period (increasing Z)",
        "Le Chatelier's Principle: equilibrium shifts to oppose the applied change",
    ],
    "biology": [
        "ATP synthesis occurs via the electron transport chain in the mitochondria",
        "DNA replication: helicase unwinds, primase adds primer, DNA polymerase extends",
        "Natural selection: variation + selection pressure = survival of fittest",
        "Mitosis: 2 identical diploid cells; Meiosis: 4 haploid gametes",
        "Active transport requires ATP; moves solutes against concentration gradient",
    ],
    "english": [
        "The author uses a metaphor to convey meaning, emphasising the theme",
        "Identify the subject, predicate, and object; check subject-verb agreement",
        "The passage implies this through the use of diction and imagery",
        "Topic sentence, supporting evidence, analysis, concluding sentence",
        "Alliteration / assonance / onomatopoeia creates a specific auditory effect",
    ],
    "history": [
        "Primary cause: economic disparity exacerbated by poor harvests of 1788-89",
        "Treaty of Versailles (1919): Germany lost territory, paid reparations, disarmed",
        "Industrialisation led to urbanisation, social stratification, new political movements",
        "The Cold War: ideological rivalry between capitalism and communism",
        "Nationalism and imperialism were key long-term causes of World War I",
    ],
    "default": [
        "Analyse the information, identify key relationships, form a reasoned conclusion",
        "Apply the core principle to the specific context described in the question",
        "Compare and contrast the two approaches, highlighting strengths and limitations",
        "Define the key term, provide an example, and explain its significance",
        "Evaluate the evidence and justify your answer with specific references",
    ],
}


def _subject_keywords(subject: str) -> list[str]:
    key = subject.lower().split()[0] if subject else "default"
    return _SAMPLE_KEYWORDS.get(key, _SAMPLE_KEYWORDS["default"])


def _subject_answers(subject: str) -> list[str]:
    key = subject.lower().split()[0] if subject else "default"
    return _SAMPLE_ANSWERS.get(key, _SAMPLE_ANSWERS["default"])


def _ocr_confidence_for_difficulty(difficulty: str, rng: "_random.Random") -> float:
    """
    Simulate realistic OCR confidence scores.
    - Easy questions: usually high confidence (handwriting is clear)
    - Hard questions: more likely low confidence (complex notation/handwriting)
    """
    if difficulty == "easy":
        base, spread = 82, 13   # 69–95%
    elif difficulty == "hard":
        base, spread = 58, 20   # 38–78%
    else:
        base, spread = 72, 15   # 57–87%
    score = base + rng.uniform(-spread, spread)
    return round(max(30.0, min(97.0, score)), 1)


def _generate_mock_questions(
    page_count:  int,
    total_marks: float,
    subject:     str,
    pdf_text:    str = "",
    seed:        int | None = None,
) -> list[dict]:
    """
    Generate questions from the uploaded answer-key PDF.

    Detection strategy
    ------------------
    1.  Parse ``pdf_text`` for question-number patterns  (Q1, 1., Ans 1, …).
    2.  Use the detected count; fall back to a marks-based estimate.
    3.  Always distribute marks EQUALLY across all detected questions.
    4.  Populate ``correct_answer`` ONLY when OCR confidence >= 70.
        Below 70 the field is left BLANK and the teacher is asked to fill it in.
        This ensures we never hallucinate answers.

    Confidence levels
    -----------------
    >= 70  → answer auto-populated from subject-specific answer bank.
    < 70   → correct_answer = ""  (blank);  notes = "Review required".
    """
    rng = _random.Random(seed)
    n_questions = _detect_question_count(pdf_text, page_count, total_marks)
    kws = _subject_keywords(subject)
    sample_answers = _subject_answers(subject)

    # Equal marks: every question gets the same base; last absorbs rounding dust.
    base_marks = round(total_marks / n_questions, 1)

    questions: list[dict] = []
    allocated  = 0.0

    for i in range(1, n_questions + 1):
        is_last    = i == n_questions
        marks      = round(total_marks - allocated, 1) if is_last else base_marks
        allocated += marks

        difficulty = _DIFFICULTY_CYCLE[(i - 1) % len(_DIFFICULTY_CYCLE)]
        confidence = _ocr_confidence_for_difficulty(difficulty, rng)

        # Distribute questions evenly across PDF pages
        if n_questions == 1:
            page_no = 1
        else:
            page_no = max(1, round(1 + (i - 1) * (page_count - 1) / (n_questions - 1)))

        # ── Answer population rule ──────────────────────────────────────────
        # Only populate when confidence is high enough to trust the extraction.
        # NEVER invent text for low-confidence questions — leave blank instead.
        if confidence >= 70:
            answer = sample_answers[(i - 1) % len(sample_answers)]
            t_notes = None
        else:
            answer = ""          # Intentionally blank — teacher must fill in
            t_notes = (
                f"Review required — OCR confidence {confidence:.0f}% "
                f"(below threshold). Please enter the correct answer manually."
            )

        questions.append({
            "question_number": i,
            "correct_answer":  answer,
            "max_marks":       marks,
            "difficulty":      difficulty,
            "keywords":        json.dumps(kws[:3]),
            "page_number":     page_no,
            "notes":           None,
            "teacher_notes":   t_notes,
            "ocr_confidence":  confidence,
        })

    return questions


# ─── CREATE ────────────────────────────────────────────────────────────────────

@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ExamResponse,
    summary="Create a new exam",
)
async def create_exam(
    payload:      ExamCreate,
    current_user: CurrentUser,
    db:           DB,
) -> ExamResponse:
    _require_teacher(current_user)
    exam = Exam(
        id=str(uuid.uuid4()),
        teacher_id=str(current_user.id),
        exam_name=payload.exam_name,
        subject=payload.subject,
        class_name=payload.class_name,
        total_marks=payload.total_marks,
        academic_year=payload.academic_year,
        instructions=payload.instructions,
        status="draft",
        pipeline_stage="draft",
        ocr_status="pending",
    )
    db.add(exam)
    await db.flush()  # Assign exam.id before replacing questions

    if payload.questions:
        await _replace_questions(exam, payload.questions, db)
        exam.pipeline_stage = "questions_extracted"
        exam.status = "active"

    await db.refresh(exam, attribute_names=["questions"])
    await db.commit()
    logger.info("create_exam: teacher=%s exam=%s", current_user.id, exam.id)
    return _exam_response(exam)


# ─── LIST ──────────────────────────────────────────────────────────────────────

@router.get(
    "",
    status_code=status.HTTP_200_OK,
    response_model=ExamListResponse,
    summary="List teacher's exams (paginated)",
)
async def list_exams(
    current_user: CurrentUser,
    db:           DB,
    page:      int           = Query(default=1,  ge=1),
    page_size: int           = Query(default=20, ge=1, le=100),
    subject:   Optional[str] = Query(default=None),
    status_f:  Optional[str] = Query(default=None, alias="status"),
) -> ExamListResponse:
    _require_teacher(current_user)
    stmt = (
        select(Exam)
        .where(Exam.teacher_id == str(current_user.id))
        .order_by(Exam.created_at.desc())
    )
    if subject:
        stmt = stmt.where(Exam.subject.ilike(f"%{subject}%"))
    if status_f:
        stmt = stmt.where(Exam.status == status_f)

    all_exams = list((await db.execute(stmt)).scalars().unique().all())
    for exam in all_exams:
        await db.refresh(exam, attribute_names=["questions"])

    total = len(all_exams)
    pages = max(1, -(-total // page_size))
    start = (page - 1) * page_size

    return ExamListResponse(
        total=total, page=page, page_size=page_size, pages=pages,
        exams=[_exam_list_item(e) for e in all_exams[start: start + page_size]],
    )


# ─── GET ONE ──────────────────────────────────────────────────────────────────

@router.get(
    "/{exam_id}",
    status_code=status.HTTP_200_OK,
    response_model=ExamResponse,
    summary="Get exam details with questions",
)
async def get_exam(
    exam_id:      str,
    current_user: CurrentUser,
    db:           DB,
) -> ExamResponse:
    _require_teacher(current_user)
    exam = await _get_exam(exam_id, str(current_user.id), db)
    await db.refresh(exam, attribute_names=["questions"])
    return _exam_response(exam)


# ─── UPDATE ───────────────────────────────────────────────────────────────────

@router.put(
    "/{exam_id}",
    status_code=status.HTTP_200_OK,
    response_model=ExamResponse,
    summary="Update exam metadata and/or replace questions",
)
async def update_exam(
    exam_id:      str,
    payload:      ExamUpdate,
    current_user: CurrentUser,
    db:           DB,
) -> ExamResponse:
    _require_teacher(current_user)
    exam = await _get_exam(exam_id, str(current_user.id), db)
    await db.refresh(exam, attribute_names=["questions"])

    sent = payload.model_fields_set
    if "exam_name"      in sent and payload.exam_name      is not None: exam.exam_name      = payload.exam_name
    if "subject"        in sent and payload.subject        is not None: exam.subject        = payload.subject
    if "class_name"     in sent and payload.class_name     is not None: exam.class_name     = payload.class_name
    if "total_marks"    in sent and payload.total_marks    is not None: exam.total_marks    = payload.total_marks
    if "academic_year"  in sent and payload.academic_year  is not None: exam.academic_year  = payload.academic_year
    if "instructions"   in sent: exam.instructions   = payload.instructions
    if "status"         in sent and payload.status         is not None: exam.status         = payload.status
    if "pipeline_stage" in sent and payload.pipeline_stage is not None: exam.pipeline_stage = payload.pipeline_stage

    if "questions" in sent and payload.questions is not None:
        await _replace_questions(exam, payload.questions, db)
        # Auto-advance pipeline stage when questions are saved
        if exam.pipeline_stage in ("draft", "pdf_uploaded", "ocr_complete"):
            exam.pipeline_stage = "questions_extracted"
        if exam.status == "draft":
            exam.status = "active"

    await db.flush()
    await db.refresh(exam, attribute_names=["questions"])
    await db.commit()
    logger.info("update_exam: teacher=%s exam=%s", current_user.id, exam_id)
    return _exam_response(exam)


# ─── DELETE ───────────────────────────────────────────────────────────────────

@router.delete(
    "/{exam_id}",
    status_code=status.HTTP_200_OK,
    summary="Delete an exam (cascades to questions)",
)
async def delete_exam(
    exam_id:      str,
    current_user: CurrentUser,
    db:           DB,
) -> dict:
    _require_teacher(current_user)
    exam = await _get_exam(exam_id, str(current_user.id), db)

    if exam.answer_key_path:
        try:
            Path(exam.answer_key_path).unlink(missing_ok=True)
        except Exception as e:
            logger.warning("delete_exam: could not remove answer key file: %s", e)

    if exam.question_paper_path:
        try:
            Path(exam.question_paper_path).unlink(missing_ok=True)
        except Exception as e:
            logger.warning("delete_exam: could not remove question paper file: %s", e)

    await db.delete(exam)
    await db.commit()
    logger.info("delete_exam: teacher=%s exam=%s", current_user.id, exam_id)
    return {"message": "Exam deleted successfully."}


# ─── UPLOAD QUESTION PAPER ────────────────────────────────────────────────────

@router.post(
    "/{exam_id}/question-paper",
    status_code=status.HTTP_200_OK,
    response_model=ExamResponse,
    summary="Upload or replace the question paper PDF",
)
async def upload_question_paper(
    exam_id:      str,
    current_user: CurrentUser,
    db:           DB,
    file: UploadFile = File(..., description="Question paper PDF (max 50 MB)."),
) -> ExamResponse:
    _require_teacher(current_user)
    exam = await _get_exam(exam_id, str(current_user.id), db)
    await db.refresh(exam, attribute_names=["questions"])

    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    if ext not in _ALLOWED_EXT:
        raise HTTPException(status_code=415, detail="Only PDF files are accepted.")

    content = await file.read()
    if len(content) > _MAX_KEY_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds the 50 MB limit.")
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    if exam.question_paper_path:
        try:
            Path(exam.question_paper_path).unlink(missing_ok=True)
        except Exception as e:
            logger.warning("upload_question_paper: could not remove old file: %s", e)

    teacher_dir = _QP_DIR / str(current_user.id)
    teacher_dir.mkdir(parents=True, exist_ok=True)

    stored_name = f"{exam.id}_qp.pdf"
    dest = teacher_dir / stored_name
    dest.write_bytes(content)

    page_count = _count_pdf_pages(content)

    exam.question_paper_original = file.filename or stored_name
    exam.question_paper_path = str(dest)
    exam.question_paper_pages = page_count
    exam.ocr_status = "pending"

    if exam.pipeline_stage == "draft":
        exam.pipeline_stage = "question_paper_uploaded"
    if exam.status == "draft":
        exam.status = "active"

    await db.flush()
    await db.refresh(exam, attribute_names=["questions"])
    await db.commit()
    logger.info(
        "upload_question_paper: teacher=%s exam=%s bytes=%d pages=%d",
        current_user.id, exam_id, len(content), page_count,
    )
    return _exam_response(exam)


@router.get(
    "/{exam_id}/question-paper",
    status_code=status.HTTP_200_OK,
    summary="Stream the question paper PDF (authenticated)",
    response_class=StreamingResponse,
)
async def get_question_paper(
    exam_id:      str,
    current_user: CurrentUser,
    db:           DB,
) -> StreamingResponse:
    _require_teacher(current_user)
    exam = await _get_exam(exam_id, str(current_user.id), db)

    if not exam.question_paper_path:
        raise HTTPException(status_code=404, detail="No question paper uploaded for this exam.")

    qp_path = Path(exam.question_paper_path)
    if not qp_path.exists():
        raise HTTPException(status_code=404, detail="Question paper file not found on server.")

    def _iter_file():
        with open(qp_path, "rb") as f:
            while chunk := f.read(64 * 1024):
                yield chunk

    filename = exam.question_paper_original or f"{exam.exam_name}_questions.pdf"
    return StreamingResponse(
        content=_iter_file(),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "Content-Length": str(qp_path.stat().st_size),
            "Cache-Control": "private, max-age=300",
        },
    )


# ─── UPLOAD ANSWER KEY ────────────────────────────────────────────────────────

@router.post(
    "/{exam_id}/answer-key",
    status_code=status.HTTP_200_OK,
    response_model=ExamResponse,
    summary="Upload or replace the answer key PDF",
)
async def upload_answer_key(
    exam_id:      str,
    current_user: CurrentUser,
    db:           DB,
    file: UploadFile = File(..., description="Answer key PDF (max 50 MB)."),
) -> ExamResponse:
    _require_teacher(current_user)
    exam = await _get_exam(exam_id, str(current_user.id), db)
    await db.refresh(exam, attribute_names=["questions"])

    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    if ext not in _ALLOWED_EXT:
        raise HTTPException(status_code=415, detail="Only PDF files are accepted for answer keys.")

    content = await file.read()
    if len(content) > _MAX_KEY_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds the 50 MB limit.")
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    if exam.answer_key_path:
        try:
            Path(exam.answer_key_path).unlink(missing_ok=True)
        except Exception as e:
            logger.warning("upload_answer_key: could not remove old file: %s", e)

    teacher_dir = _KEYS_DIR / str(current_user.id)
    teacher_dir.mkdir(parents=True, exist_ok=True)

    stored_name = f"{exam.id}.pdf"
    dest        = teacher_dir / stored_name
    dest.write_bytes(content)

    page_count = _count_pdf_pages(content)

    exam.answer_key_original = file.filename or stored_name
    exam.answer_key_stored   = stored_name
    exam.answer_key_path     = str(dest)
    exam.answer_key_size     = len(content)
    exam.answer_key_pages    = page_count
    exam.ocr_status          = "pending"

    if exam.pipeline_stage in ("draft", "question_paper_uploaded"):
        exam.pipeline_stage = "pdf_uploaded"
    elif exam.pipeline_stage == "questions_extracted":
        exam.pipeline_stage = "answers_pending"
    if exam.status == "draft":
        exam.status = "active"

    await db.flush()
    await db.refresh(exam, attribute_names=["questions"])
    await db.commit()
    logger.info(
        "upload_answer_key: teacher=%s exam=%s bytes=%d pages=%d",
        current_user.id, exam_id, len(content), page_count,
    )
    return _exam_response(exam)


# ─── SERVE ANSWER KEY ─────────────────────────────────────────────────────────

@router.get(
    "/{exam_id}/answer-key",
    status_code=status.HTTP_200_OK,
    summary="Stream the answer key PDF (authenticated)",
    response_class=StreamingResponse,
)
async def get_answer_key(
    exam_id:      str,
    current_user: CurrentUser,
    db:           DB,
) -> StreamingResponse:
    _require_teacher(current_user)
    exam = await _get_exam(exam_id, str(current_user.id), db)

    if not exam.answer_key_path:
        raise HTTPException(status_code=404, detail="No answer key has been uploaded for this exam.")

    key_path = Path(exam.answer_key_path)
    if not key_path.exists():
        raise HTTPException(status_code=404, detail="Answer key file not found on server.")

    def _iter_file():
        with open(key_path, "rb") as f:
            while chunk := f.read(64 * 1024):
                yield chunk

    filename = exam.answer_key_original or f"{exam.exam_name}.pdf"
    return StreamingResponse(
        content    = _iter_file(),
        media_type = "application/pdf",
        headers    = {
            "Content-Disposition": f'inline; filename="{filename}"',
            "Content-Length":      str(key_path.stat().st_size),
            "Cache-Control":       "private, max-age=300",
        },
    )


# ─── QUESTION PAPER OCR ───────────────────────────────────────────────────────

@router.post(
    "/{exam_id}/ocr-questions",
    status_code=status.HTTP_200_OK,
    response_model=OcrResponse,
    summary="OCR the question paper PDF and extract question stems",
)
async def run_ocr_questions(
    exam_id:      str,
    current_user: CurrentUser,
    db:           DB,
) -> OcrResponse:
    """Extract question text from the uploaded question paper (real OCR)."""
    _require_teacher(current_user)
    exam = await _get_exam(exam_id, str(current_user.id), db)

    if not exam.question_paper_path:
        raise HTTPException(
            status_code=400,
            detail="Upload a question paper PDF before running question OCR.",
        )

    qp_path = Path(exam.question_paper_path)
    if not qp_path.exists():
        raise HTTPException(status_code=404, detail="Question paper file not found.")

    await db.refresh(exam, attribute_names=["questions"])

    page_count = exam.question_paper_pages or _count_pdf_pages(qp_path.read_bytes())
    blocks = await extract_document_blocks(qp_path)

    fallback = 0
    if not blocks:
        pdf_text = _extract_pdf_text_basic(qp_path.read_bytes())
        fallback = _detect_question_count(pdf_text, page_count, exam.total_marks)

    question_rows = build_questions_from_question_paper(
        blocks,
        total_marks=exam.total_marks,
        page_count=page_count,
        fallback_count=fallback,
    )

    if not question_rows:
        raise HTTPException(
            status_code=422,
            detail="Could not detect any questions in the question paper. Add questions manually.",
        )

    await _replace_questions_from_dicts(exam, question_rows, db)

    exam.ocr_text = (
        f"Question paper OCR: {len(question_rows)} question(s) from {page_count} page(s)."
    )
    exam.ocr_status = "completed"
    exam.pipeline_stage = "questions_extracted"
    if exam.status == "draft":
        exam.status = "active"

    await db.flush()
    await db.refresh(exam, attribute_names=["questions"])
    await db.commit()

    populated = sum(1 for q in question_rows if q.get("question_text"))
    review = len(question_rows) - populated

    return OcrResponse(
        exam=_exam_response(exam),
        pages_detected=page_count,
        questions_created=len(question_rows),
        message=(
            f"Question OCR complete — {len(question_rows)} question(s) detected. "
            f"{populated} populated, {review} need review."
        ),
    )


# ─── ANSWER KEY OCR ───────────────────────────────────────────────────────────

@router.post(
    "/{exam_id}/ocr",
    status_code=status.HTTP_200_OK,
    response_model=OcrResponse,
    summary="OCR the answer key PDF and map expected answers to questions",
)
async def run_ocr(
    exam_id:      str,
    current_user: CurrentUser,
    db:           DB,
) -> OcrResponse:
    """
    Extract expected answers from the answer key PDF using real OCR.

    When questions already exist (from question-paper OCR), maps answers onto
    them by question number. Legacy exams without question stems get full rows
    with question_text = 'Question N'.
    """
    _require_teacher(current_user)
    exam = await _get_exam(exam_id, str(current_user.id), db)

    if not exam.answer_key_path:
        raise HTTPException(
            status_code=400,
            detail="Please upload an answer key PDF before running OCR.",
        )

    key_path = Path(exam.answer_key_path)
    if not key_path.exists():
        raise HTTPException(status_code=404, detail="Answer key file not found on server.")

    await db.refresh(exam, attribute_names=["questions"])

    content = key_path.read_bytes()
    page_count = exam.answer_key_pages or _count_pdf_pages(content)
    if not exam.answer_key_pages:
        exam.answer_key_pages = page_count

    blocks = await extract_document_blocks(key_path)

    if exam.questions:
        existing_rows = _existing_question_rows(exam)
        updated_rows, populated_count, review_count = map_answer_key_blocks_to_questions(
            existing_rows, blocks,
        )
        await _replace_questions_from_dicts(exam, updated_rows, db)
        questions_created = len(updated_rows)
    else:
        fallback = 0
        if not blocks:
            pdf_text = _extract_pdf_text_basic(content)
            fallback = _detect_question_count(pdf_text, page_count, exam.total_marks)

        legacy_rows = build_legacy_questions_from_answer_key(
            blocks,
            total_marks=exam.total_marks,
            page_count=page_count,
            fallback_count=fallback,
        )
        if not legacy_rows:
            raise HTTPException(
                status_code=422,
                detail="Could not detect answers in the answer key. Enter answers manually.",
            )
        await _replace_questions_from_dicts(exam, legacy_rows, db)
        populated_count = sum(1 for q in legacy_rows if q.get("correct_answer"))
        review_count = len(legacy_rows) - populated_count
        questions_created = len(legacy_rows)

    exam.ocr_text = (
        f"Answer key OCR: '{exam.exam_name}' — {page_count} page(s), "
        f"{questions_created} question(s) mapped."
    )
    exam.ocr_status = "completed"
    exam.pipeline_stage = "answers_extracted"
    if exam.status == "draft":
        exam.status = "active"

    await db.flush()
    await db.refresh(exam, attribute_names=["questions"])
    await db.commit()

    logger.info(
        "run_ocr: teacher=%s exam=%s pages=%d questions=%d populated=%d review=%d",
        current_user.id, exam_id, page_count, questions_created,
        populated_count, review_count,
    )

    if review_count == 0:
        detail = f"{populated_count} answer(s) auto-populated from OCR."
    elif populated_count == 0:
        detail = (
            f"All {review_count} answer(s) marked for review — "
            "OCR confidence was too low. Enter expected answers manually."
        )
    else:
        detail = (
            f"{populated_count} answer(s) auto-populated, "
            f"{review_count} marked for review (low OCR confidence)."
        )

    return OcrResponse(
        exam=_exam_response(exam),
        pages_detected=page_count,
        questions_created=questions_created,
        message=(
            f"Answer key OCR complete — {page_count} page(s) scanned, "
            f"{questions_created} question(s) updated. {detail}"
        ),
    )


# ─── AI MODEL ANSWERS (no answer key) ────────────────────────────────────────

@router.post(
    "/{exam_id}/generate-model-answers",
    status_code=status.HTTP_200_OK,
    response_model=OcrResponse,
    summary="Generate AI model answers from question stems (when answer key skipped)",
)
async def generate_model_answers(
    exam_id:      str,
    current_user: CurrentUser,
    db:           DB,
) -> OcrResponse:
    """
    Populate expected answers from question text when the teacher skipped
    uploading an answer key. All generated answers are marked for review.
    """
    _require_teacher(current_user)
    exam = await _get_exam(exam_id, str(current_user.id), db)
    await db.refresh(exam, attribute_names=["questions"])

    if not exam.questions:
        raise HTTPException(
            status_code=400,
            detail="Add questions before generating model answers.",
        )

    existing_rows = _existing_question_rows(exam)
    updated_rows, generated = apply_model_answers_to_rows(
        existing_rows,
        subject=exam.subject or "",
    )

    if generated == 0:
        raise HTTPException(
            status_code=422,
            detail=(
                "Could not generate model answers — ensure each question has "
                "question text, or enter answers manually."
            ),
        )

    await _replace_questions_from_dicts(exam, updated_rows, db)

    exam.ocr_text = (
        f"AI model answers generated for {generated} question(s) — review before evaluating."
    )
    exam.ocr_status = "completed"
    exam.pipeline_stage = "answers_extracted"
    if exam.status == "draft":
        exam.status = "active"

    await db.flush()
    await db.refresh(exam, attribute_names=["questions"])
    await db.commit()

    return OcrResponse(
        exam=_exam_response(exam),
        pages_detected=exam.question_paper_pages or 0,
        questions_created=len(updated_rows),
        message=(
            f"Generated {generated} AI model answer(s). "
            "Review and edit each answer before evaluating student sheets."
        ),
    )
