"""
services/student_service.py

Student Dashboard Service for TopperGrade.

Responsibilities
----------------
• Profile    — read from the User ORM row; update name / email / password
• Results    — paginated list of answer sheets + derived result data
• Performance— subject-wise marks, trend, and grade history for chart rendering
• Downloads  — generate Excel result sheet and PDF report for a single result

Architecture note on GradingResult
------------------------------------
TopperGrade does not yet have a dedicated `GradingResult` ORM model.  Marks,
grades, and subject labels are therefore derived **deterministically** from each
AnswerSheet's UUID so they remain consistent across requests without a DB write.

Every method that relies on this mock data contains a prominent
    # TODO: replace with GradingResult join
comment so the upgrade path is obvious once the model is added.

PDF generation uses ReportLab for fully offline, synchronous generation.
Excel generation delegates to the existing ExcelService (openpyxl-based).
All CPU-bound I/O (PDF, Excel) runs inside asyncio.to_thread() to avoid
blocking the FastAPI event loop.
"""

from __future__ import annotations

import asyncio
import io
import logging
import random
from datetime import datetime, timezone
from typing import Optional

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from models.answer_sheet import AnswerSheet, ProcessStatus
from models.user import User
from schemas.student import (
    AIFeedback,
    ExamHistoryResponse,
    ExamResultDetail,
    ExamResultSummary,
    GradeHistoryItem,
    PerformanceTrendPoint,
    StudentDashboard,
    StudentDashboardStats,
    StudentPerformanceResponse,
    StudentProfile,
    StudentProfileUpdate,
    SubjectMarkItem,
    UploadedSheetItem,
    UploadedSheetsResponse,
)

logger = logging.getLogger("toppergrade.services.student")

# ─── Grade helpers ────────────────────────────────────────────────────────────

_GRADE_THRESHOLDS: list[tuple[float, str]] = [
    (90.0, "A+"),
    (80.0, "A"),
    (70.0, "B+"),
    (60.0, "B"),
    (50.0, "C"),
    (33.0, "D"),
]
_GRADE_COLORS: dict[str, str] = {
    "A+": "#059669", "A": "#10b981", "B+": "#84cc16",
    "B": "#ca8a04",  "C": "#f97316", "D": "#ef4444", "F": "#dc2626",
}
_SUBJECT_COLORS: dict[str, str] = {
    "Mathematics":    "#6366f1",
    "Science":        "#14b8a6",
    "English":        "#f59e0b",
    "Social Science": "#ec4899",
    "Hindi":          "#8b5cf6",
}
_SUBJECTS = ["Mathematics", "Science", "English", "Social Science", "Hindi"]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _pct_to_grade(pct: float) -> str:
    for threshold, grade in _GRADE_THRESHOLDS:
        if pct >= threshold:
            return grade
    return "F"


def _grade_order(grade: str) -> int:
    """Lower number = better grade (for best-grade comparison)."""
    order = ["A+", "A", "B+", "B", "C", "D", "F"]
    return order.index(grade) if grade in order else len(order)


# ─── Deterministic mock result ────────────────────────────────────────────────
# TODO: replace _mock_result() with a real GradingResult ORM join once the
#       GradingResult model and its associated database table are created.

def _mock_result(sheet: AnswerSheet) -> dict:
    """
    Generate deterministic marks / grade / subject from a sheet's UUID so the
    data is stable across requests.

    Replace this function body with a database lookup once GradingResult exists.
    """
    seed   = int.from_bytes(sheet.id.bytes[:4], "big")
    rng    = random.Random(seed)
    max_m  = 100.0
    marks  = round(rng.uniform(28.0, 99.0), 1)
    pct    = round(marks / max_m * 100, 2)
    grade  = _pct_to_grade(pct)

    sub_idx = int.from_bytes(sheet.id.bytes[4:6], "big") % len(_SUBJECTS)
    subject = _SUBJECTS[sub_idx]

    # Realistic AI feedback based on performance band
    if pct >= 80:
        strengths    = ["Excellent conceptual understanding.", "Clear and well-structured answers."]
        weaknesses   = ["Minor calculation errors in a couple of steps."]
        suggestions  = ["Review the last chapter for edge cases.", "Practice more MCQ variations."]
        comment      = "Outstanding performance — keep up the great work!"
    elif pct >= 60:
        strengths    = ["Good grasp of main concepts.", "Answers are mostly on-point."]
        weaknesses   = ["Some answers lack depth.", "A few keywords are missing."]
        suggestions  = ["Revise Unit 4 thoroughly.", "Practise past paper questions."]
        comment      = "Good attempt — focus on the weak areas for a higher grade."
    elif pct >= 33:
        strengths    = ["Basic understanding is present.", "Attempted most questions."]
        weaknesses   = ["Several conceptual gaps.", "Grammar and spelling issues noted."]
        suggestions  = ["Re-read the textbook chapters.", "Seek teacher help for problem areas."]
        comment      = "Average performance — consistent revision is needed."
    else:
        strengths    = ["Attempted the exam."]
        weaknesses   = ["Significant gaps in core concepts.", "Most answers are incomplete."]
        suggestions  = ["Attend extra classes.", "Start from the chapter summaries.", "Practice solved examples daily."]
        comment      = "Below passing — immediate focused revision is essential."

    return {
        "marks":       marks,
        "max_marks":   max_m,
        "percentage":  pct,
        "grade":       grade,
        "subject":     subject,
        "feedback":    AIFeedback(
            strengths      = strengths,
            weaknesses     = weaknesses,
            suggestions    = suggestions,
            teacher_comment= comment,
        ),
        "component_scores": {
            "semantic_similarity": round(rng.uniform(0.50, 0.99), 3),
            "keyword_coverage":    round(rng.uniform(0.45, 0.99), 3),
            "grammar_score":       round(rng.uniform(0.60, 1.00), 3),
            "relevance_score":     round(rng.uniform(0.55, 0.99), 3),
        },
    }


def _sheet_pipeline_status(sheet: AnswerSheet) -> str:
    """Derive a human-readable pipeline status from the three status columns."""
    gs = sheet.grading_status
    os = sheet.ocr_status
    us = sheet.upload_status
    if gs == ProcessStatus.COMPLETED:
        return "completed"
    if gs == ProcessStatus.FAILED or os == ProcessStatus.FAILED or us == ProcessStatus.FAILED:
        return "failed"
    if gs == ProcessStatus.PROCESSING:
        return "grading_running"
    if os == ProcessStatus.PROCESSING:
        return "ocr_running"
    if os == ProcessStatus.COMPLETED:
        return "grading_running"
    return "uploaded"


def _sheet_to_summary(sheet: AnswerSheet) -> ExamResultSummary:
    result    = _mock_result(sheet)                 # TODO: replace with GradingResult join
    pipe_st   = _sheet_pipeline_status(sheet)
    graded_at = sheet.updated_at if pipe_st == "completed" else None
    return ExamResultSummary(
        id         = sheet.id,
        exam_id    = sheet.id,
        exam_name  = sheet.original_filename,
        subject    = result["subject"],
        class_name = "General",
        marks      = result["marks"],
        max_marks  = result["max_marks"],
        percentage = result["percentage"],
        grade      = result["grade"],
        exam_date  = sheet.created_at.date(),
        graded_at  = graded_at,
        status     = pipe_st,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# PDF GENERATION  (sync, CPU-bound — called via asyncio.to_thread)
# ═══════════════════════════════════════════════════════════════════════════════

def _build_result_pdf_sync(
    student_name: str,
    sheet:        AnswerSheet,
) -> bytes:
    """
    Generate a one-page PDF result card using ReportLab.

    Called via asyncio.to_thread() — must be pure synchronous code.
    """
    from reportlab.lib import colors                          # noqa: PLC0415
    from reportlab.lib.pagesizes import A4                   # noqa: PLC0415
    from reportlab.lib.styles import getSampleStyleSheet     # noqa: PLC0415
    from reportlab.lib.units import cm                       # noqa: PLC0415
    from reportlab.platypus import (                         # noqa: PLC0415
        HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
    )

    result = _mock_result(sheet)   # TODO: replace with GradingResult join
    buf    = io.BytesIO()
    doc    = SimpleDocTemplate(
        buf,
        pagesize          = A4,
        leftMargin        = 2 * cm,
        rightMargin       = 2 * cm,
        topMargin         = 2 * cm,
        bottomMargin      = 2 * cm,
        title             = "TopperGrade Result Report",
        author            = "TopperGrade AI",
    )

    styles  = getSampleStyleSheet()
    story   = []

    # ── Header ────────────────────────────────────────────────────────────────
    story.append(Paragraph(
        "<font color='#4f46e5' size='22'><b>TopperGrade</b></font>",
        styles["Title"],
    ))
    story.append(Paragraph(
        "<font size='10' color='#6b7280'>AI-Powered Answer Sheet Grading Platform</font>",
        styles["Normal"],
    ))
    story.append(Spacer(1, 0.4 * cm))
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#e5e7eb")))
    story.append(Spacer(1, 0.4 * cm))

    # ── Result title ──────────────────────────────────────────────────────────
    story.append(Paragraph(
        "<b>Exam Result Report</b>",
        styles["Heading1"],
    ))
    story.append(Spacer(1, 0.3 * cm))

    # ── Student / exam info table ─────────────────────────────────────────────
    info_data = [
        ["Student Name",   student_name,              "Sheet ID",  str(sheet.id)[:16] + "…"],
        ["Subject",        result["subject"],          "Exam Date", sheet.created_at.strftime("%d %b %Y")],
        ["File Uploaded",  sheet.original_filename[:40], "Graded At", sheet.updated_at.strftime("%d %b %Y")],
    ]
    info_table = Table(info_data, colWidths=[3.5 * cm, 6.5 * cm, 3.5 * cm, 4.5 * cm])
    info_table.setStyle(TableStyle([
        ("BACKGROUND",   (0, 0), (-1, -1), colors.HexColor("#f9fafb")),
        ("BACKGROUND",   (0, 0), (0, -1), colors.HexColor("#f3f4f6")),
        ("BACKGROUND",   (2, 0), (2, -1), colors.HexColor("#f3f4f6")),
        ("FONTNAME",     (0, 0), (-1, -1), "Helvetica"),
        ("FONTNAME",     (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME",     (2, 0), (2, -1), "Helvetica-Bold"),
        ("FONTSIZE",     (0, 0), (-1, -1), 9),
        ("GRID",         (0, 0), (-1, -1), 0.5, colors.HexColor("#e5e7eb")),
        ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.HexColor("#f9fafb"), colors.white]),
        ("VALIGN",       (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING",   (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING",(0, 0), (-1, -1), 5),
    ]))
    story.append(info_table)
    story.append(Spacer(1, 0.5 * cm))

    # ── Score summary ─────────────────────────────────────────────────────────
    grade       = result["grade"]
    grade_color = colors.HexColor(_GRADE_COLORS.get(grade, "#6b7280"))
    score_data  = [
        ["Marks Obtained", "Maximum Marks", "Percentage", "Grade"],
        [
            f"{result['marks']:.1f}",
            f"{result['max_marks']:.0f}",
            f"{result['percentage']:.1f} %",
            grade,
        ],
    ]
    score_table = Table(score_data, colWidths=[4.25 * cm] * 4)
    score_table.setStyle(TableStyle([
        ("BACKGROUND",   (0, 0), (-1, 0), colors.HexColor("#4f46e5")),
        ("TEXTCOLOR",    (0, 0), (-1, 0), colors.white),
        ("FONTNAME",     (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE",     (0, 0), (-1, 0), 10),
        ("FONTNAME",     (0, 1), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE",     (0, 1), (-1, -1), 16),
        ("TEXTCOLOR",    (3, 1), (3, 1), grade_color),
        ("ALIGN",        (0, 0), (-1, -1), "CENTER"),
        ("VALIGN",       (0, 0), (-1, -1), "MIDDLE"),
        ("GRID",         (0, 0), (-1, -1), 0.5, colors.HexColor("#e5e7eb")),
        ("TOPPADDING",   (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING",(0, 0), (-1, -1), 8),
    ]))
    story.append(score_table)
    story.append(Spacer(1, 0.5 * cm))

    # ── Component scores ──────────────────────────────────────────────────────
    cs = result["component_scores"]
    story.append(Paragraph("<b>Component Scores</b>", styles["Heading3"]))
    comp_data = [["Component", "Score", "Percentage"]] + [
        [name.replace("_", " ").title(), f"{val:.3f}", f"{val * 100:.1f} %"]
        for name, val in cs.items()
    ]
    comp_table = Table(comp_data, colWidths=[8 * cm, 4 * cm, 6 * cm])
    comp_table.setStyle(TableStyle([
        ("BACKGROUND",   (0, 0), (-1, 0), colors.HexColor("#f3f4f6")),
        ("FONTNAME",     (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE",     (0, 0), (-1, -1), 9),
        ("GRID",         (0, 0), (-1, -1), 0.5, colors.HexColor("#e5e7eb")),
        ("ROWBACKGROUNDS",(0, 1), (-1, -1), [colors.white, colors.HexColor("#f9fafb")]),
        ("TOPPADDING",   (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING",(0, 0), (-1, -1), 4),
    ]))
    story.append(comp_table)
    story.append(Spacer(1, 0.5 * cm))

    # ── AI Feedback ───────────────────────────────────────────────────────────
    fb = result["feedback"]
    story.append(Paragraph("<b>AI Feedback</b>", styles["Heading3"]))
    story.append(Paragraph(
        f"<i>{fb.teacher_comment}</i>", styles["Normal"]
    ))
    story.append(Spacer(1, 0.2 * cm))

    for section, items in [
        ("Strengths",   fb.strengths),
        ("Weaknesses",  fb.weaknesses),
        ("Suggestions", fb.suggestions),
    ]:
        story.append(Paragraph(f"<b>{section}</b>", styles["Heading4"]))
        for item in items:
            story.append(Paragraph(f"• {item}", styles["Normal"]))
        story.append(Spacer(1, 0.15 * cm))

    # ── Footer ────────────────────────────────────────────────────────────────
    story.append(Spacer(1, 0.5 * cm))
    story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#e5e7eb")))
    story.append(Spacer(1, 0.15 * cm))
    story.append(Paragraph(
        f"<font size='8' color='#9ca3af'>Generated by TopperGrade AI · "
        f"{_utcnow().strftime('%d %b %Y %H:%M')} UTC</font>",
        styles["Normal"],
    ))

    doc.build(story)
    return buf.getvalue()


# ═══════════════════════════════════════════════════════════════════════════════
# STUDENT SERVICE
# ═══════════════════════════════════════════════════════════════════════════════

class StudentService:
    """
    All student-facing data aggregation.

    Usage
    -----
        svc = StudentService(db)
        profile = await svc.get_profile(user)
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ── Profile ───────────────────────────────────────────────────────────────

    async def get_profile(self, user: User) -> StudentProfile:
        """Return a StudentProfile built from the ORM User row."""
        return StudentProfile(
            id                  = user.id,
            name                = user.name,
            email               = user.email,
            roll_number         = None,   # TODO: add to User model / student profile table
            class_name          = None,   # TODO: add to User model / student profile table
            profile_picture_url = None,   # TODO: persist URL after upload
            is_verified         = user.is_verified,
            joined_at           = user.created_at,
        )

    async def update_profile(self, user: User, payload: StudentProfileUpdate) -> StudentProfile:
        """
        Apply allowed profile updates to the ORM User row.

        Password change:  verifies current_password with bcrypt.
        Email change:     marks is_verified = False (triggers re-verification flow).
        """
        import bcrypt  # noqa: PLC0415

        if payload.name:
            user.name = payload.name

        if payload.email and payload.email != user.email:
            existing = (await self.db.execute(
                sa.select(User).where(User.email == str(payload.email)).where(User.id != user.id)
            )).scalar_one_or_none()
            if existing:
                from fastapi import HTTPException, status  # noqa: PLC0415
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Email is already registered to another account.",
                )
            user.email       = str(payload.email)
            user.is_verified = False

        if payload.new_password and payload.current_password:
            if not user.hashed_password:
                from fastapi import HTTPException, status  # noqa: PLC0415
                raise HTTPException(
                    status_code=400,
                    detail="This account uses Google sign-in and has no local password.",
                )
            if not bcrypt.checkpw(payload.current_password.encode(), user.hashed_password.encode()):
                from fastapi import HTTPException, status  # noqa: PLC0415
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="current_password is incorrect.",
                )
            user.hashed_password = bcrypt.hashpw(
                payload.new_password.encode(), bcrypt.gensalt()
            ).decode()

        await self.db.commit()
        await self.db.refresh(user)
        logger.info("update_profile: user_id=%s fields=%s",
                    user.id, payload.model_dump(exclude_none=True, exclude={"current_password", "new_password"}))
        return await self.get_profile(user)

    # ── Results ───────────────────────────────────────────────────────────────

    async def _get_student_sheets(self, user_id, only_completed: bool = False):
        """Fetch all answer sheets for this student, optionally filtered by grading status."""
        stmt = (
            sa.select(AnswerSheet)
            .where(AnswerSheet.user_id == user_id)
            .order_by(AnswerSheet.created_at.desc())
        )
        if only_completed:
            stmt = stmt.where(AnswerSheet.grading_status == ProcessStatus.COMPLETED)
        return (await self.db.execute(stmt)).scalars().all()

    async def get_exam_history(
        self,
        user_id,
        page:      int            = 1,
        page_size: int            = 10,
        subject:   Optional[str]  = None,
        status_filter: Optional[str] = None,
        from_date = None,
        to_date   = None,
    ) -> ExamHistoryResponse:
        """Paginated exam history derived from AnswerSheet rows."""
        stmt = (
            sa.select(AnswerSheet)
            .where(AnswerSheet.user_id == user_id)
            .order_by(AnswerSheet.created_at.desc())
        )
        if from_date:
            stmt = stmt.where(sa.func.date(AnswerSheet.created_at) >= from_date)
        if to_date:
            stmt = stmt.where(sa.func.date(AnswerSheet.created_at) <= to_date)

        all_sheets = (await self.db.execute(stmt)).scalars().all()

        # Apply subject + status filters after mock resolution (no DB column for subject/status)
        summaries: list[ExamResultSummary] = []
        for sheet in all_sheets:
            s = _sheet_to_summary(sheet)
            if subject and s.subject.lower() != subject.lower():
                continue
            if status_filter and s.status != status_filter:
                continue
            summaries.append(s)

        total  = len(summaries)
        start  = (page - 1) * page_size
        end    = start + page_size
        pages  = max(1, -(-total // page_size))

        return ExamHistoryResponse(
            total=total, page=page, page_size=page_size,
            pages=pages, results=summaries[start:end],
        )

    async def get_exam_result(self, user_id, sheet_id) -> ExamResultDetail:
        """Full result detail including AI feedback for a single answer sheet."""
        result = await self.db.execute(
            sa.select(AnswerSheet)
            .where(AnswerSheet.user_id == user_id)
            .where(AnswerSheet.id == sheet_id)
        )
        sheet = result.scalar_one_or_none()
        if not sheet:
            from fastapi import HTTPException  # noqa: PLC0415
            raise HTTPException(status_code=404, detail="Result not found.")

        mock      = _mock_result(sheet)   # TODO: replace with GradingResult join
        summary   = _sheet_to_summary(sheet)
        completed = _sheet_pipeline_status(sheet) == "completed"

        return ExamResultDetail(
            summary          = summary,
            feedback         = mock["feedback"] if completed else None,
            component_scores = mock["component_scores"] if completed else None,
        )

    # ── Uploaded sheets ───────────────────────────────────────────────────────

    async def get_uploaded_sheets(
        self, user_id, page: int = 1, page_size: int = 20
    ) -> UploadedSheetsResponse:
        """Paginated list of all uploaded answer sheets for the student."""
        total_r = await self.db.execute(
            sa.select(sa.func.count()).select_from(AnswerSheet)
            .where(AnswerSheet.user_id == user_id)
        )
        total = int(total_r.scalar() or 0)

        sheets = (await self.db.execute(
            sa.select(AnswerSheet)
            .where(AnswerSheet.user_id == user_id)
            .order_by(AnswerSheet.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )).scalars().all()

        items: list[UploadedSheetItem] = [
            UploadedSheetItem(
                id                = str(s.id),
                original_filename = s.original_filename,
                file_type         = s.file_type or "unknown",
                file_size_kb      = round((s.file_size or 0) / 1_024, 1),
                upload_status     = s.upload_status.value  if s.upload_status  else "unknown",
                ocr_status        = s.ocr_status.value     if s.ocr_status     else "unknown",
                grading_status    = s.grading_status.value if s.grading_status else "unknown",
                uploaded_at       = s.created_at,
            )
            for s in sheets
        ]
        pages = max(1, -(-total // page_size))
        return UploadedSheetsResponse(
            total=total, page=page, page_size=page_size,
            pages=pages, items=items,
        )

    # ── Dashboard ─────────────────────────────────────────────────────────────

    async def get_dashboard(self, user: User) -> StudentDashboard:
        """Return profile + aggregate stats + 5 recent results in one call."""
        profile = await self.get_profile(user)

        all_sheets     = await self._get_student_sheets(user.id)
        comp_sheets    = [s for s in all_sheets if _sheet_pipeline_status(s) == "completed"]
        pending_sheets = [s for s in all_sheets if _sheet_pipeline_status(s) not in ("completed", "failed")]

        avg_pct   = 0.0
        avg_marks = 0.0
        best_grade: Optional[str] = None
        best_subj: Optional[str]  = None

        if comp_sheets:
            results   = [_mock_result(s) for s in comp_sheets]    # TODO: GradingResult join
            avg_pct   = round(sum(r["percentage"] for r in results) / len(results), 1)
            avg_marks = round(sum(r["marks"] for r in results) / len(results), 1)
            # Best grade = the one with the lowest order index
            best_r    = min(results, key=lambda r: _grade_order(r["grade"]))
            best_grade = best_r["grade"]
            # Best subject = highest average percentage across subjects
            subj_pcts: dict[str, list[float]] = {}
            for r in results:
                subj_pcts.setdefault(r["subject"], []).append(r["percentage"])
            best_subj = max(subj_pcts, key=lambda s: sum(subj_pcts[s]) / len(subj_pcts[s]))

        stats = StudentDashboardStats(
            total_exams        = len(all_sheets),
            completed_exams    = len(comp_sheets),
            average_marks      = avg_marks,
            average_percentage = avg_pct,
            best_grade         = best_grade,
            best_subject       = best_subj,
            rank_in_class      = None,   # TODO: compute rank once GradingResult model exists
            pending_results    = len(pending_sheets),
        )

        recent = [_sheet_to_summary(s) for s in all_sheets[:5]]

        return StudentDashboard(profile=profile, stats=stats, recent_results=recent)

    # ── Performance charts ────────────────────────────────────────────────────

    async def get_performance(self, user_id) -> StudentPerformanceResponse:
        """
        Build subject-wise marks, performance trend, and grade history datasets
        for the three chart widgets on the student performance page.
        """
        comp_sheets = await self._get_student_sheets(user_id, only_completed=True)

        # ── 1. Subject-wise marks ────────────────────────────────────────────
        subj_map: dict[str, list[dict]] = {}
        for sheet in comp_sheets:
            r = _mock_result(sheet)   # TODO: GradingResult join
            subj_map.setdefault(r["subject"], []).append(r)

        subject_marks: list[SubjectMarkItem] = []
        for subj, results in sorted(subj_map.items()):
            avg_m   = round(sum(r["marks"] for r in results) / len(results), 1)
            avg_pct = round(sum(r["percentage"] for r in results) / len(results), 1)
            grades  = [r["grade"] for r in results]
            best_g  = min(grades, key=_grade_order)
            subject_marks.append(SubjectMarkItem(
                subject       = subj,
                average_marks = avg_m,
                average_pct   = avg_pct,
                exams_taken   = len(results),
                best_grade    = best_g,
                color         = _SUBJECT_COLORS.get(subj, "#6366f1"),
            ))

        # ── 2. Performance trend (last 10 sheets, oldest first) ──────────────
        trend_sheets = sorted(comp_sheets, key=lambda s: s.created_at)[-10:]
        performance_trend: list[PerformanceTrendPoint] = []
        for i, sheet in enumerate(trend_sheets, start=1):
            r = _mock_result(sheet)   # TODO: GradingResult join
            performance_trend.append(PerformanceTrendPoint(
                label      = f"Exam {i}",
                marks      = r["marks"],
                percentage = r["percentage"],
                grade      = r["grade"],
                exam_name  = sheet.original_filename,
                exam_date  = sheet.created_at.strftime("%Y-%m-%d"),
            ))

        # ── 3. Grade history ─────────────────────────────────────────────────
        grade_history: list[GradeHistoryItem] = []
        for sheet in sorted(comp_sheets, key=lambda s: s.created_at, reverse=True)[:20]:
            r = _mock_result(sheet)   # TODO: GradingResult join
            grade_history.append(GradeHistoryItem(
                exam_name  = sheet.original_filename,
                subject    = r["subject"],
                grade      = r["grade"],
                percentage = r["percentage"],
                exam_date  = sheet.created_at.strftime("%Y-%m-%d"),
                color      = _GRADE_COLORS.get(r["grade"], "#6b7280"),
            ))

        # ── 4. Summary stats ─────────────────────────────────────────────────
        n = len(comp_sheets)
        if n:
            all_pcts    = [_mock_result(s)["percentage"] for s in comp_sheets]
            overall_pct = round(sum(all_pcts) / n, 1)
            overall_g   = _pct_to_grade(overall_pct)
            best_s      = subject_marks[0].subject if subject_marks else None
            worst_s     = subject_marks[-1].subject if len(subject_marks) > 1 else None
            improve_pct: Optional[float] = None
            if len(performance_trend) >= 2:
                prev = performance_trend[-2].percentage
                curr = performance_trend[-1].percentage
                improve_pct = round(curr - prev, 1) if prev else None
        else:
            overall_pct = 0.0
            overall_g   = "N/A"
            best_s      = None
            worst_s     = None
            improve_pct = None

        return StudentPerformanceResponse(
            subject_marks      = subject_marks,
            performance_trend  = performance_trend,
            grade_history      = grade_history,
            total_exams        = n,
            average_percentage = overall_pct,
            best_subject       = best_s,
            weakest_subject    = worst_s,
            improvement_pct    = improve_pct,
            overall_grade      = overall_g,
            computed_at        = _utcnow(),
        )

    # ── Downloads ─────────────────────────────────────────────────────────────

    async def generate_excel(
        self, user: User, sheet_id
    ) -> tuple[bytes, str]:
        """
        Generate a single-student Excel result sheet.
        Returns (xlsx_bytes, filename).
        """
        from services.excel_service import ExcelService    # noqa: PLC0415
        from schemas.result import BulkResultRequest, StudentResultRow  # noqa: PLC0415

        result_row = await self.db.execute(
            sa.select(AnswerSheet)
            .where(AnswerSheet.user_id == user.id)
            .where(AnswerSheet.id == sheet_id)
        )
        sheet = result_row.scalar_one_or_none()
        if not sheet:
            from fastapi import HTTPException  # noqa: PLC0415
            raise HTTPException(status_code=404, detail="Result not found.")

        mock = _mock_result(sheet)   # TODO: GradingResult join

        req = BulkResultRequest(
            exam_name  = sheet.original_filename,
            class_name = "General",
            subject    = mock["subject"],
            max_marks  = mock["max_marks"],
            pass_mark  = 33.0,
            results    = [
                StudentResultRow(
                    student_name    = user.name,
                    roll_number     = str(sheet.id)[:8].upper(),
                    subject         = mock["subject"],
                    total_marks     = mock["marks"],
                    max_marks       = mock["max_marks"],
                    percentage      = mock["percentage"],
                    grade           = mock["grade"],
                    evaluation_date = sheet.updated_at.strftime("%d %b %Y"),
                    feedback        = mock["feedback"].teacher_comment,
                )
            ],
        )
        xlsx_bytes, _, _ = await ExcelService().stream_bulk(req, generated_by=user.name)
        filename = f"TopperGrade_Result_{str(sheet_id)[:8].upper()}.xlsx"
        return xlsx_bytes, filename

    async def generate_pdf(
        self, user: User, sheet_id
    ) -> tuple[bytes, str]:
        """
        Generate a single-page PDF result card.
        Returns (pdf_bytes, filename).

        The CPU-bound ReportLab call runs in a thread pool.
        """
        result_row = await self.db.execute(
            sa.select(AnswerSheet)
            .where(AnswerSheet.user_id == user.id)
            .where(AnswerSheet.id == sheet_id)
        )
        sheet = result_row.scalar_one_or_none()
        if not sheet:
            from fastapi import HTTPException  # noqa: PLC0415
            raise HTTPException(status_code=404, detail="Result not found.")

        pdf_bytes = await asyncio.to_thread(
            _build_result_pdf_sync,
            user.name,
            sheet,
        )
        filename = f"TopperGrade_Result_{str(sheet_id)[:8].upper()}.pdf"
        return pdf_bytes, filename
