"""
backend/services/export_service.py

Excel (.xlsx) and CSV export service for TopperGrade exam results.

Architecture
------------
ExportService
  ├── fetch_rows()        — async: fetch graded results from DB → list[ExportRow]
  ├── to_dataframe()      — sync:  build a clean, typed Pandas DataFrame
  ├── build_excel()       — sync:  multi-sheet .xlsx with openpyxl styling
  ├── build_csv()         — sync:  RFC-4180 compliant CSV bytes
  └── stream_excel() / stream_csv()
                          — async entry points → returns (bytes, filename, content_type)

Excel workbook structure
------------------------
  Sheet 1 — "Results"       : one row per student, formatted table with header
  Sheet 2 — "Analytics"     : summary stats block (avg, highest, lowest, pass %)
  Sheet 3 — "Grade Chart"   : grade distribution data for chart rendering
  Sheet 4 — "Info"          : export metadata (generated at, by, exam, etc.)

The heavy CPU work (DataFrame build, openpyxl render) runs inside
asyncio.to_thread() so it never blocks the FastAPI event loop.
"""

import asyncio
import io
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import (
    Alignment,
    Border,
    Font,
    PatternFill,
    Side,
)
from openpyxl.utils import get_column_letter

from schemas.export import ExportQueryParams, ExportRow, SortField, SortOrder

logger = logging.getLogger(__name__)

# ─── Palette ──────────────────────────────────────────────────────────────────

_INDIGO     = "4F46E5"
_INDIGO_LT  = "EEF2FF"
_EMERALD    = "059669"
_RED        = "DC2626"
_AMBER      = "D97706"
_GRAY_DARK  = "374151"
_GRAY_LT    = "F9FAFB"
_WHITE      = "FFFFFF"

_GRADE_FILL = {
    "A+": "D1FAE5",  # green-100
    "A":  "DCFCE7",
    "B+": "FEF9C3",  # yellow-100
    "B":  "FEF3C7",
    "C":  "FFEDD5",  # orange-100
    "D":  "FEE2E2",  # red-100
    "F":  "FECACA",
}

_PASS_FILL = "D1FAE5"   # green
_FAIL_FILL = "FEE2E2"   # red


# ═══════════════════════════════════════════════════════════════════════════════
# MOCK DATA HELPERS
# ═══════════════════════════════════════════════════════════════════════════════
# These are used until a real ORM query is wired.
# Replace _mock_fetch_rows() with an actual DB query in production.

def _make_mock_rows(exam_id: uuid.UUID, params: ExportQueryParams) -> list[ExportRow]:
    """Generate realistic stub data for the given exam."""
    import random
    random.seed(int(exam_id.int % 10_000))

    names = [
        "Aarav Sharma",  "Priya Patel",   "Rohit Verma",  "Sneha Gupta",
        "Amit Kumar",    "Deepa Nair",    "Rahul Joshi",  "Kavya Reddy",
        "Vikas Singh",   "Ananya Iyer",   "Manish Yadav", "Pooja Mehta",
    ]
    subjects = ["Mathematics", "Science", "English", "Social Science", "Hindi"]
    exam_name = "Unit Test 1"
    subject   = subjects[int(exam_id.int % len(subjects))]
    max_marks = 50.0
    pass_mark = params.pass_mark

    rows: list[ExportRow] = []
    for i, name in enumerate(names, start=1):
        marks = round(random.uniform(10, 50), 1)
        pct   = round(marks / max_marks * 100, 2)
        grade = (
            "A+" if pct >= 90 else "A"  if pct >= 80 else
            "B+" if pct >= 70 else "B"  if pct >= 60 else
            "C"  if pct >= 50 else "D"  if pct >= 33 else "F"
        )
        rows.append(ExportRow(
            rank           = i,
            student_name   = name,
            roll_number    = f"R{10000 + i}",
            class_name     = "Class 10 A",
            exam_name      = exam_name,
            subject        = subject,
            exam_date      = "10 Jun 2026",
            marks          = marks,
            max_marks      = max_marks,
            percentage     = pct,
            grade          = grade,
            pass_fail      = "Pass" if pct >= pass_mark else "Fail",
            strengths      = "Good understanding of key concepts." if params.include_feedback else None,
            weaknesses     = "Minor calculation errors." if params.include_feedback else None,
            suggestions    = "Review Chapter 4." if params.include_feedback else None,
            teacher_comment= "Good effort!" if params.include_feedback else None,
            status         = "completed",
        ))

    # ── Sort ──────────────────────────────────────────────────────────────────
    sort_map: dict[SortField, str] = {
        SortField.RANK:       "rank",
        SortField.NAME:       "student_name",
        SortField.ROLL:       "roll_number",
        SortField.MARKS:      "marks",
        SortField.PERCENTAGE: "percentage",
        SortField.GRADE:      "grade",
    }
    key = sort_map[params.sort_by]
    rows.sort(
        key=lambda r: getattr(r, key) or "",
        reverse=(params.sort_order == SortOrder.DESC),
    )
    return rows


# ═══════════════════════════════════════════════════════════════════════════════
# DATAFRAME BUILDER
# ═══════════════════════════════════════════════════════════════════════════════


def _build_dataframe(rows: list[ExportRow], include_feedback: bool) -> pd.DataFrame:
    """Convert ExportRow list → clean Pandas DataFrame."""
    base_cols = [
        ("Rank",         [r.rank         for r in rows]),
        ("Student Name", [r.student_name  for r in rows]),
        ("Roll Number",  [r.roll_number   for r in rows]),
        ("Class",        [r.class_name    for r in rows]),
        ("Exam Name",    [r.exam_name     for r in rows]),
        ("Subject",      [r.subject       for r in rows]),
        ("Exam Date",    [r.exam_date     for r in rows]),
        ("Marks",        [r.marks         for r in rows]),
        ("Max Marks",    [r.max_marks     for r in rows]),
        ("Percentage",   [r.percentage    for r in rows]),
        ("Grade",        [r.grade         for r in rows]),
        ("Pass/Fail",    [r.pass_fail     for r in rows]),
        ("Status",       [r.status        for r in rows]),
    ]
    if include_feedback:
        base_cols += [
            ("Strengths",       [r.strengths        for r in rows]),
            ("Weaknesses",      [r.weaknesses       for r in rows]),
            ("Suggestions",     [r.suggestions      for r in rows]),
            ("Teacher Comment", [r.teacher_comment  for r in rows]),
        ]

    df = pd.DataFrame(dict(base_cols))

    # Type coercions
    df["Marks"]      = pd.to_numeric(df["Marks"],      errors="coerce")
    df["Max Marks"]  = pd.to_numeric(df["Max Marks"],  errors="coerce")
    df["Percentage"] = pd.to_numeric(df["Percentage"], errors="coerce")
    df["Rank"]       = pd.to_numeric(df["Rank"],       errors="coerce", downcast="integer")

    return df


# ═══════════════════════════════════════════════════════════════════════════════
# EXCEL BUILDER
# ═══════════════════════════════════════════════════════════════════════════════


def _thin_border() -> Border:
    s = Side(style="thin", color="E5E7EB")
    return Border(left=s, right=s, top=s, bottom=s)


def _header_font()  -> Font:  return Font(name="Calibri", bold=True, color=_WHITE, size=11)
def _body_font()    -> Font:  return Font(name="Calibri", size=10, color=_GRAY_DARK)
def _title_font()   -> Font:  return Font(name="Calibri", bold=True, size=13, color=_INDIGO)
def _label_font()   -> Font:  return Font(name="Calibri", bold=True, size=10, color=_GRAY_DARK)


def _build_excel_sync(
    df:           pd.DataFrame,
    rows:         list[ExportRow],
    exam_name:    str,
    subject:      Optional[str],
    class_name:   Optional[str],
    exam_date:    Optional[str],
    generated_by: str,
    pass_mark:    float,
) -> bytes:
    """Build the full .xlsx workbook. Runs in a thread pool."""
    wb = Workbook()

    # ── Sheet 1: Results ──────────────────────────────────────────────────────
    ws = wb.active
    assert ws is not None
    ws.title = "Results"

    # Title banner
    ws.merge_cells("A1:N1")
    title_cell = ws["A1"]
    title_cell.value = f"TopperGrade — {exam_name} | Result Export"
    title_cell.font  = Font(name="Calibri", bold=True, size=14, color=_WHITE)
    title_cell.fill  = PatternFill("solid", fgColor=_INDIGO)
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30

    # Sub-info row
    info_parts = []
    if subject:    info_parts.append(f"Subject: {subject}")
    if class_name: info_parts.append(f"Class: {class_name}")
    if exam_date:  info_parts.append(f"Date: {exam_date}")
    ws.merge_cells("A2:N2")
    info_cell = ws["A2"]
    info_cell.value     = "   ·   ".join(info_parts) if info_parts else ""
    info_cell.font      = Font(name="Calibri", size=10, color="6B7280")
    info_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 18

    # Column headers (row 3)
    headers = list(df.columns)
    header_fill = PatternFill("solid", fgColor=_INDIGO)

    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=3, column=col_idx, value=header)
        cell.font      = _header_font()
        cell.fill      = header_fill
        cell.border    = _thin_border()
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[3].height = 20

    # Data rows (start at row 4)
    for row_idx, df_row in enumerate(df.itertuples(index=False), start=4):
        row_fill = PatternFill("solid", fgColor=_GRAY_LT if row_idx % 2 == 0 else _WHITE)
        for col_idx, val in enumerate(df_row, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            cell.font      = _body_font()
            cell.border    = _thin_border()
            cell.alignment = Alignment(vertical="center", wrap_text=(col_idx > 13))

            # Per-cell conditional formatting
            header = headers[col_idx - 1]
            if header == "Grade" and val in _GRADE_FILL:
                cell.fill = PatternFill("solid", fgColor=_GRADE_FILL[val])
            elif header == "Pass/Fail":
                cell.fill = PatternFill(
                    "solid",
                    fgColor=_PASS_FILL if val == "Pass" else _FAIL_FILL,
                )
                cell.font = Font(
                    name="Calibri", size=10, bold=True,
                    color=_EMERALD if val == "Pass" else _RED,
                )
            elif header == "Percentage" and isinstance(val, (int, float)):
                color = (
                    _EMERALD if val >= 80 else
                    _AMBER   if val >= 50 else
                    _RED
                )
                cell.font = Font(name="Calibri", size=10, bold=True, color=color)
            else:
                cell.fill = row_fill

        ws.row_dimensions[row_idx].height = 18

    # ── Auto-fit column widths ────────────────────────────────────────────────
    col_widths = {
        "Rank": 6, "Student Name": 22, "Roll Number": 14, "Class": 14,
        "Exam Name": 28, "Subject": 18, "Exam Date": 14,
        "Marks": 10, "Max Marks": 10, "Percentage": 13, "Grade": 9,
        "Pass/Fail": 11, "Status": 13,
        "Strengths": 40, "Weaknesses": 40, "Suggestions": 40, "Teacher Comment": 40,
    }
    for col_idx, header in enumerate(headers, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = col_widths.get(header, 18)

    # Freeze header rows
    ws.freeze_panes = "A4"

    # ── Sheet 2: Analytics ────────────────────────────────────────────────────
    ws2 = wb.create_sheet("Analytics")

    marks_series = df["Marks"].dropna()
    pct_series   = df["Percentage"].dropna()
    pass_count   = int((pct_series >= pass_mark).sum())
    fail_count   = len(pct_series) - pass_count
    pass_pct     = round(pass_count / len(pct_series) * 100, 2) if len(pct_series) else 0

    stats = [
        ("Exam Name",       exam_name),
        ("Subject",         subject or "—"),
        ("Class",           class_name or "—"),
        ("Total Students",  len(marks_series)),
        ("Average Marks",   round(float(marks_series.mean()), 2) if len(marks_series) else 0),
        ("Highest Marks",   float(marks_series.max()) if len(marks_series) else 0),
        ("Lowest Marks",    float(marks_series.min()) if len(marks_series) else 0),
        ("Median Marks",    round(float(marks_series.median()), 2) if len(marks_series) else 0),
        ("Std Deviation",   round(float(marks_series.std()), 2) if len(marks_series) else 0),
        ("Pass Count",      pass_count),
        ("Fail Count",      fail_count),
        ("Pass Percentage", f"{pass_pct} %"),
        ("Pass Mark (≥)",   f"{pass_mark} %"),
        ("Generated At",    datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC")),
        ("Generated By",    generated_by),
    ]

    ws2.merge_cells("A1:B1")
    hdr = ws2["A1"]
    hdr.value     = "Analytics Summary"
    hdr.font      = _title_font()
    hdr.alignment = Alignment(horizontal="center")
    ws2.row_dimensions[1].height = 26

    for r_idx, (label, value) in enumerate(stats, start=2):
        lc = ws2.cell(row=r_idx, column=1, value=label)
        vc = ws2.cell(row=r_idx, column=2, value=value)
        lc.font  = _label_font()
        vc.font  = _body_font()
        lc.fill  = PatternFill("solid", fgColor=_INDIGO_LT if r_idx % 2 == 0 else _WHITE)
        vc.fill  = lc.fill
        lc.border = _thin_border()
        vc.border = _thin_border()
        lc.alignment = Alignment(vertical="center")
        vc.alignment = Alignment(vertical="center")

    ws2.column_dimensions["A"].width = 24
    ws2.column_dimensions["B"].width = 28

    # ── Sheet 3: Grade Chart ──────────────────────────────────────────────────
    ws3 = wb.create_sheet("Grade Distribution")
    grade_order = ["A+", "A", "B+", "B", "C", "D", "F"]
    grade_counts = df["Grade"].value_counts().to_dict()

    ws3["A1"].value = "Grade"
    ws3["B1"].value = "Count"
    ws3["A1"].font  = _label_font()
    ws3["B1"].font  = _label_font()

    for i, grade in enumerate(grade_order, start=2):
        ws3.cell(row=i, column=1).value = grade
        ws3.cell(row=i, column=2).value = grade_counts.get(grade, 0)

    # Bar chart
    chart = BarChart()
    chart.type              = "col"
    chart.title             = "Grade Distribution"
    chart.y_axis.title      = "Number of Students"
    chart.x_axis.title      = "Grade"
    chart.shape             = 4
    chart.width             = 16
    chart.height            = 10

    data = Reference(ws3, min_col=2, min_row=1, max_row=len(grade_order) + 1)
    cats = Reference(ws3, min_col=1, min_row=2, max_row=len(grade_order) + 1)
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(cats)
    ws3.add_chart(chart, "D2")

    ws3.column_dimensions["A"].width = 10
    ws3.column_dimensions["B"].width = 12

    # ── Sheet 4: Info ─────────────────────────────────────────────────────────
    ws4 = wb.create_sheet("Info")
    ws4["A1"].value = "TopperGrade Export Information"
    ws4["A1"].font  = _title_font()
    info_lines = [
        ("Product",        "TopperGrade — AI Powered Answer Sheet Grading"),
        ("Export Format",  "Microsoft Excel (.xlsx)"),
        ("Sheets",         "Results · Analytics · Grade Distribution · Info"),
        ("Pass Threshold", f"{pass_mark}%"),
    ]
    for i, (lbl, val) in enumerate(info_lines, start=2):
        ws4.cell(row=i, column=1).value = lbl
        ws4.cell(row=i, column=2).value = val
        ws4.cell(row=i, column=1).font  = _label_font()
        ws4.cell(row=i, column=2).font  = _body_font()

    ws4.column_dimensions["A"].width = 20
    ws4.column_dimensions["B"].width = 50

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ─── CSV builder ──────────────────────────────────────────────────────────────


def _build_csv_sync(df: pd.DataFrame) -> bytes:
    buf = io.StringIO()
    df.to_csv(buf, index=False, encoding="utf-8")
    return buf.getvalue().encode("utf-8-sig")   # BOM prefix for Excel compatibility


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC SERVICE
# ═══════════════════════════════════════════════════════════════════════════════


class ExportService:
    """
    Stateless async service for generating Excel and CSV exports.

    Usage
    -----
        content, filename, mime = await ExportService().stream_excel(exam_id, params, teacher_name)
    """

    # ── Data fetch ────────────────────────────────────────────────────────────

    async def fetch_rows(
        self,
        exam_id: uuid.UUID,
        params:  ExportQueryParams,
        db=None,                     # AsyncSession — injected from the API layer
    ) -> tuple[list[ExportRow], str, Optional[str], Optional[str], Optional[str]]:
        """
        Fetch graded results from the DB and return
          (rows, exam_name, subject, class_name, exam_date_str).

        TODO: Replace the mock below with a real ORM query once the
              Exam and GradingResult models are available.
        """
        rows = await asyncio.to_thread(_make_mock_rows, exam_id, params)
        exam_name  = rows[0].exam_name  if rows else "Unknown Exam"
        subject    = rows[0].subject    if rows else None
        class_name = rows[0].class_name if rows else None
        exam_date  = rows[0].exam_date  if rows else None
        return rows, exam_name, subject, class_name, exam_date

    # ── Excel stream ──────────────────────────────────────────────────────────

    async def stream_excel(
        self,
        exam_id:      uuid.UUID,
        params:       ExportQueryParams,
        generated_by: str = "TopperGrade",
        db=None,
    ) -> tuple[bytes, str, str]:
        """
        Returns (xlsx_bytes, filename, content_type).
        """
        rows, exam_name, subject, class_name, exam_date = await self.fetch_rows(
            exam_id, params, db
        )
        if not rows:
            raise ValueError(f"No graded results found for exam {exam_id}.")

        df = await asyncio.to_thread(
            _build_dataframe, rows, params.include_feedback
        )
        xlsx_bytes = await asyncio.to_thread(
            _build_excel_sync,
            df, rows, exam_name, subject, class_name, exam_date,
            generated_by, params.pass_mark,
        )

        safe_name = exam_name.replace(" ", "_").replace("/", "-")[:40]
        filename  = f"TopperGrade_{safe_name}_Results.xlsx"
        logger.info(
            "stream_excel: exam_id=%s rows=%d size=%d bytes",
            exam_id, len(rows), len(xlsx_bytes),
        )
        return xlsx_bytes, filename, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    # ── CSV stream ────────────────────────────────────────────────────────────

    async def stream_csv(
        self,
        exam_id:      uuid.UUID,
        params:       ExportQueryParams,
        generated_by: str = "TopperGrade",
        db=None,
    ) -> tuple[bytes, str, str]:
        """
        Returns (csv_bytes, filename, content_type).
        """
        rows, exam_name, *_ = await self.fetch_rows(exam_id, params, db)
        if not rows:
            raise ValueError(f"No graded results found for exam {exam_id}.")

        df = await asyncio.to_thread(
            _build_dataframe, rows, params.include_feedback
        )
        csv_bytes = await asyncio.to_thread(_build_csv_sync, df)

        safe_name = exam_name.replace(" ", "_").replace("/", "-")[:40]
        filename  = f"TopperGrade_{safe_name}_Results.csv"
        logger.info(
            "stream_csv: exam_id=%s rows=%d size=%d bytes",
            exam_id, len(rows), len(csv_bytes),
        )
        return csv_bytes, filename, "text/csv; charset=utf-8"
