"""
services/topic_analytics_service.py

Weak-topic analytics: detect sub-50% questions, persist per-question rows,
and maintain cumulative per-student topic statistics.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Optional

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from models.evaluation_job import EvaluationJob
from models.exam import Exam, ExamQuestion
from models.manual_evaluation import ManualEvaluation
from models.topic_analytics import StudentTopicStat, TopicQuestionResult

logger = logging.getLogger("toppergrade.services.topic_analytics")

WEAK_THRESHOLD_PCT = 50.0
STRONG_THRESHOLD_PCT = 70.0


def student_key_from(name: Optional[str], roll: Optional[str]) -> str:
    roll_s = (roll or "").strip().lower()
    name_s = (name or "").strip().lower()
    if roll_s:
        return f"roll:{roll_s}"
    if name_s:
        return f"name:{name_s}"
    return "unknown"


def _first_keyword(keywords_raw: Optional[str]) -> Optional[str]:
    if not keywords_raw:
        return None
    try:
        parsed = json.loads(keywords_raw)
        if isinstance(parsed, list) and parsed:
            return str(parsed[0]).strip()
    except (json.JSONDecodeError, TypeError):
        pass
    parts = [p.strip() for p in keywords_raw.split(",") if p.strip()]
    return parts[0] if parts else None


def resolve_question_metadata(
    *,
    question_number: int,
    exam: Optional[Exam],
    exam_question: Optional[ExamQuestion],
    subject_fallback: str = "Unknown",
) -> tuple[str, str, str]:
    """Return (subject, chapter, topic) for a question."""
    subject = subject_fallback or "Unknown"
    if exam and exam.subject:
        subject = exam.subject
    elif exam_question and exam_question.exam and exam_question.exam.subject:
        subject = exam_question.exam.subject

    chapter = "General"
    topic = f"Question {question_number}"

    if exam_question:
        if getattr(exam_question, "chapter", None):
            chapter = str(exam_question.chapter).strip() or chapter
        if getattr(exam_question, "topic", None):
            topic = str(exam_question.topic).strip() or topic
        elif getattr(exam_question, "question_text", None):
            topic = str(exam_question.question_text).strip()[:120] or topic
        elif exam_question.notes:
            topic = exam_question.notes.strip()[:120] or topic
        else:
            kw = _first_keyword(exam_question.keywords)
            if kw:
                topic = kw

    return subject, chapter, topic


def _question_accuracy(awarded: float, max_marks: float) -> float:
    if max_marks <= 0:
        return 0.0
    return round(float(awarded) / float(max_marks) * 100, 1)


async def _load_exam_context(
    db: AsyncSession,
    exam_id: Optional[str],
) -> tuple[Optional[Exam], dict[int, ExamQuestion]]:
    if not exam_id:
        return None, {}
    result = await db.execute(sa.select(Exam).where(Exam.id == exam_id))
    exam = result.scalar_one_or_none()
    if not exam:
        return None, {}
    await db.refresh(exam, attribute_names=["questions"])
    qmap = {q.question_number: q for q in exam.questions}
    return exam, qmap


def _rows_from_manual_questions(
    manual: ManualEvaluation,
    exam: Optional[Exam],
    qmap: dict[int, ExamQuestion],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for q in manual.questions or []:
        num = int(q.get("number") or q.get("question_number") or 0)
        if not num:
            continue
        awarded = float(q.get("awarded") if q.get("awarded") is not None else q.get("awarded_marks") or 0)
        max_m = float(q.get("max_marks") or 0)
        eq = qmap.get(num)
        subject, chapter, topic = resolve_question_metadata(
            question_number=num,
            exam=exam,
            exam_question=eq,
            subject_fallback=manual.subject or "Unknown",
        )
        if q.get("topic"):
            topic = str(q["topic"])
        if q.get("chapter"):
            chapter = str(q["chapter"])
        acc = _question_accuracy(awarded, max_m)
        rows.append({
            "question_number": num,
            "subject": subject,
            "chapter": chapter,
            "topic": topic,
            "awarded": awarded,
            "max_marks": max_m,
            "accuracy_pct": acc,
            "is_weak": acc < WEAK_THRESHOLD_PCT,
        })
    return rows


def _rows_from_ai_questions(
    job: EvaluationJob,
    exam: Optional[Exam],
    qmap: dict[int, ExamQuestion],
    subject_fallback: str,
) -> list[dict[str, Any]]:
    if not job.question_results:
        return []
    try:
        parsed = json.loads(job.question_results)
    except (json.JSONDecodeError, TypeError):
        return []

    rows: list[dict[str, Any]] = []
    for q in parsed:
        num = int(q.get("question_number") or 0)
        if not num:
            continue
        awarded = float(q.get("awarded_marks") if q.get("awarded_marks") is not None else q.get("awarded") or 0)
        max_m = float(q.get("max_marks") or 0)
        eq = qmap.get(num)
        subject, chapter, topic = resolve_question_metadata(
            question_number=num,
            exam=exam,
            exam_question=eq,
            subject_fallback=subject_fallback or getattr(job, "subject", None) or "Unknown",
        )
        acc = _question_accuracy(awarded, max_m)
        rows.append({
            "question_number": num,
            "subject": subject,
            "chapter": chapter,
            "topic": topic,
            "awarded": awarded,
            "max_marks": max_m,
            "accuracy_pct": acc,
            "is_weak": acc < WEAK_THRESHOLD_PCT,
        })
    return rows


async def _replace_question_results(
    db: AsyncSession,
    *,
    teacher_id: str,
    manual_evaluation_id: Optional[str],
    evaluation_job_id: Optional[str],
    sheet_id: Optional[str],
    student_name: Optional[str],
    roll_number: Optional[str],
    exam_id: Optional[str],
    evaluated_at: datetime,
    question_rows: list[dict[str, Any]],
) -> None:
    sk = student_key_from(student_name, roll_number)

    if manual_evaluation_id:
        await db.execute(
            sa.delete(TopicQuestionResult).where(
                TopicQuestionResult.manual_evaluation_id == manual_evaluation_id,
            )
        )
    elif evaluation_job_id:
        await db.execute(
            sa.delete(TopicQuestionResult).where(
                TopicQuestionResult.evaluation_job_id == evaluation_job_id,
            )
        )

    for row in question_rows:
        db.add(TopicQuestionResult(
            id=str(uuid.uuid4()),
            teacher_id=teacher_id,
            manual_evaluation_id=manual_evaluation_id,
            evaluation_job_id=evaluation_job_id,
            sheet_id=sheet_id,
            student_key=sk,
            student_name=student_name,
            roll_number=roll_number,
            exam_id=exam_id,
            subject=row["subject"],
            chapter=row["chapter"],
            topic=row["topic"],
            question_number=row["question_number"],
            awarded=row["awarded"],
            max_marks=row["max_marks"],
            accuracy_pct=row["accuracy_pct"],
            is_weak=row["is_weak"],
            evaluated_at=evaluated_at,
        ))


async def _rebuild_student_topic_stats(
    db: AsyncSession,
    teacher_id: str,
    student_key: str,
) -> None:
    """Recompute cumulative stats for one student from all their question rows."""
    result = await db.execute(
        sa.select(TopicQuestionResult)
        .where(
            TopicQuestionResult.teacher_id == teacher_id,
            TopicQuestionResult.student_key == student_key,
        )
        .order_by(TopicQuestionResult.evaluated_at.asc())
    )
    all_rows = list(result.scalars().all())
    if not all_rows:
        await db.execute(
            sa.delete(StudentTopicStat).where(
                StudentTopicStat.teacher_id == teacher_id,
                StudentTopicStat.student_key == student_key,
            )
        )
        return

    groups: dict[tuple[str, str, str], list[TopicQuestionResult]] = defaultdict(list)
    for r in all_rows:
        groups[(r.subject, r.chapter, r.topic)].append(r)

    await db.execute(
        sa.delete(StudentTopicStat).where(
            StudentTopicStat.teacher_id == teacher_id,
            StudentTopicStat.student_key == student_key,
        )
    )

    sample = all_rows[-1]
    for (subject, chapter, topic), rows in groups.items():
        weak_count = sum(1 for r in rows if r.is_weak)
        attempt_count = len(rows)
        total_awarded = round(sum(r.awarded for r in rows), 2)
        total_max = round(sum(r.max_marks for r in rows), 2)
        accuracy = _question_accuracy(total_awarded, total_max)

        eval_times = sorted({r.evaluated_at for r in rows})
        previous_accuracy: Optional[float] = None
        improvement_delta = 0.0
        if len(eval_times) >= 2:
            mid = eval_times[len(eval_times) // 2]
            older = [r for r in rows if r.evaluated_at < mid]
            newer = [r for r in rows if r.evaluated_at >= mid]
            if older and newer:
                old_acc = _question_accuracy(sum(r.awarded for r in older), sum(r.max_marks for r in older))
                new_acc = _question_accuracy(sum(r.awarded for r in newer), sum(r.max_marks for r in newer))
                previous_accuracy = old_acc
                improvement_delta = round(new_acc - old_acc, 1)

        db.add(StudentTopicStat(
            id=str(uuid.uuid4()),
            teacher_id=teacher_id,
            student_key=student_key,
            student_name=sample.student_name,
            roll_number=sample.roll_number,
            subject=subject,
            chapter=chapter,
            topic=topic,
            weak_count=weak_count,
            attempt_count=attempt_count,
            total_awarded=total_awarded,
            total_max=total_max,
            accuracy_pct=accuracy,
            previous_accuracy_pct=previous_accuracy,
            improvement_delta=improvement_delta,
        ))


async def ensure_topic_analytics_populated(
    db: AsyncSession,
    teacher_id: str,
) -> None:
    """One-time backfill when dashboard is opened and stats table is empty."""
    cnt = int(
        (await db.execute(
            sa.select(sa.func.count()).select_from(StudentTopicStat)
            .where(StudentTopicStat.teacher_id == teacher_id)
        )).scalar() or 0
    )
    if cnt > 0:
        return

    from models.answer_sheet import AnswerSheet  # noqa: PLC0415

    result = await db.execute(
        sa.select(ManualEvaluation)
        .join(AnswerSheet, ManualEvaluation.sheet_id == AnswerSheet.id)
        .where(AnswerSheet.user_id == teacher_id)
        .where(ManualEvaluation.questions.isnot(None))
    )
    for manual in result.scalars().all():
        if not manual.questions:
            continue
        try:
            await refresh_topic_analytics_for_manual(manual, db)
        except Exception:
            logger.exception(
                "ensure_topic_analytics_populated: failed manual=%s", manual.id,
            )
    await db.flush()


async def refresh_topic_analytics_for_manual(
    manual: ManualEvaluation,
    db: AsyncSession,
) -> None:
    """Rebuild topic analytics after manual evaluation save or AI sync."""
    teacher_id = manual.teacher_id
    if not teacher_id and manual.sheet_id:
        from models.answer_sheet import AnswerSheet  # noqa: PLC0415
        sheet = await db.get(AnswerSheet, manual.sheet_id)
        if sheet:
            teacher_id = sheet.user_id
            manual.teacher_id = teacher_id

    if not teacher_id or not manual.questions:
        return

    old_sk_result = await db.execute(
        sa.select(TopicQuestionResult.student_key)
        .where(TopicQuestionResult.manual_evaluation_id == manual.id)
        .limit(1)
    )
    old_sk = old_sk_result.scalar_one_or_none()

    exam, qmap = await _load_exam_context(db, manual.exam_id)
    question_rows = _rows_from_manual_questions(manual, exam, qmap)
    if not question_rows:
        return

    sk = student_key_from(manual.student_name, manual.roll_number)
    evaluated_at = manual.updated_at or datetime.now(timezone.utc)

    await _replace_question_results(
        db,
        teacher_id=str(teacher_id),
        manual_evaluation_id=manual.id,
        evaluation_job_id=manual.evaluation_job_id,
        sheet_id=manual.sheet_id,
        student_name=manual.student_name,
        roll_number=manual.roll_number,
        exam_id=manual.exam_id,
        evaluated_at=evaluated_at,
        question_rows=question_rows,
    )
    await _rebuild_student_topic_stats(db, str(teacher_id), sk)
    if old_sk and old_sk != sk:
        await _rebuild_student_topic_stats(db, str(teacher_id), old_sk)
    await db.flush()

    logger.info(
        "refresh_topic_analytics_for_manual: manual=%s student=%s questions=%d weak=%d",
        manual.id, sk, len(question_rows),
        sum(1 for r in question_rows if r["is_weak"]),
    )


async def refresh_topic_analytics_for_job(
    job: EvaluationJob,
    db: AsyncSession,
    *,
    manual: Optional[ManualEvaluation] = None,
) -> None:
    """Rebuild topic analytics from an AI evaluation job."""
    if manual:
        await refresh_topic_analytics_for_manual(manual, db)
        return

    if not job.question_results:
        return

    exam, qmap = await _load_exam_context(db, job.exam_id)
    subject = getattr(job, "subject", None) or (exam.subject if exam else "Unknown")
    question_rows = _rows_from_ai_questions(job, exam, qmap, subject)
    if not question_rows:
        return

    sk = student_key_from(job.student_name, job.student_roll)
    evaluated_at = job.updated_at or datetime.now(timezone.utc)

    await _replace_question_results(
        db,
        teacher_id=str(job.teacher_id),
        manual_evaluation_id=job.manual_evaluation_id,
        evaluation_job_id=job.id,
        sheet_id=job.sheet_id,
        student_name=job.student_name,
        roll_number=job.student_roll,
        exam_id=job.exam_id,
        evaluated_at=evaluated_at,
        question_rows=question_rows,
    )
    await _rebuild_student_topic_stats(db, str(job.teacher_id), sk)
    await db.flush()

    logger.info(
        "refresh_topic_analytics_for_job: job=%s student=%s questions=%d",
        job.id, sk, len(question_rows),
    )


async def build_class_topic_analytics(
    db: AsyncSession,
    teacher_id: str,
    *,
    student_key: Optional[str] = None,
) -> dict[str, Any]:
    """Aggregate topic analytics for dashboard (class-wide or one student)."""
    stmt = sa.select(StudentTopicStat).where(StudentTopicStat.teacher_id == teacher_id)
    if student_key:
        stmt = stmt.where(StudentTopicStat.student_key == student_key)
    stats = list((await db.execute(stmt)).scalars().all())

    if not stats:
        return {
            "most_incorrect_topic": None,
            "most_incorrect_count": 0,
            "most_improved_topic": None,
            "most_improved_delta": 0.0,
            "average_topic_accuracy_pct": 0.0,
            "weak_topics": [],
            "strong_topics": [],
            "improvement_trend": [],
            "students": [],
        }

    topic_weak: dict[str, int] = defaultdict(int)
    topic_accuracy: dict[str, list[float]] = defaultdict(list)
    topic_improvement: dict[str, float] = {}

    for s in stats:
        key = s.topic
        topic_weak[key] += s.weak_count
        topic_accuracy[key].append(s.accuracy_pct)
        if s.improvement_delta:
            topic_improvement[key] = topic_improvement.get(key, 0.0) + s.improvement_delta

    most_incorrect_topic = max(topic_weak, key=topic_weak.get) if topic_weak else None
    most_incorrect_count = topic_weak.get(most_incorrect_topic or "", 0)

    most_improved_topic = None
    most_improved_delta = 0.0
    if topic_improvement:
        most_improved_topic = max(topic_improvement, key=topic_improvement.get)
        most_improved_delta = round(topic_improvement[most_improved_topic], 1)

    all_accuracies = [s.accuracy_pct for s in stats if s.total_max > 0]
    avg_accuracy = round(sum(all_accuracies) / len(all_accuracies), 1) if all_accuracies else 0.0

    weak_topics = sorted(
        [
            {
                "topic": t,
                "subject": next((s.subject for s in stats if s.topic == t), "Unknown"),
                "chapter": next((s.chapter for s in stats if s.topic == t), "General"),
                "weak_count": c,
            }
            for t, c in topic_weak.items() if c > 0
        ],
        key=lambda x: -x["weak_count"],
    )[:15]

    strong_topics = sorted(
        [
            {
                "topic": t,
                "subject": next((s.subject for s in stats if s.topic == t), "Unknown"),
                "accuracy_pct": round(sum(topic_accuracy[t]) / len(topic_accuracy[t]), 1),
            }
            for t in topic_accuracy
            if sum(topic_accuracy[t]) / len(topic_accuracy[t]) >= STRONG_THRESHOLD_PCT
        ],
        key=lambda x: -x["accuracy_pct"],
    )[:15]

    improvement_trend = sorted(
        [
            {"topic": t, "delta_pct": round(d, 1)}
            for t, d in topic_improvement.items()
        ],
        key=lambda x: -x["delta_pct"],
    )[:15]

    students_map: dict[str, list[StudentTopicStat]] = defaultdict(list)
    for s in stats:
        students_map[s.student_key].append(s)

    students = []
    for sk, sstats in students_map.items():
        label = sstats[0].student_name or sstats[0].roll_number or "Unknown Student"
        students.append({
            "student_key": sk,
            "student_name": label,
            "roll_number": sstats[0].roll_number,
            "topics": sorted(
                [
                    {
                        "topic": x.topic,
                        "subject": x.subject,
                        "chapter": x.chapter,
                        "weak_count": x.weak_count,
                        "accuracy_pct": x.accuracy_pct,
                    }
                    for x in sstats if x.weak_count > 0
                ],
                key=lambda x: -x["weak_count"],
            ),
        })

    return {
        "most_incorrect_topic": most_incorrect_topic,
        "most_incorrect_count": most_incorrect_count,
        "most_improved_topic": most_improved_topic,
        "most_improved_delta": most_improved_delta,
        "average_topic_accuracy_pct": avg_accuracy,
        "weak_topics": weak_topics,
        "strong_topics": strong_topics,
        "improvement_trend": improvement_trend,
        "students": students,
    }
