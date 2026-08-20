"""
services/teacher_service.py

Teacher Dashboard Service for TopperGrade.

Responsibilities
----------------
• Profile        — read / update from User ORM row
• Dashboard      — aggregate KPIs from AnswerSheet counts
• Exam CRUD      — conceptual exam management (real persistence needs Exam model)
• File uploads   — answer key (save to disk) + sheets (delegate to UploadService)
• Evaluation     — mark sheets as queued for processing; simulates pipeline trigger
• Results        — paginated student results derived from AnswerSheet rows
• Exports        — Excel (via ExcelService) and class-level PDF (via ReportLab)

Architecture note — missing Exam model
--------------------------------------
TopperGrade currently has no dedicated `Exam` ORM model.  Teacher-specific
exam grouping is therefore simulated by treating all AnswerSheet rows owned
by a teacher as a flat pool.

Every method that relies on this assumption carries a prominent
    # TODO: replace with Exam ORM join
comment.  Once the `Exam` and `ExamResult` models are added the mock helpers
can be swapped for real queries with minimal changes to the API layer.

Deterministic mock marks
------------------------
Marks and grades for evaluated sheets are generated deterministically from
the sheet UUID (see _mock_result).  Replace with real GradingResult queries.
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import random
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import sqlalchemy as sa
from sqlalchemy import select
from fastapi import HTTPException, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from models.answer_sheet import AnswerSheet, ProcessStatus
from models.user import User
from core.urls import build_file_api_url, build_static_file_url
from schemas.teacher import (
    BulkSheetUploadResponse,
    ClassStats,
    EvalMode,
    EvalSheetItem,
    GradeDistributionEntry,
    SheetUploadError,
    SheetUploadItem,
    StartEvaluationRequest,
    StartEvaluationResponse,
    SubjectStats,
    TeacherExamItem,
    TeacherExamListResponse,
    TeacherProfile,
    TeacherProfileUpdate,
    TeacherResultRow,
    TeacherResultsResponse,
    TeacherStats,
    SheetEvaluationDetail,
)

from services.student_info_extraction_service import (
    format_student_display_label,
    merged_student_fields,
    extract_and_persist_sheet_info,
)

logger = logging.getLogger("toppergrade.services.teacher")

# ─── Constants ────────────────────────────────────────────────────────────────

_UPLOAD_ROOT    = Path(os.getenv("UPLOAD_DIR", "uploads"))
_KEY_SUBDIR     = _UPLOAD_ROOT / "answer_keys"
_SHEETS_SUBDIR  = _UPLOAD_ROOT / "answer_sheets"

_ALLOWED_SHEET_EXT = frozenset({"pdf", "png", "jpg", "jpeg"})
_ALLOWED_KEY_EXT   = frozenset({"pdf", "docx", "txt"})
_MAX_SHEET_BYTES   = 50 * 1_024 * 1_024   # 50 MB
_MAX_KEY_BYTES     = 20 * 1_024 * 1_024   # 20 MB
_MAX_BULK_FILES    = 200

from core.grading import PASS_THRESHOLD_PCT, letter_grade as _letter_grade

_SUBJECTS = ["Mathematics", "Science", "English", "Social Science", "Hindi"]
_CLASSES  = ["Class 9 A", "Class 9 B", "Class 10 A", "Class 10 B", "Class 11 Science"]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _pct_to_grade(pct: float) -> str:
    return _letter_grade(pct)


# ─── Deterministic mock result ────────────────────────────────────────────────
# TODO: replace with real GradingResult ORM join once model exists.

def _uuid_seed(sheet_id: str, start: int, end: int) -> int:
    """Derive a deterministic int from a string UUID for mock result generation."""
    hex_part = sheet_id.replace("-", "")
    chunk = hex_part[start:end] if len(hex_part) >= end else hex_part
    return int(chunk or "0", 16)


def _mock_result(sheet: AnswerSheet) -> dict:
    seed    = _uuid_seed(str(sheet.id), 0, 8)
    rng     = random.Random(seed)
    max_m   = 100.0
    marks   = round(rng.uniform(25.0, 99.0), 1)
    pct     = round(marks / max_m * 100, 2)
    grade   = _pct_to_grade(pct)
    subject = _SUBJECTS[_uuid_seed(str(sheet.id), 8, 12) % len(_SUBJECTS)]
    cls     = _CLASSES[_uuid_seed(str(sheet.id), 12, 16) % len(_CLASSES)]
    comment = (
        "Outstanding performance." if pct >= 90 else
        "Good work, minor improvements needed." if pct >= 70 else
        "Satisfactory — revise key topics." if pct >= 50 else
        "Needs significant improvement."
    )
    return {
        "marks": marks, "max_marks": max_m, "percentage": pct,
        "grade": grade, "subject": subject, "class_name": cls,
        "teacher_comment": comment,
    }


def _build_manual_eval_xlsx(
    rows: list[dict],
    max_q: int,
    subject: str,
    class_name: str,
    include_feedback: bool,
    weak_question_rows: list[dict] | None = None,
    topic_summary_rows: list[dict] | None = None,
) -> bytes:
    """
    Build an openpyxl workbook containing manual evaluation results.

    Columns: Student Name · Roll · Class · Section · Subject · Exam ·
             Teacher · Email · Q1…Qn (marks) · Max Marks · Obtained ·
             Percentage · Grade · Pass/Fail · Eval Date [· Feedback]
    """
    import openpyxl  # noqa: PLC0415
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side  # noqa: PLC0415
    from openpyxl.utils import get_column_letter  # noqa: PLC0415

    _W = "FFFFFF"; _BRAND = "4F46E5"; _BRAND_LT = "EEF2FF"
    _GRAY = "374151"; _EMERALD = "059669"; _RED = "DC2626"; _AMBER = "D97706"

    def _fill(c): return PatternFill("solid", fgColor=c)
    def _side(c="E5E7EB"): return Side(style="thin", color=c)
    def _border():
        s = _side()
        return Border(left=s, right=s, top=s, bottom=s)
    def _center(wrap=False): return Alignment(horizontal="center", vertical="center", wrap_text=wrap)
    def _vcenter(wrap=False): return Alignment(vertical="center", wrap_text=wrap)

    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Evaluations"
    ws.freeze_panes = "A4"

    # ── Static column headers ───────────────────────────────────────────────
    static_cols = [
        ("Student Name",  22), ("Roll Number",  14), ("Class",  12),
        ("Section",  10),      ("Subject",      18), ("Exam Name",    20),
        ("Teacher",  18),      ("Email",        26),
    ]
    q_cols   = [(f"Q{i+1} Marks", 12) for i in range(max_q)]
    end_cols = [
        ("Max Marks", 12), ("Obtained", 12), ("Percentage", 13),
        ("Grade", 9), ("Pass/Fail", 12), ("Eval Date", 16),
    ]
    if include_feedback:
        end_cols.append(("Feedback", 35))

    all_cols = static_cols + q_cols + end_cols
    total_cols = len(all_cols)
    last_letter = get_column_letter(total_cols)

    # ── Row 1: Title ────────────────────────────────────────────────────────
    ws.merge_cells(f"A1:{last_letter}1")
    c = ws["A1"]
    c.value     = f"TopperGrade  |  Evaluation Results  —  {subject}  ·  {class_name}"
    c.font      = Font(name="Calibri", bold=True, size=14, color=_W)
    c.fill      = _fill(_BRAND)
    c.alignment = _center()
    ws.row_dimensions[1].height = 32

    # ── Row 2: Sub-info ──────────────────────────────────────────────────────
    ws.merge_cells(f"A2:{last_letter}2")
    c = ws["A2"]
    c.value     = f"Total students: {len(rows)}   ·   Subject: {subject}   ·   Class: {class_name}"
    c.font      = Font(name="Calibri", size=10, color="6B7280")
    c.alignment = _center()
    ws.row_dimensions[2].height = 18

    # ── Row 3: Headers ───────────────────────────────────────────────────────
    for col_idx, (label, width) in enumerate(all_cols, start=1):
        cell = ws.cell(row=3, column=col_idx, value=label)
        cell.font      = Font(name="Calibri", bold=True, size=10, color=_W)
        cell.fill      = _fill("6366F1")
        cell.alignment = _center(wrap=True)
        cell.border    = _border()
        ws.column_dimensions[get_column_letter(col_idx)].width = width
    ws.row_dimensions[3].height = 28

    # ── Data rows ────────────────────────────────────────────────────────────
    for row_idx, r in enumerate(rows, start=4):
        bg = _BRAND_LT if row_idx % 2 == 0 else _W
        col = 1
        for val in [
            r["student_name"], r["roll_number"], r["class_name"],
            r["section"], r["subject"], r["exam_name"],
            r["teacher_name"], r["teacher_email"],
        ]:
            cell = ws.cell(row=row_idx, column=col, value=val)
            cell.fill      = _fill(bg)
            cell.font      = Font(name="Calibri", size=10, color=_GRAY)
            cell.alignment = _vcenter(wrap=True)
            cell.border    = _border()
            col += 1

        # Per-question marks
        q_marks = r.get("q_marks", [])
        for i in range(max_q):
            val = q_marks[i] if i < len(q_marks) else ""
            cell = ws.cell(row=row_idx, column=col, value=val)
            cell.fill      = _fill(bg)
            cell.font      = Font(name="Calibri", size=10, color=_GRAY)
            cell.alignment = _center()
            cell.border    = _border()
            col += 1

        # Summary columns
        pct     = r["percentage"]
        grade   = r["grade"]
        pf      = r["pass_fail"]
        is_pass = pf == "Pass"

        for val in [r["total_max"], r["total_awarded"]]:
            cell = ws.cell(row=row_idx, column=col, value=val)
            cell.fill      = _fill(bg)
            cell.font      = Font(name="Calibri", bold=True, size=10, color=_GRAY)
            cell.alignment = _center()
            cell.border    = _border()
            col += 1

        # Percentage
        pct_color = _EMERALD if pct >= 80 else _AMBER if pct >= 50 else _RED
        cell = ws.cell(row=row_idx, column=col, value=f"{pct:.1f}%")
        cell.fill      = _fill(bg)
        cell.font      = Font(name="Calibri", bold=True, size=10, color=pct_color)
        cell.alignment = _center()
        cell.border    = _border()
        col += 1

        # Grade
        _GRADE_BG = {"A+":"D1FAE5","A":"DCFCE7","B+":"FEF9C3","B":"FEF3C7","C":"FFEDD5","D":"FEE2E2","F":"FECACA"}
        cell = ws.cell(row=row_idx, column=col, value=grade)
        cell.fill      = _fill(_GRADE_BG.get(grade, bg))
        cell.font      = Font(name="Calibri", bold=True, size=10, color=_GRAY)
        cell.alignment = _center()
        cell.border    = _border()
        col += 1

        # Pass/Fail
        cell = ws.cell(row=row_idx, column=col, value=pf)
        cell.fill      = _fill("D1FAE5" if is_pass else "FEE2E2")
        cell.font      = Font(name="Calibri", bold=True, size=10,
                              color=_EMERALD if is_pass else _RED)
        cell.alignment = _center()
        cell.border    = _border()
        col += 1

        # Eval date
        cell = ws.cell(row=row_idx, column=col, value=r["evaluation_date"])
        cell.fill      = _fill(bg)
        cell.font      = Font(name="Calibri", size=10, color=_GRAY)
        cell.alignment = _center()
        cell.border    = _border()
        col += 1

        if include_feedback:
            cell = ws.cell(row=row_idx, column=col, value=r.get("feedback", ""))
            cell.fill      = _fill(bg)
            cell.font      = Font(name="Calibri", size=10, color=_GRAY)
            cell.alignment = _vcenter(wrap=True)
            cell.border    = _border()

        ws.row_dimensions[row_idx].height = 20

    if weak_question_rows:
        ws_w = wb.create_sheet("Weak Questions")
        w_headers = [
            "Student", "Roll", "Subject", "Chapter", "Topic",
            "Question #", "Accuracy %", "Evaluated",
        ]
        for col_idx, label in enumerate(w_headers, start=1):
            cell = ws_w.cell(row=1, column=col_idx, value=label)
            cell.font = Font(name="Calibri", bold=True, size=10, color=_W)
            cell.fill = _fill("6366F1")
            cell.alignment = _center()
        for row_idx, wr in enumerate(weak_question_rows, start=2):
            for col_idx, key in enumerate(
                ["student_name", "roll_number", "subject", "chapter", "topic",
                 "question_number", "accuracy_pct", "evaluated_at"],
                start=1,
            ):
                ws_w.cell(row=row_idx, column=col_idx, value=wr.get(key, ""))

    if topic_summary_rows:
        ws_t = wb.create_sheet("Topic Summary")
        t_headers = [
            "Student", "Subject", "Chapter", "Topic",
            "Weak Answers", "Attempts", "Accuracy %", "Improvement",
        ]
        for col_idx, label in enumerate(t_headers, start=1):
            cell = ws_t.cell(row=1, column=col_idx, value=label)
            cell.font = Font(name="Calibri", bold=True, size=10, color=_W)
            cell.fill = _fill("6366F1")
            cell.alignment = _center()
        for row_idx, tr in enumerate(topic_summary_rows, start=2):
            for col_idx, key in enumerate(
                ["student_name", "subject", "chapter", "topic",
                 "weak_count", "attempt_count", "accuracy_pct", "improvement_delta"],
                start=1,
            ):
                ws_t.cell(row=row_idx, column=col_idx, value=tr.get(key, ""))

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _sheet_display_label(
    sheet: AnswerSheet,
    ev=None,
) -> str:
    """Display label for lists/queue — manual beats OCR beats filename."""
    extracted = sheet.extracted_student_info or {}
    manual: dict = {}
    if ev:
        manual = {
            "student_name": ev.student_name,
            "roll_number":  ev.roll_number,
            "class_name":   ev.class_name,
            "section":      ev.section,
            "student_email": getattr(ev, "student_email", None),
        }
    merged = merged_student_fields(manual=manual, extracted=extracted)
    if merged.get("student_name") or merged.get("roll_number"):
        return format_student_display_label(
            merged.get("student_name"), merged.get("roll_number"),
        )
    return sheet.original_filename


def _sheet_status(sheet: AnswerSheet) -> str:
    gs, os_, us = sheet.grading_status, sheet.ocr_status, sheet.upload_status
    if gs == ProcessStatus.COMPLETED:
        return "completed"
    if gs == ProcessStatus.FAILED or os_ == ProcessStatus.FAILED or us == ProcessStatus.FAILED:
        return "failed"
    if gs == ProcessStatus.PROCESSING:
        return "grading_running"
    if os_ == ProcessStatus.PROCESSING:
        return "ocr_running"
    return "uploaded"


def _sheet_to_result_row(sheet: AnswerSheet) -> TeacherResultRow:
    """Build a result row from a sheet only (no evaluation data)."""
    st   = _sheet_status(sheet)
    extracted = sheet.extracted_student_info or {}
    merged = merged_student_fields(extracted=extracted)
    return TeacherResultRow(
        sheet_id          = sheet.id,
        student_name      = merged.get("student_name"),
        roll_number       = merged.get("roll_number") or str(sheet.id)[:8].upper(),
        original_filename = sheet.original_filename,
        display_name      = _sheet_display_label(sheet),
        exam_name         = None,
        subject           = merged.get("subject") or "—",
        class_name        = merged.get("class_name") or "—",
        marks             = 0.0,
        max_marks         = 0.0,
        percentage        = 0.0,
        grade             = "—",
        grading_status    = st if st != "completed" else "uploaded",
        uploaded_at       = sheet.created_at,
        graded_at         = None,
        teacher_comment   = None,
    )


def _sheet_to_result_row_with_eval(
    sheet: AnswerSheet,
    ev,  # ManualEvaluation | None — avoid circular import with TYPE_CHECKING
) -> TeacherResultRow:
    """
    Build a result row, preferring saved ManualEvaluation data.
    Sheets without a saved evaluation show empty marks (not mock data).
    """
    st   = _sheet_status(sheet)

    if ev:
        student_name = ev.student_name or None
        roll_number  = ev.roll_number  or str(sheet.id)[:8].upper()
        subject      = ev.subject      or "—"
        class_name   = ev.class_name   or "—"
        exam_name    = ev.exam_name    or None
        marks        = float(ev.total_awarded or 0)
        max_marks    = float(ev.total_max or 0)
        percentage   = float(ev.percentage or 0)
        grade        = ev.grade or "—"
        status       = "completed" if ev.status == "saved" else "draft"
        graded_at    = ev.updated_at if ev.status == "saved" else None
        teacher_comment = ev.notes or None

        merged = merged_student_fields(
            manual={
                "student_name": student_name,
                "roll_number":  roll_number,
                "class_name":   class_name,
                "section":      ev.section,
                "student_email": getattr(ev, "student_email", None),
            },
            extracted=sheet.extracted_student_info or {},
        )
        student_name = merged.get("student_name")
        roll_number  = merged.get("roll_number") or roll_number

        display_name = _sheet_display_label(sheet, ev)
    else:
        merged = merged_student_fields(extracted=sheet.extracted_student_info or {})
        student_name    = merged.get("student_name")
        roll_number     = merged.get("roll_number") or str(sheet.id)[:8].upper()
        subject         = merged.get("subject") or "—"
        class_name      = merged.get("class_name") or "—"
        exam_name       = None
        marks           = 0.0
        max_marks       = 0.0
        percentage      = 0.0
        grade           = "—"
        status          = st if st != "completed" else "uploaded"
        graded_at       = None
        teacher_comment = None
        display_name    = _sheet_display_label(sheet)

    return TeacherResultRow(
        sheet_id          = sheet.id,
        student_name      = student_name,
        roll_number       = roll_number,
        original_filename = sheet.original_filename,
        display_name      = display_name,
        exam_name         = exam_name,
        subject           = subject,
        class_name        = class_name,
        marks             = marks,
        max_marks         = max_marks,
        percentage        = percentage,
        grade             = grade,
        grading_status    = status,
        uploaded_at       = sheet.created_at,
        graded_at         = graded_at,
        teacher_comment   = teacher_comment,
    )


# ─── PDF helpers ──────────────────────────────────────────────────────────────

def _build_class_pdf_sync(
    teacher_name: str,
    rows:         list[TeacherResultRow],
    class_name:   str = "All Classes",
    subject:      str = "All Subjects",
) -> bytes:
    """
    Build a multi-row class results PDF.
    CPU-bound; called via asyncio.to_thread().
    """
    from reportlab.lib import colors               # noqa: PLC0415
    from reportlab.lib.pagesizes import A4, landscape  # noqa: PLC0415
    from reportlab.lib.styles import getSampleStyleSheet  # noqa: PLC0415
    from reportlab.lib.units import cm            # noqa: PLC0415
    from reportlab.platypus import (              # noqa: PLC0415
        HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
    )

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize     = landscape(A4),
        leftMargin   = 1.5 * cm,
        rightMargin  = 1.5 * cm,
        topMargin    = 1.5 * cm,
        bottomMargin = 1.5 * cm,
        title        = f"TopperGrade Class Results — {class_name}",
        author       = teacher_name,
    )

    styles = getSampleStyleSheet()
    story  = []

    # Header
    story.append(Paragraph(
        "<font color='#4f46e5' size='20'><b>TopperGrade</b></font> — Class Results Report",
        styles["Title"],
    ))
    story.append(Paragraph(
        f"<font size='9' color='#6b7280'>Teacher: {teacher_name} · "
        f"Class: {class_name} · Subject: {subject} · "
        f"Generated: {_utcnow().strftime('%d %b %Y %H:%M')} UTC</font>",
        styles["Normal"],
    ))
    story.append(Spacer(1, 0.3 * cm))
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#e5e7eb")))
    story.append(Spacer(1, 0.3 * cm))

    # Summary stats
    if rows:
        pcts      = [r.percentage for r in rows if r.grading_status == "completed"]
        avg_pct   = round(sum(pcts) / len(pcts), 1) if pcts else 0.0
        pass_cnt  = sum(1 for p in pcts if p >= PASS_THRESHOLD_PCT)
        story.append(Paragraph(
            f"<b>Total Sheets:</b> {len(rows)} &nbsp;&nbsp; "
            f"<b>Evaluated:</b> {len(pcts)} &nbsp;&nbsp; "
            f"<b>Average:</b> {avg_pct} % &nbsp;&nbsp; "
            f"<b>Pass Count:</b> {pass_cnt}",
            styles["Normal"],
        ))
        story.append(Spacer(1, 0.3 * cm))

    # Table header + rows
    _GRADE_COLORS_MAP = {
        "A+": "#059669", "A": "#10b981", "B+": "#84cc16",
        "B": "#ca8a04", "C": "#f97316", "D": "#ef4444", "F": "#dc2626",
    }

    header = ["#", "Student / Sheet", "Subject", "Class", "Marks", "Max", "%", "Grade", "Status"]
    table_data = [header]
    for i, row in enumerate(rows, start=1):
        label = row.display_name or row.student_name or row.original_filename
        table_data.append([
            str(i),
            (label[:28] + "…") if len(label) > 30 else label,
            row.subject,
            row.class_name,
            f"{row.marks:.1f}" if row.grading_status == "completed" else "—",
            f"{row.max_marks:.0f}",
            f"{row.percentage:.1f} %" if row.grading_status == "completed" else "—",
            row.grade if row.grading_status == "completed" else "—",
            row.grading_status.replace("_", " ").title(),
        ])

    col_w = [0.8*cm, 6.5*cm, 3.2*cm, 3.5*cm, 1.8*cm, 1.6*cm, 2.0*cm, 1.8*cm, 3.0*cm]
    t = Table(table_data, colWidths=col_w, repeatRows=1)

    style = TableStyle([
        ("BACKGROUND",   (0, 0), (-1, 0), colors.HexColor("#4f46e5")),
        ("TEXTCOLOR",    (0, 0), (-1, 0), colors.white),
        ("FONTNAME",     (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE",     (0, 0), (-1, -1), 8),
        ("FONTNAME",     (0, 1), (-1, -1), "Helvetica"),
        ("GRID",         (0, 0), (-1, -1), 0.3, colors.HexColor("#e5e7eb")),
        ("ROWBACKGROUNDS",(0, 1),(-1, -1), [colors.white, colors.HexColor("#f9fafb")]),
        ("TOPPADDING",   (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING",(0, 0), (-1, -1), 3),
        ("VALIGN",       (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN",        (4, 0), (7, -1), "CENTER"),
    ])
    # Colour-code the grade column
    for i, row in enumerate(rows, start=1):
        if row.grading_status == "completed":
            grade_color = colors.HexColor(_GRADE_COLORS_MAP.get(row.grade, "#6b7280"))
            style.add("TEXTCOLOR", (7, i), (7, i), grade_color)
            style.add("FONTNAME",  (7, i), (7, i), "Helvetica-Bold")
    t.setStyle(style)
    story.append(t)

    # Footer
    story.append(Spacer(1, 0.5 * cm))
    story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#e5e7eb")))
    story.append(Paragraph(
        "<font size='7' color='#9ca3af'>Generated by TopperGrade AI — "
        "Marks shown are AI-evaluated. Final marks subject to teacher review.</font>",
        styles["Normal"],
    ))
    doc.build(story)
    return buf.getvalue()


# ═══════════════════════════════════════════════════════════════════════════════
# TEACHER SERVICE
# ═══════════════════════════════════════════════════════════════════════════════

class TeacherService:
    """
    All teacher-facing data access and business logic.

    Usage
    -----
        svc = TeacherService(db)
        profile = await svc.get_profile(user)
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ── Helpers ───────────────────────────────────────────────────────────────

    async def _teacher_sheets(
        self,
        user_id,
        subject:    Optional[str] = None,
        class_name: Optional[str] = None,
        from_date   = None,
        to_date     = None,
    ) -> list[AnswerSheet]:
        """
        Fetch AnswerSheets uploaded by this teacher, with optional filters.

        When subject / class_name filters are given, filter against the saved
        ManualEvaluation data (real teacher-entered values) instead of the
        old deterministic mock values.
        """
        from models.manual_evaluation import ManualEvaluation  # noqa: PLC0415

        stmt = (
            sa.select(AnswerSheet)
            .where(AnswerSheet.user_id == user_id)
            .order_by(AnswerSheet.created_at.desc())
        )
        if from_date:
            stmt = stmt.where(sa.func.date(AnswerSheet.created_at) >= from_date)
        if to_date:
            stmt = stmt.where(sa.func.date(AnswerSheet.created_at) <= to_date)

        sheets: list[AnswerSheet] = list((await self.db.execute(stmt)).scalars().all())

        if (subject or class_name) and sheets:
            # Build an eval map keyed by sheet_id for O(1) lookup
            ev_result = await self.db.execute(
                sa.select(ManualEvaluation).where(
                    ManualEvaluation.sheet_id.in_([s.id for s in sheets])
                )
            )
            ev_map: dict[str, ManualEvaluation] = {
                ev.sheet_id: ev for ev in ev_result.scalars().all()
            }

            def _matches(s: AnswerSheet) -> bool:
                ev = ev_map.get(s.id)
                s_val = (ev.subject    or "").lower() if ev else ""
                c_val = (ev.class_name or "").lower() if ev else ""
                if subject    and subject.lower()    not in s_val: return False
                if class_name and class_name.lower() not in c_val: return False
                return True

            sheets = [s for s in sheets if _matches(s)]

        return sheets

    # ── Profile ───────────────────────────────────────────────────────────────

    async def get_profile(self, user: User) -> TeacherProfile:
        """Build TeacherProfile from User ORM + AnswerSheet aggregate counts."""
        all_sheets   = await self._teacher_sheets(user.id)
        completed    = sum(1 for s in all_sheets if _sheet_status(s) == "completed")
        pending      = sum(1 for s in all_sheets if _sheet_status(s) in ("uploaded", "ocr_running", "grading_running"))

        return TeacherProfile(
            id                   = user.id,
            name                 = user.name,
            email                = user.email,
            is_verified          = user.is_verified,
            joined_at            = user.created_at,
            subjects             = [],   # TODO: persist subjects in teacher_profile table
            classes              = [],   # TODO: persist classes in teacher_profile table
            profile_picture_url  = None,
            total_exams          = 0,    # TODO: count from Exam model
            total_uploads        = len(all_sheets),
            total_evaluations    = completed,
            pending_evaluations  = pending,
        )

    async def update_profile(self, user: User, payload: TeacherProfileUpdate) -> TeacherProfile:
        """Apply allowed updates to the User ORM row."""
        import bcrypt  # noqa: PLC0415

        if payload.name:
            user.name = payload.name

        if payload.email and str(payload.email) != user.email:
            existing = (await self.db.execute(
                sa.select(User).where(User.email == str(payload.email)).where(User.id != user.id)
            )).scalar_one_or_none()
            if existing:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Email is already registered to another account.",
                )
            user.email       = str(payload.email)
            user.is_verified = False

        if payload.new_password and payload.current_password:
            if not user.hashed_password:
                raise HTTPException(status_code=400, detail="Account uses Google sign-in, no local password.")
            if not bcrypt.checkpw(payload.current_password.encode(), user.hashed_password.encode()):
                raise HTTPException(status_code=400, detail="current_password is incorrect.")
            user.hashed_password = bcrypt.hashpw(
                payload.new_password.encode(), bcrypt.gensalt()
            ).decode()

        await self.db.commit()
        await self.db.refresh(user)
        return await self.get_profile(user)

    # ── Dashboard stats ───────────────────────────────────────────────────────

    async def get_stats(self, user_id) -> TeacherStats:
        """
        Compute teacher KPIs from ManualEvaluation (source of truth) +
        AnswerSheet (for upload counts).

        Stat           Source
        ─────────────  ────────────────────────────────────────────────
        total_uploads  COUNT(AnswerSheet)  WHERE user_id = teacher
        completed      COUNT(ManualEvaluation) WHERE status='saved'
        pending        total_uploads − completed
        total_students COUNT DISTINCT (student_name, roll_number) in saved evals
        total_exams    COUNT DISTINCT exam_name in saved evals
        avg marks      AVG(percentage) across saved evals
        pass rate      COUNT(pass_fail='Pass') / total saved evals
        grade dist     GROUP BY grade from saved evals
        subject stats  GROUP BY subject from saved evals
        class stats    GROUP BY class_name from saved evals
        """
        from models.manual_evaluation import ManualEvaluation  # noqa: PLC0415

        now = _utcnow()

        # ── 1. Upload count ──────────────────────────────────────────────────
        total_uploads = int(
            (await self.db.execute(
                sa.select(sa.func.count()).select_from(AnswerSheet)
                .where(AnswerSheet.user_id == user_id)
            )).scalar() or 0
        )

        failed_count = int(
            (await self.db.execute(
                sa.select(sa.func.count()).select_from(AnswerSheet)
                .where(AnswerSheet.user_id == user_id)
                .where(AnswerSheet.grading_status == ProcessStatus.FAILED)
            )).scalar() or 0
        )

        # ── 2. Load all saved ManualEvaluations for this teacher ─────────────
        sheet_ids: list[str] = list(
            (await self.db.execute(
                sa.select(AnswerSheet.id).where(AnswerSheet.user_id == user_id)
            )).scalars().all()
        )

        saved_evals: list[ManualEvaluation] = []
        if sheet_ids:
            saved_evals = list(
                (await self.db.execute(
                    sa.select(ManualEvaluation)
                    .where(ManualEvaluation.sheet_id.in_(sheet_ids))
                    .where(ManualEvaluation.status == "saved")
                )).scalars().all()
            )

        n_saved = len(saved_evals)

        # ── 3. Derived counts ────────────────────────────────────────────────
        saved_sheet_ids = {ev.sheet_id for ev in saved_evals}
        pending_count   = max(0, total_uploads - len(saved_sheet_ids))

        unique_students = {
            (ev.student_name or "", ev.roll_number or "")
            for ev in saved_evals
            if ev.student_name
        }
        total_students = len(unique_students)
        total_exams    = len({ev.exam_name for ev in saved_evals if ev.exam_name})

        # ── 4. Aggregate marks ───────────────────────────────────────────────
        avg_pct  = 0.0
        pass_pct = 0.0
        if n_saved:
            pcts     = [float(ev.percentage or 0) for ev in saved_evals]
            avg_pct  = round(sum(pcts) / n_saved, 1)
            pass_cnt = sum(
                1 for ev in saved_evals
                if (ev.pass_fail or "").strip().lower() == "pass"
            )
            pass_pct = round(pass_cnt / n_saved * 100, 1)

        # ── 5. Grade distribution ────────────────────────────────────────────
        _GRADE_ORDER = ["A+", "A", "B+", "B", "C", "D", "F"]
        grade_counts: dict[str, int] = {}
        for ev in saved_evals:
            g = ev.grade or "F"
            grade_counts[g] = grade_counts.get(g, 0) + 1

        grade_distribution = [
            GradeDistributionEntry(
                grade      = g,
                count      = grade_counts[g],
                percentage = round(grade_counts[g] / n_saved * 100, 1) if n_saved else 0.0,
            )
            for g in _GRADE_ORDER if g in grade_counts
        ]

        # ── 6. Subject stats ─────────────────────────────────────────────────
        subj_map: dict[str, list] = {}
        for ev in saved_evals:
            subj_map.setdefault(ev.subject or "Unknown", []).append(ev)

        subject_stats: list[SubjectStats] = []
        for subj, evals in sorted(subj_map.items()):
            pcts    = [float(ev.percentage or 0) for ev in evals]
            s_avg   = round(sum(pcts) / len(pcts), 1)
            s_pass  = round(
                sum(1 for ev in evals if (ev.pass_fail or "").strip().lower() == "pass")
                / len(evals) * 100, 1
            )
            grades  = [ev.grade or "F" for ev in evals]
            top_g   = min(grades, key=lambda g: _GRADE_ORDER.index(g) if g in _GRADE_ORDER else 6)
            subject_stats.append(SubjectStats(
                subject          = subj,
                total_sheets     = len(evals),
                completed_sheets = len(evals),
                average_marks    = s_avg,
                average_pct      = s_avg,
                pass_percentage  = s_pass,
                top_grade        = top_g,
            ))

        # ── 7. Class stats ───────────────────────────────────────────────────
        cls_map: dict[str, list] = {}
        for ev in saved_evals:
            cls_map.setdefault(ev.class_name or "Unknown", []).append(ev)

        class_stats: list[ClassStats] = []
        for cls, evals in sorted(cls_map.items()):
            c_avg = round(sum(float(ev.percentage or 0) for ev in evals) / len(evals), 1)
            c_students = len({
                (ev.student_name or "", ev.roll_number or "")
                for ev in evals if ev.student_name
            })
            c_exams = len({ev.exam_name for ev in evals if ev.exam_name})
            class_stats.append(ClassStats(
                class_name        = cls,
                total_students    = c_students,
                total_exams       = c_exams,
                average_marks     = c_avg,
                average_pct       = c_avg,
                best_student_name = None,
            ))

        # ── 8. Merge AI Evaluation Pipeline (EvaluationJob) stats ────────────────
        job_rows: list = []
        try:
            from models.evaluation_job import EvaluationJob  # noqa: PLC0415
            job_rows = list(
                (await self.db.execute(
                    sa.select(
                        EvaluationJob.sheet_id,
                        EvaluationJob.percentage,
                        EvaluationJob.pass_fail,
                    )
                    .where(EvaluationJob.teacher_id == str(user_id))
                    .where(EvaluationJob.status.in_(["ready_for_review", "completed"]))
                    .where(EvaluationJob.percentage.isnot(None))
                )).all()
            )
        except Exception:
            job_rows = []

        # Merge pipeline counts — avoid double-counting sheets with saved manual evals
        merged_uploads   = total_uploads
        merged_completed = len(saved_sheet_ids)
        merged_pending   = pending_count

        if job_rows:
            job_only = [
                r for r in job_rows
                if r[0] is None or r[0] not in saved_sheet_ids
            ]
            if job_only:
                all_pcts = [float(ev.percentage or 0) for ev in saved_evals]
                all_pcts += [float(r[1]) for r in job_only]
                all_pass = sum(
                    1 for ev in saved_evals if (ev.pass_fail or "").lower() == "pass"
                )
                all_pass += sum(
                    1 for r in job_only if (r[2] or "").lower() == "pass"
                )
                total_eval = n_saved + len(job_only)
                if total_eval:
                    avg_pct  = round(sum(all_pcts) / total_eval, 1)
                    pass_pct = round(all_pass / total_eval * 100, 1)
                standalone_sheets = {r[0] for r in job_only if r[0]}
                merged_completed = len(saved_sheet_ids) + len(standalone_sheets)

        from schemas.teacher import TopicAnalyticsSummary  # noqa: PLC0415
        from services.topic_analytics_service import (  # noqa: PLC0415
            build_class_topic_analytics,
            ensure_topic_analytics_populated,
        )

        await ensure_topic_analytics_populated(self.db, str(user_id))
        topic_raw = await build_class_topic_analytics(self.db, str(user_id))
        topic_analytics = TopicAnalyticsSummary(**topic_raw)

        return TeacherStats(
            total_students        = total_students,
            total_exams           = total_exams,
            total_uploads         = merged_uploads,
            pending_evaluations   = merged_pending,
            completed_evaluations = merged_completed,
            failed_evaluations    = failed_count,
            average_class_marks   = avg_pct,
            pass_rate_pct         = pass_pct,
            grade_distribution    = grade_distribution,
            subject_stats         = subject_stats,
            class_stats           = class_stats,
            topic_analytics       = topic_analytics,
            computed_at           = now,
        )

    # ── Exams (stub — needs Exam model) ───────────────────────────────────────
    # TODO: replace with real Exam ORM CRUD once the model is added.

    async def list_exams(
        self, user_id, page: int = 1, page_size: int = 20
    ) -> TeacherExamListResponse:
        """
        Currently returns a synthetic exam list derived from the teacher's
        AnswerSheet uploads.  Replace with real Exam table query.
        """
        all_sheets = await self._teacher_sheets(user_id)
        # Group by subject as a proxy for exam
        subj_groups: dict[str, list[AnswerSheet]] = {}
        for s in all_sheets:
            subj = _mock_result(s)["subject"]
            subj_groups.setdefault(subj, []).append(s)

        exams: list[TeacherExamItem] = []
        for subj, sheets in list(subj_groups.items()):
            completed = sum(1 for s in sheets if _sheet_status(s) == "completed")
            pending   = sum(1 for s in sheets if _sheet_status(s) not in ("completed", "failed"))
            failed    = sum(1 for s in sheets if _sheet_status(s) == "failed")
            st        = "completed" if completed == len(sheets) else "processing" if pending else "draft"
            exams.append(TeacherExamItem(
                id             = uuid.UUID(bytes=sheets[0].id.bytes),
                exam_name      = f"{subj} Exam",
                subject        = subj,
                class_name     = _mock_result(sheets[0])["class_name"],
                maximum_marks  = 100.0,
                exam_date      = sheets[0].created_at.date(),
                total_sheets   = len(sheets),
                completed_sheets= completed,
                pending_sheets = pending,
                failed_sheets  = failed,
                has_answer_key = False,
                status         = st,
                created_at     = sheets[0].created_at,
            ))

        total  = len(exams)
        start  = (page - 1) * page_size
        end    = start + page_size
        pages  = max(1, -(-total // page_size))
        return TeacherExamListResponse(
            total=total, page=page, page_size=page_size,
            pages=pages, exams=exams[start:end],
        )

    # ── File uploads ──────────────────────────────────────────────────────────

    async def save_answer_key(
        self, user_id, exam_id: uuid.UUID, file: UploadFile
    ) -> dict:
        """
        Validate and persist the answer key file to disk.
        Returns metadata dict.  TODO: persist to AnswerKey DB table.
        """
        fname = file.filename or "answer_key"
        ext   = fname.rsplit(".", 1)[-1].lower() if "." in fname else ""
        if ext not in _ALLOWED_KEY_EXT:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"Unsupported format '.{ext}'. Allowed: PDF, DOCX, TXT.",
            )
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        if len(content) > _MAX_KEY_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File size {len(content)//1024//1024:.1f} MB exceeds the 20 MB limit.",
            )

        _KEY_SUBDIR.mkdir(parents=True, exist_ok=True)
        stored_name = f"{exam_id}_{uuid.uuid4().hex[:8]}.{ext}"
        dest_path   = _KEY_SUBDIR / stored_name

        await asyncio.to_thread(dest_path.write_bytes, content)
        logger.info("save_answer_key: exam=%s file=%s size=%d", exam_id, stored_name, len(content))

        return {
            "file_id":  str(uuid.uuid4()),
            "exam_id":  str(exam_id),
            "filename": fname,
            "stored":   stored_name,
            "file_type": file.content_type or f"application/{ext}",
            "file_size": len(content),
            "status":   "uploaded",
            "message":  "Answer key uploaded successfully.",
        }

    async def upload_sheets(
        self,
        user_id,
        files: list[UploadFile],
    ) -> BulkSheetUploadResponse:
        """
        Validate and persist multiple answer sheet files.
        Uses UploadService for each file to ensure identical validation.
        """
        from services.upload_service import UploadService  # noqa: PLC0415

        svc      = UploadService(self.db)
        uploaded : list[SheetUploadItem]  = []
        errors   : list[SheetUploadError] = []

        if len(files) > _MAX_BULK_FILES:
            raise HTTPException(
                status_code=400,
                detail=f"Maximum {_MAX_BULK_FILES} files per upload request.",
            )

        for file in files:
            try:
                result = await svc.upload_answer_sheet(
                    file,
                    user_id=str(user_id) if user_id is not None else None,
                )
                uploaded.append(SheetUploadItem(
                    id                = result.id,
                    original_filename = result.original_filename,
                    stored_filename   = result.stored_filename,
                    file_size_kb      = round(result.file_size / 1_024, 1),
                    status            = "uploaded",
                ))
            except HTTPException as exc:
                errors.append(SheetUploadError(
                    filename = file.filename or "unknown",
                    reason   = exc.detail,
                ))
            except Exception as exc:
                errors.append(SheetUploadError(
                    filename = file.filename or "unknown",
                    reason   = str(exc),
                ))

        if not uploaded and errors:
            raise HTTPException(status_code=400, detail="No valid files were uploaded.")

        logger.info(
            "upload_sheets: user=%s success=%d failed=%d",
            user_id, len(uploaded), len(errors),
        )
        return BulkSheetUploadResponse(
            total_received = len(files),
            success_count  = len(uploaded),
            failed_count   = len(errors),
            uploaded       = uploaded,
            errors         = errors,
        )

    # ── Evaluation ────────────────────────────────────────────────────────────

    async def start_evaluation(
        self, user_id, request: StartEvaluationRequest
    ) -> StartEvaluationResponse:
        """
        Mark answer sheets as queued for evaluation.

        In a full production system this would push Celery tasks onto the
        OCR + grading queue.  Here we update grading_status to PROCESSING
        and log the intent.

        TODO: integrate with Celery task queue.
        """
        now = _utcnow()

        # Determine which sheets to evaluate
        if request.mode == EvalMode.SPECIFIC:
            if not request.sheet_ids:
                raise HTTPException(status_code=422, detail="sheet_ids required when mode='specific'.")
            stmt = (
                sa.select(AnswerSheet)
                .where(AnswerSheet.user_id == user_id)
                .where(AnswerSheet.id.in_(request.sheet_ids))
            )
        elif request.mode == EvalMode.ALL_SHEETS:
            stmt = sa.select(AnswerSheet).where(AnswerSheet.user_id == user_id)
        else:  # ALL_PENDING
            stmt = (
                sa.select(AnswerSheet)
                .where(AnswerSheet.user_id == user_id)
                .where(AnswerSheet.grading_status.in_([
                    ProcessStatus.UPLOADED, ProcessStatus.FAILED,
                ]))
            )

        sheets = (await self.db.execute(stmt)).scalars().all()

        # Apply optional subject / class filters via mock
        if request.subject:
            sheets = [s for s in sheets if _mock_result(s)["subject"].lower() == request.subject.lower()]
        if request.class_name:
            sheets = [s for s in sheets if _mock_result(s)["class_name"].lower() == request.class_name.lower()]

        queued_items: list[EvalSheetItem] = []
        skipped = 0

        for sheet in sheets:
            prev_status = _sheet_status(sheet)
            if prev_status == "completed" and request.mode != EvalMode.ALL_SHEETS:
                skipped += 1
                continue

            # Mark as queued for processing
            sheet.grading_status = ProcessStatus.PROCESSING
            sheet.ocr_status     = ProcessStatus.PROCESSING

            queued_items.append(EvalSheetItem(
                sheet_id          = sheet.id,
                original_filename = sheet.original_filename,
                previous_status   = prev_status,
                new_status        = "grading_running",
            ))

        await self.db.commit()
        logger.info(
            "start_evaluation: user=%s mode=%s queued=%d skipped=%d",
            user_id, request.mode, len(queued_items), skipped,
        )

        return StartEvaluationResponse(
            queued     = len(queued_items),
            skipped    = skipped,
            sheets     = queued_items,
            started_at = now,
        )

    # ── Results ───────────────────────────────────────────────────────────────

    async def get_sheet_detail(self, user_id: str, sheet_id: str) -> SheetEvaluationDetail:
        """Return evaluation metadata for a single answer sheet."""
        from models.manual_evaluation import ManualEvaluation  # noqa: PLC0415

        result = await self.db.execute(
            select(AnswerSheet).where(
                AnswerSheet.id == sheet_id,
                AnswerSheet.user_id == str(user_id),
            )
        )
        sheet: AnswerSheet | None = result.scalar_one_or_none()
        if sheet is None:
            raise HTTPException(status_code=404, detail="Answer sheet not found.")

        ev_result = await self.db.execute(
            select(ManualEvaluation).where(ManualEvaluation.sheet_id == sheet_id)
        )
        ev = ev_result.scalar_one_or_none()

        if not sheet.extracted_student_info:
            try:
                await extract_and_persist_sheet_info(self.db, sheet)
                await self.db.flush()
            except Exception:
                logger.exception("get_sheet_detail: extraction failed sheet=%s", sheet_id)

        extracted = sheet.extracted_student_info or {}
        manual_dict = {}
        if ev:
            manual_dict = {
                "student_name": ev.student_name,
                "roll_number":  ev.roll_number,
                "class_name":   ev.class_name,
                "section":      ev.section,
                "student_email": getattr(ev, "student_email", None),
            }
        merged = merged_student_fields(manual=manual_dict, extracted=extracted)

        row = _sheet_to_result_row_with_eval(sheet, ev) if ev else _sheet_to_result_row(sheet)
        is_pdf = (
            sheet.file_type == "application/pdf"
            or sheet.original_filename.lower().endswith(".pdf")
        )
        return SheetEvaluationDetail(
            id=sheet.id,
            original_filename=sheet.original_filename,
            display_name=_sheet_display_label(sheet, ev),
            file_type=sheet.file_type,
            is_pdf=is_pdf,
            subject=ev.subject if ev and ev.subject else row.subject,
            class_name=merged.get("class_name") or row.class_name,
            student_name=merged.get("student_name"),
            roll_number=merged.get("roll_number"),
            section=merged.get("section"),
            student_email=merged.get("email"),
            extracted_student_info=extracted or None,
            upload_status=sheet.upload_status,
            ocr_status=sheet.ocr_status,
            grading_status=row.grading_status,
            marks=row.marks if row.grading_status == "completed" else None,
            max_marks=row.max_marks if row.grading_status == "completed" else None,
            percentage=row.percentage if row.grading_status == "completed" else None,
            grade=row.grade if row.grading_status == "completed" else None,
            uploaded_at=sheet.created_at,
            graded_at=row.graded_at,
            teacher_comment=row.teacher_comment,
            file_url=build_file_api_url(sheet.id),
            static_url=build_static_file_url(sheet.file_path),
        )

    async def get_results(
        self,
        user_id,
        page:       int           = 1,
        page_size:  int           = 20,
        subject:    Optional[str] = None,
        class_name: Optional[str] = None,
        from_date               = None,
        to_date                 = None,
        search:     Optional[str] = None,
    ) -> TeacherResultsResponse:
        """Paginated results view across all this teacher's answer sheets."""
        from models.manual_evaluation import ManualEvaluation  # noqa: PLC0415

        all_sheets = await self._teacher_sheets(
            user_id, subject=subject, class_name=class_name,
            from_date=from_date, to_date=to_date,
        )

        # Batch-load all saved evaluations for these sheets in one query
        if all_sheets:
            sheet_ids = [s.id for s in all_sheets]
            ev_result = await self.db.execute(
                select(ManualEvaluation).where(ManualEvaluation.sheet_id.in_(sheet_ids))
            )
            eval_map: dict[str, ManualEvaluation] = {
                ev.sheet_id: ev for ev in ev_result.scalars().all()
            }
        else:
            eval_map = {}

        rows: list[TeacherResultRow] = [
            _sheet_to_result_row_with_eval(s, eval_map.get(s.id))
            for s in all_sheets
        ]

        if search:
            q = search.lower()
            rows = [
                r for r in rows
                if q in (r.original_filename or "").lower()
                or q in (r.display_name or "").lower()
                or q in (r.student_name or "").lower()
                or q in (r.roll_number or "").lower()
                or q in (r.subject or "").lower()
                or q in (r.exam_name or "").lower()
                or q in (r.class_name or "").lower()
            ]

        # Aggregate stats across all (unfiltered-by-pagination) completed rows
        comp = [r for r in rows if r.grading_status == "completed"]
        if comp:
            marks_list  = [r.marks for r in comp]
            class_avg   = round(sum(r.percentage for r in comp) / len(comp), 1)
            high        = max(marks_list)
            low         = min(marks_list)
            pass_cnt    = sum(1 for r in comp if r.percentage >= PASS_THRESHOLD_PCT)
            fail_cnt    = len(comp) - pass_cnt
            pass_pct    = round(pass_cnt / len(comp) * 100, 1) if comp else 0.0
        else:
            class_avg = high = low = pass_pct = 0.0
            pass_cnt  = fail_cnt = 0

        total  = len(rows)
        start  = (page - 1) * page_size
        end    = start + page_size
        pages  = max(1, -(-total // page_size))

        return TeacherResultsResponse(
            total           = total,
            page            = page,
            page_size       = page_size,
            pages           = pages,
            results         = rows[start:end],
            class_average   = class_avg,
            highest_marks   = high,
            lowest_marks    = low,
            pass_count      = pass_cnt,
            fail_count      = fail_cnt,
            pass_percentage = pass_pct,
        )

    # ── Exports ───────────────────────────────────────────────────────────────

    async def export_excel(
        self,
        user_id,
        subject:          Optional[str] = None,
        class_name:       Optional[str] = None,
        from_date         = None,
        to_date           = None,
        include_feedback: bool = True,
        pass_mark:        float = 33.0,
    ) -> tuple[bytes, str]:
        """
        Generate Excel workbook from saved manual evaluations.

        Each row contains the full evaluation data — student info, per-question
        marks, totals, grade, pass/fail — read directly from the
        `manual_evaluations` table.  Sheets without a saved evaluation are
        included with empty marks so the teacher can see which are outstanding.
        """
        from models.manual_evaluation import ManualEvaluation  # noqa: PLC0415

        all_sheets = await self._teacher_sheets(
            user_id, subject=subject, class_name=class_name,
            from_date=from_date, to_date=to_date,
        )

        # ── Load all evaluations in one query ────────────────────────────────
        if all_sheets:
            sheet_ids = [s.id for s in all_sheets]
            ev_result = await self.db.execute(
                select(ManualEvaluation).where(
                    ManualEvaluation.sheet_id.in_(sheet_ids)
                )
            )
            eval_map: dict[str, ManualEvaluation] = {
                ev.sheet_id: ev for ev in ev_result.scalars().all()
            }
        else:
            eval_map = {}

        # ── Find max question count across all evaluations ───────────────────
        max_q = max(
            (len(ev.questions or []) for ev in eval_map.values()),
            default=0,
        )

        today_str = _utcnow().strftime("%d %b %Y")

        # ── Build rows ───────────────────────────────────────────────────────
        rows = []
        for s in all_sheets:
            ev: Optional[ManualEvaluation] = eval_map.get(s.id)
            questions = ev.questions if ev else []
            q_marks   = [float(q.get("awarded", 0)) for q in questions]

            manual_dict = {}
            if ev:
                manual_dict = {
                    "student_name": ev.student_name,
                    "roll_number":  ev.roll_number,
                    "class_name":   ev.class_name,
                    "section":      ev.section,
                    "student_email": getattr(ev, "student_email", None),
                }
            merged = merged_student_fields(
                manual=manual_dict,
                extracted=s.extracted_student_info or {},
            )
            student_label = format_student_display_label(
                merged.get("student_name"), merged.get("roll_number"),
            )
            if student_label == "Unknown Student":
                student_label = s.original_filename

            rows.append({
                "student_name":    student_label,
                "roll_number":     merged.get("roll_number") or "—",
                "class_name":      merged.get("class_name") or "—",
                "section":         merged.get("section") or "—",
                "subject":         (ev.subject       if ev and ev.subject       else "—"),
                "exam_name":       (ev.exam_name     if ev and ev.exam_name     else "—"),
                "teacher_name":    (ev.teacher_name  if ev and ev.teacher_name  else "—"),
                "teacher_email":   (
                    (ev.teacher_email if ev and ev.teacher_email else None)
                    or merged.get("email")
                    or "—"
                ),
                "q_marks":         q_marks,
                "total_awarded":   ev.total_awarded if ev else 0.0,
                "total_max":       ev.total_max     if ev else 0.0,
                "percentage":      ev.percentage    if ev else 0.0,
                "grade":           ev.grade         if ev else "—",
                "pass_fail":       ev.pass_fail     if ev else "—",
                "evaluation_date": (
                    ev.evaluation_date.strftime("%d %b %Y")
                    if ev and ev.evaluation_date
                    else (ev.updated_at.strftime("%d %b %Y") if ev else today_str)
                ),
                "feedback": (
                    "; ".join(
                        q.get("feedback", "") for q in questions if q.get("feedback")
                    )
                    if include_feedback else ""
                ),
                "has_eval": ev is not None,
            })

        from models.topic_analytics import StudentTopicStat, TopicQuestionResult  # noqa: PLC0415

        weak_q_result = await self.db.execute(
            sa.select(TopicQuestionResult)
            .where(TopicQuestionResult.teacher_id == str(user_id))
            .where(TopicQuestionResult.is_weak.is_(True))
            .order_by(
                TopicQuestionResult.student_name,
                TopicQuestionResult.topic,
                TopicQuestionResult.question_number,
            )
        )
        weak_question_rows = [
            {
                "student_name":    r.student_name or "—",
                "roll_number":     r.roll_number or "—",
                "subject":         r.subject,
                "chapter":         r.chapter,
                "topic":           r.topic,
                "question_number": r.question_number,
                "accuracy_pct":    f"{r.accuracy_pct:.1f}%",
                "evaluated_at":    r.evaluated_at.strftime("%d %b %Y") if r.evaluated_at else "",
            }
            for r in weak_q_result.scalars().all()
        ]

        summary_result = await self.db.execute(
            sa.select(StudentTopicStat)
            .where(StudentTopicStat.teacher_id == str(user_id))
            .order_by(StudentTopicStat.student_name, StudentTopicStat.topic)
        )
        topic_summary_rows = [
            {
                "student_name":      s.student_name or s.roll_number or "—",
                "subject":           s.subject,
                "chapter":           s.chapter,
                "topic":             s.topic,
                "weak_count":        s.weak_count,
                "attempt_count":     s.attempt_count,
                "accuracy_pct":      f"{s.accuracy_pct:.1f}%",
                "improvement_delta": f"{s.improvement_delta:+.1f}%",
            }
            for s in summary_result.scalars().all()
        ]

        xlsx_bytes = await asyncio.to_thread(
            _build_manual_eval_xlsx,
            rows, max_q,
            subject    or "All Subjects",
            class_name or "All Classes",
            include_feedback,
            weak_question_rows,
            topic_summary_rows,
        )
        today    = _utcnow().strftime("%Y%m%d")
        filename = f"TopperGrade_Evaluations_{today}.xlsx"
        return xlsx_bytes, filename

    async def export_pdf(
        self,
        user: User,
        subject:    Optional[str] = None,
        class_name: Optional[str] = None,
        from_date   = None,
        to_date     = None,
    ) -> tuple[bytes, str]:
        """Generate class-level PDF result report."""
        results_page = await self.get_results(
            user.id,
            page=1, page_size=5_000,
            subject=subject, class_name=class_name,
            from_date=from_date, to_date=to_date,
        )
        rows      = results_page.results
        cls_label = class_name or "All Classes"
        sub_label = subject    or "All Subjects"

        pdf_bytes = await asyncio.to_thread(
            _build_class_pdf_sync,
            user.name,
            rows,
            cls_label,
            sub_label,
        )
        today    = _utcnow().strftime("%Y%m%d")
        filename = f"TopperGrade_ClassResults_{today}.pdf"
        return pdf_bytes, filename
