"""
api/paper_generator.py — AI Exam Paper Generator API.
Prefix: /api/v1/papers
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from io import BytesIO
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import delete as sa_delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from database.config import DBSession
from models.exam import Exam, ExamQuestion
from models.generated_paper import (
    GeneratedPaper,
    GeneratedPaperQuestion,
    GeneratedPaperVersion,
    PaperPreviousYear,
    PaperSyllabus,
)
from models.user import User, UserRole
from schemas.paper_generator import (
    BlueprintUpdate,
    DEFAULT_GENERATION_RULES,
    GenerateRequest,
    GenerateResponse,
    PaperCreate,
    PaperDetailResponse,
    PaperListItem,
    PaperListResponse,
    PaperPatternAnalysis,
    PaperUpdate,
    PreviousPaperResponse,
    QualityCheckResult,
    QuestionTypeSpec,
    QuestionsUpdate,
    SaveAsExamResponse,
    SyllabusManualSubmit,
    SyllabusResponse,
    SyllabusStructure,
    VersionItem,
    GeneratedQuestionItem,
    parse_json_field,
)
from services.auth_service import get_current_user
from services.document_text_service import extract_text_from_file
from services.paper_generator_engine import generate_paper_questions
from services.paper_pattern_service import analyze_paper_pattern, merge_patterns
from services.paper_quality_service import run_quality_check
from services.syllabus_extraction_service import extract_syllabus_structure

logger = logging.getLogger("toppergrade.api.paper_generator")

_UPLOAD_ROOT = Path(os.getenv("UPLOAD_DIR", "uploads"))
_PAPERS_DIR = _UPLOAD_ROOT / "generated_papers"
_SYLLABI_DIR = _PAPERS_DIR / "syllabi"
_PREV_DIR = _PAPERS_DIR / "previous"
_MAX_BYTES = 100 * 1024 * 1024
_ALLOWED = frozenset({"pdf", "docx", "txt", "png", "jpg", "jpeg"})

router = APIRouter(prefix="/papers", tags=["AI Exam Paper Generator"])
CurrentUser = Annotated[User, Depends(get_current_user)]
DB = DBSession


def _require_teacher(user: User) -> None:
    role = user.role.value if hasattr(user.role, "value") else str(user.role)
    if role not in (UserRole.TEACHER.value, UserRole.ADMIN.value):
        raise HTTPException(status_code=403, detail="Teachers only.")


async def _get_paper(paper_id: str, teacher_id: str, db: AsyncSession) -> GeneratedPaper:
    result = await db.execute(
        select(GeneratedPaper)
        .where(GeneratedPaper.id == paper_id)
        .options(
            selectinload(GeneratedPaper.syllabus),
            selectinload(GeneratedPaper.previous_papers),
            selectinload(GeneratedPaper.questions),
        )
    )
    paper = result.scalar_one_or_none()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found.")
    if paper.teacher_id != teacher_id:
        raise HTTPException(status_code=403, detail="Access denied.")
    return paper


def _ext(filename: str) -> str:
    return Path(filename or "").suffix.lower().lstrip(".")


def _paper_detail(paper: GeneratedPaper) -> PaperDetailResponse:
    qtypes_raw = parse_json_field(paper.question_types, [])
    qtypes = [QuestionTypeSpec(**q) for q in qtypes_raw] if qtypes_raw else []

    syllabus_resp = None
    if paper.syllabus:
        struct = parse_json_field(paper.syllabus.extracted_structure, None)
        syllabus_resp = SyllabusResponse(
            id=paper.syllabus.id,
            original_filename=paper.syllabus.original_filename,
            file_type=paper.syllabus.file_type,
            page_count=paper.syllabus.page_count,
            status=paper.syllabus.status,
            structure=SyllabusStructure(**struct) if struct else None,
        )

    prev_list = []
    for pp in paper.previous_papers or []:
        pat = parse_json_field(pp.pattern_analysis, None)
        prev_list.append(PreviousPaperResponse(
            id=pp.id,
            original_filename=pp.original_filename,
            file_type=pp.file_type,
            page_count=pp.page_count,
            status=pp.status,
            pattern=PaperPatternAnalysis(**pat) if pat else None,
        ))

    quality = parse_json_field(paper.quality_report, None)
    questions = [
        GeneratedQuestionItem(
            id=q.id,
            question_number=q.question_number,
            section=q.section,
            question_type=q.question_type,
            question_text=q.question_text,
            correct_answer=q.correct_answer,
            model_answer=q.model_answer,
            marking_scheme=q.marking_scheme,
            keywords=json.loads(q.keywords) if q.keywords else None,
            bloom_level=q.bloom_level,
            difficulty=q.difficulty,
            unit=q.unit,
            chapter=q.chapter,
            topic=q.topic,
            max_marks=q.max_marks,
            estimated_minutes=q.estimated_minutes,
            sort_order=q.sort_order,
        )
        for q in sorted(paper.questions or [], key=lambda x: x.sort_order)
    ]

    return PaperDetailResponse(
        id=paper.id,
        teacher_id=paper.teacher_id,
        school_name=paper.school_name,
        board=paper.board,
        class_name=paper.class_name,
        subject=paper.subject,
        exam_name=paper.exam_name,
        exam_type=paper.exam_type,
        academic_year=paper.academic_year,
        exam_date=paper.exam_date,
        duration_minutes=paper.duration_minutes,
        max_marks=paper.max_marks,
        passing_marks=paper.passing_marks,
        language=paper.language,
        difficulty_preset=paper.difficulty_preset,
        difficulty_custom=parse_json_field(paper.difficulty_custom, None),
        bloom_distribution=parse_json_field(paper.bloom_distribution, None),
        question_types=qtypes,
        generation_rules=parse_json_field(paper.generation_rules, DEFAULT_GENERATION_RULES),
        wizard_step=paper.wizard_step,
        status=paper.status,
        syllabus_ready=paper.syllabus_ready,
        quality_score=paper.quality_score,
        quality_report=QualityCheckResult(**quality) if quality else None,
        current_version=paper.current_version,
        linked_exam_id=paper.linked_exam_id,
        syllabus=syllabus_resp,
        previous_papers=prev_list,
        questions=questions,
        created_at=paper.created_at,
        updated_at=paper.updated_at,
    )


async def _save_version_snapshot(paper: GeneratedPaper, db: AsyncSession, label: str = "") -> None:
    snapshot = {
        "questions": [
            {
                "question_number": q.question_number,
                "question_text": q.question_text,
                "max_marks": q.max_marks,
                "question_type": q.question_type,
            }
            for q in sorted(paper.questions or [], key=lambda x: x.sort_order)
        ],
        "version": paper.current_version,
    }
    ver = GeneratedPaperVersion(
        id=str(uuid.uuid4()),
        paper_id=paper.id,
        version_number=paper.current_version,
        label=label or f"Version {paper.current_version}",
        snapshot=json.dumps(snapshot),
    )
    db.add(ver)


# ─── CRUD ─────────────────────────────────────────────────────────────────────

@router.post("", status_code=status.HTTP_201_CREATED, response_model=PaperDetailResponse)
async def create_paper(payload: PaperCreate, current_user: CurrentUser, db: DB) -> PaperDetailResponse:
    _require_teacher(current_user)
    paper = GeneratedPaper(
        id=str(uuid.uuid4()),
        teacher_id=str(current_user.id),
        school_name=payload.school_name,
        board=payload.board,
        class_name=payload.class_name,
        subject=payload.subject,
        exam_name=payload.exam_name,
        exam_type=payload.exam_type,
        academic_year=payload.academic_year,
        exam_date=payload.exam_date,
        duration_minutes=payload.duration_minutes,
        max_marks=payload.max_marks,
        passing_marks=payload.passing_marks,
        language=payload.language,
        generation_rules=json.dumps(DEFAULT_GENERATION_RULES),
    )
    db.add(paper)
    await db.commit()
    await db.refresh(paper, attribute_names=["syllabus", "previous_papers", "questions"])
    return _paper_detail(paper)


@router.get("", response_model=PaperListResponse)
async def list_papers(
    current_user: CurrentUser,
    db: DB,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> PaperListResponse:
    _require_teacher(current_user)
    stmt = (
        select(GeneratedPaper)
        .where(GeneratedPaper.teacher_id == str(current_user.id))
        .options(selectinload(GeneratedPaper.questions))
        .order_by(GeneratedPaper.updated_at.desc())
    )
    all_papers = list((await db.execute(stmt)).scalars().unique().all())
    total = len(all_papers)
    start = (page - 1) * page_size
    page_items = all_papers[start: start + page_size]
    return PaperListResponse(
        total=total,
        papers=[
            PaperListItem(
                id=p.id,
                exam_name=p.exam_name,
                subject=p.subject,
                class_name=p.class_name,
                exam_type=p.exam_type,
                status=p.status,
                wizard_step=p.wizard_step,
                syllabus_ready=p.syllabus_ready,
                quality_score=p.quality_score,
                question_count=len(p.questions or []),
                max_marks=p.max_marks,
                created_at=p.created_at,
                updated_at=p.updated_at,
            )
            for p in page_items
        ],
    )


@router.get("/{paper_id}", response_model=PaperDetailResponse)
async def get_paper(paper_id: str, current_user: CurrentUser, db: DB) -> PaperDetailResponse:
    _require_teacher(current_user)
    paper = await _get_paper(paper_id, str(current_user.id), db)
    return _paper_detail(paper)


@router.put("/{paper_id}", response_model=PaperDetailResponse)
async def update_paper(
    paper_id: str,
    payload: PaperUpdate,
    current_user: CurrentUser,
    db: DB,
) -> PaperDetailResponse:
    _require_teacher(current_user)
    paper = await _get_paper(paper_id, str(current_user.id), db)
    sent = payload.model_fields_set
    for field in (
        "school_name", "board", "class_name", "subject", "exam_name", "exam_type",
        "academic_year", "exam_date", "duration_minutes", "max_marks", "passing_marks",
        "language", "wizard_step", "difficulty_preset",
    ):
        if field in sent:
            setattr(paper, field, getattr(payload, field))

    if "difficulty_custom" in sent and payload.difficulty_custom is not None:
        paper.difficulty_custom = json.dumps(payload.difficulty_custom)
    if "bloom_distribution" in sent and payload.bloom_distribution is not None:
        paper.bloom_distribution = json.dumps(payload.bloom_distribution)
    if "question_types" in sent and payload.question_types is not None:
        paper.question_types = json.dumps([q.model_dump() for q in payload.question_types])
    if "generation_rules" in sent and payload.generation_rules is not None:
        paper.generation_rules = json.dumps(payload.generation_rules)

    await db.commit()
    await db.refresh(paper, attribute_names=["syllabus", "previous_papers", "questions"])
    return _paper_detail(paper)


@router.delete("/{paper_id}", status_code=status.HTTP_200_OK)
async def delete_paper(paper_id: str, current_user: CurrentUser, db: DB) -> dict:
    _require_teacher(current_user)
    paper = await _get_paper(paper_id, str(current_user.id), db)
    await db.delete(paper)
    await db.commit()
    return {"message": "Paper deleted."}


# ─── Syllabus upload ──────────────────────────────────────────────────────────

async def _remove_existing_syllabus(paper: GeneratedPaper, db: AsyncSession) -> None:
    if not paper.syllabus:
        return
    try:
        Path(paper.syllabus.file_path).unlink(missing_ok=True)
    except OSError:
        pass
    await db.delete(paper.syllabus)
    await db.flush()


async def _save_syllabus_content(
    paper: GeneratedPaper,
    db: AsyncSession,
    *,
    file: UploadFile | None,
    manual_text: str | None,
) -> SyllabusResponse:
    manual = (manual_text or "").strip()
    has_file = file is not None and bool((file.filename or "").strip())

    if not has_file and not manual:
        raise HTTPException(
            status_code=400,
            detail="Please upload a syllabus or paste the syllabus text.",
        )

    file_text = ""
    page_count = 1
    ext = "txt"
    original_filename = "manual_syllabus.txt"
    dest: Path | None = None

    if has_file:
        assert file is not None
        ext = _ext(file.filename or "")
        if ext not in _ALLOWED:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file type. Allowed: {', '.join(sorted(_ALLOWED))}",
            )
        content = await file.read()
        if len(content) == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        if len(content) > _MAX_BYTES:
            raise HTTPException(status_code=413, detail="File too large (max 100 MB).")

        _SYLLABI_DIR.mkdir(parents=True, exist_ok=True)
        stored = f"{paper.id}_syllabus_{uuid.uuid4().hex[:8]}.{ext}"
        dest = _SYLLABI_DIR / stored
        dest.write_bytes(content)
        original_filename = file.filename or stored

        try:
            file_text, page_count = await extract_text_from_file(dest, ext)
        except Exception as exc:
            dest.unlink(missing_ok=True)
            logger.exception("Syllabus extraction failed for paper %s", paper.id)
            raise HTTPException(
                status_code=422,
                detail=f"Could not extract text from the uploaded file. {exc}",
            ) from exc
    else:
        _SYLLABI_DIR.mkdir(parents=True, exist_ok=True)
        stored = f"{paper.id}_syllabus_{uuid.uuid4().hex[:8]}.txt"
        dest = _SYLLABI_DIR / stored
        dest.write_text(manual, encoding="utf-8")
        file_text = manual

    if has_file and manual:
        combined = f"{file_text}\n\n--- Additional syllabus context ---\n\n{manual}".strip()
    else:
        combined = (file_text or manual).strip()

    if not combined:
        if dest:
            dest.unlink(missing_ok=True)
        raise HTTPException(
            status_code=422,
            detail=(
                "No syllabus content could be extracted. "
                "Try pasting the text manually or upload a clearer file."
            ),
        )

    structure = extract_syllabus_structure(combined)

    await _remove_existing_syllabus(paper, db)

    syllabus = PaperSyllabus(
        id=str(uuid.uuid4()),
        paper_id=paper.id,
        original_filename=original_filename,
        file_path=str(dest),
        file_type=ext,
        page_count=page_count,
        ocr_text=combined[:500_000],
        extracted_structure=json.dumps(structure),
        status="completed",
    )
    db.add(syllabus)
    paper.syllabus_ready = True
    paper.wizard_step = max(paper.wizard_step, 2)
    await db.commit()

    return SyllabusResponse(
        id=syllabus.id,
        original_filename=syllabus.original_filename,
        file_type=syllabus.file_type,
        page_count=syllabus.page_count,
        status=syllabus.status,
        structure=SyllabusStructure(**structure),
    )


@router.post("/{paper_id}/syllabus", response_model=SyllabusResponse)
async def upload_syllabus(
    paper_id: str,
    current_user: CurrentUser,
    db: DB,
    file: UploadFile | None = File(None),
    manual_text: str | None = Form(None),
) -> SyllabusResponse:
    """Upload a syllabus file, paste text, or both (file is primary; text is extra context)."""
    _require_teacher(current_user)
    paper = await _get_paper(paper_id, str(current_user.id), db)
    return await _save_syllabus_content(paper, db, file=file, manual_text=manual_text)


@router.put("/{paper_id}/syllabus/manual", response_model=SyllabusResponse)
async def submit_manual_syllabus(
    paper_id: str,
    payload: SyllabusManualSubmit,
    current_user: CurrentUser,
    db: DB,
) -> SyllabusResponse:
    """Submit paste-only syllabus (JSON alternative to multipart upload)."""
    _require_teacher(current_user)
    paper = await _get_paper(paper_id, str(current_user.id), db)
    return await _save_syllabus_content(paper, db, file=None, manual_text=payload.manual_text)


# ─── Previous papers ──────────────────────────────────────────────────────────

@router.post("/{paper_id}/previous-papers", response_model=PreviousPaperResponse)
async def upload_previous_paper(
    paper_id: str,
    current_user: CurrentUser,
    db: DB,
    file: UploadFile = File(...),
) -> PreviousPaperResponse:
    _require_teacher(current_user)
    paper = await _get_paper(paper_id, str(current_user.id), db)
    ext = _ext(file.filename or "")
    if ext not in _ALLOWED:
        raise HTTPException(status_code=400, detail=f"Unsupported type.")

    content = await file.read()
    if len(content) > _MAX_BYTES:
        raise HTTPException(status_code=413, detail="File too large.")

    _PREV_DIR.mkdir(parents=True, exist_ok=True)
    stored = f"{paper_id}_prev_{uuid.uuid4().hex[:8]}.{ext}"
    dest = _PREV_DIR / stored
    dest.write_bytes(content)

    text, pages = await extract_text_from_file(dest, ext)
    pattern = analyze_paper_pattern(text)

    prev = PaperPreviousYear(
        id=str(uuid.uuid4()),
        paper_id=paper.id,
        original_filename=file.filename or stored,
        file_path=str(dest),
        file_type=ext,
        page_count=pages,
        ocr_text=None,
        pattern_analysis=json.dumps(pattern),
        status="completed",
    )
    db.add(prev)
    paper.wizard_step = max(paper.wizard_step, 3)
    await db.commit()

    return PreviousPaperResponse(
        id=prev.id,
        original_filename=prev.original_filename,
        file_type=prev.file_type,
        page_count=prev.page_count,
        status=prev.status,
        pattern=PaperPatternAnalysis(**pattern),
    )


@router.delete("/{paper_id}/previous-papers/{prev_id}", status_code=status.HTTP_200_OK)
async def delete_previous_paper(
    paper_id: str, prev_id: str, current_user: CurrentUser, db: DB,
) -> dict:
    _require_teacher(current_user)
    await _get_paper(paper_id, str(current_user.id), db)
    result = await db.execute(
        select(PaperPreviousYear).where(
            PaperPreviousYear.id == prev_id,
            PaperPreviousYear.paper_id == paper_id,
        )
    )
    prev = result.scalar_one_or_none()
    if not prev:
        raise HTTPException(status_code=404, detail="Previous paper not found.")
    try:
        Path(prev.file_path).unlink(missing_ok=True)
    except OSError:
        pass
    await db.delete(prev)
    await db.commit()
    return {"message": "Removed."}


# ─── Blueprint ────────────────────────────────────────────────────────────────

@router.put("/{paper_id}/blueprint", response_model=PaperDetailResponse)
async def update_blueprint(
    paper_id: str,
    payload: BlueprintUpdate,
    current_user: CurrentUser,
    db: DB,
) -> PaperDetailResponse:
    _require_teacher(current_user)
    paper = await _get_paper(paper_id, str(current_user.id), db)
    paper.difficulty_preset = payload.difficulty_preset
    if payload.difficulty_custom:
        paper.difficulty_custom = json.dumps(payload.difficulty_custom)
    if payload.bloom_distribution:
        paper.bloom_distribution = json.dumps(payload.bloom_distribution)
    paper.question_types = json.dumps([q.model_dump() for q in payload.question_types])
    paper.wizard_step = max(paper.wizard_step, 4)
    await db.commit()
    await db.refresh(paper, attribute_names=["syllabus", "previous_papers", "questions"])
    return _paper_detail(paper)


# ─── Generate ─────────────────────────────────────────────────────────────────

@router.post("/{paper_id}/generate", response_model=GenerateResponse)
async def generate_paper(
    paper_id: str,
    current_user: CurrentUser,
    db: DB,
    body: GenerateRequest | None = None,
) -> GenerateResponse:
    _require_teacher(current_user)
    paper = await _get_paper(paper_id, str(current_user.id), db)

    if not paper.syllabus_ready or not paper.syllabus:
        raise HTTPException(
            status_code=422,
            detail="Latest syllabus is required before generating a paper.",
        )

    structure = parse_json_field(paper.syllabus.extracted_structure, {"units": [], "raw_topic_list": []})
    patterns = [
        parse_json_field(p.pattern_analysis, {})
        for p in (paper.previous_papers or [])
    ]
    merged_pattern = merge_patterns([p for p in patterns if p]) if patterns else None

    body = body or GenerateRequest()
    regen_idx = None
    if body.question_id:
        for i, q in enumerate(sorted(paper.questions or [], key=lambda x: x.sort_order)):
            if q.id == body.question_id:
                regen_idx = i
                break

    paper.status = "generating"
    await db.flush()

    rows = await generate_paper_questions(
        paper, structure, merged_pattern,
        regenerate_question_index=regen_idx,
    )

    if body.regenerate_all or not body.question_id:
        await db.execute(
            sa_delete(GeneratedPaperQuestion).where(GeneratedPaperQuestion.paper_id == paper.id)
        )
        for row in rows:
            db.add(GeneratedPaperQuestion(
                id=str(uuid.uuid4()),
                paper_id=paper.id,
                version_number=paper.current_version,
                **{k: v for k, v in row.items() if k != "keywords"},
                keywords=json.dumps(row.get("keywords", [])) if row.get("keywords") else None,
            ))
    elif body.question_id and rows:
        row = rows[0]
        result = await db.execute(
            select(GeneratedPaperQuestion).where(GeneratedPaperQuestion.id == body.question_id)
        )
        existing = result.scalar_one_or_none()
        if existing:
            existing.question_text = row["question_text"]
            existing.correct_answer = row.get("correct_answer")
            existing.model_answer = row.get("model_answer")
            existing.marking_scheme = row.get("marking_scheme")
            existing.keywords = json.dumps(row.get("keywords", [])) if row.get("keywords") else None
            existing.difficulty = row.get("difficulty", "medium")
            existing.topic = row.get("topic")

    paper.status = "ready"
    paper.wizard_step = max(paper.wizard_step, 6)
    paper.current_version += 1
    await _save_version_snapshot(paper, db, label="After generation")
    await db.commit()

    return GenerateResponse(
        paper_id=paper.id,
        questions_created=len(rows),
        message=f"Generated {len(rows)} original question(s) from syllabus.",
    )


# ─── Questions CRUD (autosave) ─────────────────────────────────────────────────

@router.put("/{paper_id}/questions", response_model=PaperDetailResponse)
async def save_questions(
    paper_id: str,
    payload: QuestionsUpdate,
    current_user: CurrentUser,
    db: DB,
) -> PaperDetailResponse:
    _require_teacher(current_user)
    paper = await _get_paper(paper_id, str(current_user.id), db)
    await db.execute(
        sa_delete(GeneratedPaperQuestion).where(GeneratedPaperQuestion.paper_id == paper.id)
    )
    for i, q in enumerate(payload.questions):
        db.add(GeneratedPaperQuestion(
            id=q.id or str(uuid.uuid4()),
            paper_id=paper.id,
            question_number=q.question_number,
            section=q.section,
            question_type=q.question_type,
            question_text=q.question_text,
            correct_answer=q.correct_answer,
            model_answer=q.model_answer,
            marking_scheme=q.marking_scheme,
            keywords=json.dumps(q.keywords) if q.keywords else None,
            bloom_level=q.bloom_level,
            difficulty=q.difficulty,
            unit=q.unit,
            chapter=q.chapter,
            topic=q.topic,
            max_marks=q.max_marks,
            estimated_minutes=q.estimated_minutes,
            sort_order=q.sort_order or i + 1,
            version_number=paper.current_version,
        ))
    paper.wizard_step = max(paper.wizard_step, 7)
    await db.commit()
    await db.refresh(paper, attribute_names=["syllabus", "previous_papers", "questions"])
    return _paper_detail(paper)


# ─── Quality check ────────────────────────────────────────────────────────────

@router.post("/{paper_id}/quality-check", response_model=QualityCheckResult)
async def quality_check(paper_id: str, current_user: CurrentUser, db: DB) -> QualityCheckResult:
    _require_teacher(current_user)
    paper = await _get_paper(paper_id, str(current_user.id), db)
    structure = parse_json_field(
        paper.syllabus.extracted_structure if paper.syllabus else None,
        {"units": [], "raw_topic_list": []},
    )
    patterns = [parse_json_field(p.pattern_analysis, {}) for p in (paper.previous_papers or [])]
    merged = merge_patterns([p for p in patterns if p]) if patterns else None

    result = run_quality_check(paper, paper.questions or [], structure, merged)
    paper.quality_score = result["score"]
    paper.quality_report = json.dumps(result)
    paper.wizard_step = max(paper.wizard_step, 8)
    await db.commit()
    return QualityCheckResult(**result)


# ─── Save as Exam ─────────────────────────────────────────────────────────────

@router.post("/{paper_id}/save-as-exam", response_model=SaveAsExamResponse)
async def save_as_exam(paper_id: str, current_user: CurrentUser, db: DB) -> SaveAsExamResponse:
    _require_teacher(current_user)
    paper = await _get_paper(paper_id, str(current_user.id), db)
    if not paper.questions:
        raise HTTPException(status_code=422, detail="No questions to save.")

    exam = Exam(
        id=str(uuid.uuid4()),
        teacher_id=str(current_user.id),
        exam_name=paper.exam_name,
        subject=paper.subject,
        class_name=paper.class_name,
        total_marks=paper.max_marks,
        academic_year=paper.academic_year,
        instructions=f"Generated by AI Exam Paper Generator. Board: {paper.board}. Type: {paper.exam_type}.",
        status="ready",
        pipeline_stage="ready",
        ocr_status="completed",
    )
    db.add(exam)
    await db.flush()

    for q in sorted(paper.questions, key=lambda x: x.sort_order):
        db.add(ExamQuestion(
            id=str(uuid.uuid4()),
            exam_id=exam.id,
            question_number=q.question_number,
            question_text=q.question_text,
            correct_answer=q.correct_answer or q.model_answer or "",
            max_marks=q.max_marks,
            keywords=q.keywords,
            difficulty=q.difficulty,
            topic=q.topic,
            chapter=q.chapter,
            page_number=q.question_number,
        ))

    paper.linked_exam_id = exam.id
    paper.status = "published"
    await db.commit()
    return SaveAsExamResponse(exam_id=exam.id, message="Saved as exam. Ready for AI evaluation.")


# ─── Export PDF ───────────────────────────────────────────────────────────────

@router.get("/{paper_id}/export/pdf")
async def export_pdf(paper_id: str, current_user: CurrentUser, db: DB):
    _require_teacher(current_user)
    paper = await _get_paper(paper_id, str(current_user.id), db)
    if not paper.questions:
        raise HTTPException(status_code=422, detail="No questions to export.")

    try:
        from reportlab.lib.pagesizes import A4  # noqa: PLC0415
        from reportlab.pdfgen import canvas  # noqa: PLC0415
    except ImportError as exc:
        raise HTTPException(status_code=500, detail="PDF export unavailable.") from exc

    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    y = height - 50
    c.setFont("Helvetica-Bold", 14)
    c.drawString(50, y, paper.exam_name[:80])
    y -= 20
    c.setFont("Helvetica", 10)
    c.drawString(50, y, f"{paper.subject} | Class {paper.class_name} | {paper.max_marks} marks")
    y -= 30
    c.setFont("Helvetica", 11)
    for q in sorted(paper.questions, key=lambda x: x.sort_order):
        if y < 80:
            c.showPage()
            y = height - 50
        text = f"Q{q.question_number}. [{q.max_marks} marks] {q.question_text[:200]}"
        c.drawString(50, y, text[:100])
        y -= 16
        if len(text) > 100:
            c.drawString(60, y, text[100:200])
            y -= 16
        y -= 8
    c.save()
    buf.seek(0)
    filename = f"{paper.exam_name.replace(' ', '_')}.pdf"
    return StreamingResponse(
        buf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ─── Versions ─────────────────────────────────────────────────────────────────

@router.get("/{paper_id}/versions", response_model=list[VersionItem])
async def list_versions(paper_id: str, current_user: CurrentUser, db: DB) -> list[VersionItem]:
    _require_teacher(current_user)
    await _get_paper(paper_id, str(current_user.id), db)
    result = await db.execute(
        select(GeneratedPaperVersion)
        .where(GeneratedPaperVersion.paper_id == paper_id)
        .order_by(GeneratedPaperVersion.version_number.desc())
    )
    return [
        VersionItem(
            id=v.id,
            version_number=v.version_number,
            label=v.label,
            created_at=v.created_at,
        )
        for v in result.scalars().all()
    ]
