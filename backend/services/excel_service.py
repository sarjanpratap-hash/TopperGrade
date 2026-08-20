"""
services/excel_service.py

Excel and CSV Result Generator for TopperGrade.

Responsibility
--------------
Converts a list of StudentResultRow objects into a professionally styled
Microsoft Excel (.xlsx) or CSV file, ready for immediate download via
FastAPI's StreamingResponse — no database lookup required.

Difference from services/export_service.py
-------------------------------------------
| Feature            | ExportService          | ExcelService              |
|--------------------|------------------------|---------------------------|
| Data source        | DB query by exam_id    | Direct data (in-memory)   |
| Sheets             | 4 sheets + bar chart   | 2 sheets (Results + Info) |
| Primary use-case   | Teacher exports        | Post-evaluation download  |
| pandas dependency  | Yes                    | No (openpyxl only)        |
| Auth requirement   | TEACHER / ADMIN        | Any authenticated user    |

Excel workbook structure
-------------------------
  Sheet 1 — "Results"       : title banner + header row + one row per student
  Sheet 2 — "Summary"       : pass/fail stats + grade distribution

Columns in the Results sheet
-----------------------------
  Rank · Student Name · Roll Number · Class · Subject ·
  Total Marks · Max Marks · Percentage · Grade · Pass/Fail ·
  Evaluation Date · Feedback (when include_feedback=True)

All CPU-bound openpyxl work runs in asyncio.to_thread().
"""

from __future__ import annotations

import asyncio
import io
import logging
from datetime import datetime, timezone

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

from schemas.result import BulkResultRequest, StudentResultRow

logger = logging.getLogger("toppergrade.services.excel")


# ═══════════════════════════════════════════════════════════════════════════════
# PALETTE
# ═══════════════════════════════════════════════════════════════════════════════

_BRAND      = "4F46E5"   # indigo-600
_BRAND_LT   = "EEF2FF"   # indigo-50
_BRAND_MD   = "C7D2FE"   # indigo-200
_EMERALD    = "059669"   # green-600
_RED        = "DC2626"   # red-600
_AMBER      = "D97706"   # amber-600
_GRAY_DARK  = "374151"   # gray-700
_GRAY_LT    = "F9FAFB"   # gray-50
_WHITE      = "FFFFFF"

_GRADE_COLOUR: dict[str, str] = {
    "A+": "D1FAE5",   # green-100
    "A":  "DCFCE7",   # green-50
    "B+": "FEF9C3",   # yellow-100
    "B":  "FEF3C7",   # yellow-50
    "C":  "FFEDD5",   # orange-100
    "D":  "FEE2E2",   # red-100
    "F":  "FECACA",   # red-200
}

_PASS_BG = "D1FAE5"
_FAIL_BG = "FEE2E2"


# ═══════════════════════════════════════════════════════════════════════════════
# STYLE HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def _side(color: str = "E5E7EB") -> Side:
    return Side(style="thin", color=color)


def _border() -> Border:
    s = _side()
    return Border(left=s, right=s, top=s, bottom=s)


def _font_title()  -> Font: return Font(name="Calibri", bold=True, size=14, color=_WHITE)
def _font_header() -> Font: return Font(name="Calibri", bold=True, size=11, color=_WHITE)
def _font_label()  -> Font: return Font(name="Calibri", bold=True, size=10, color=_GRAY_DARK)
def _font_body()   -> Font: return Font(name="Calibri",             size=10, color=_GRAY_DARK)
def _font_pct(pct: float) -> Font:
    color = _EMERALD if pct >= 80 else _AMBER if pct >= 50 else _RED
    return Font(name="Calibri", bold=True, size=10, color=color)
def _font_pf(is_pass: bool) -> Font:
    return Font(name="Calibri", bold=True, size=10,
                color=_EMERALD if is_pass else _RED)


def _fill(hex_color: str) -> PatternFill:
    return PatternFill("solid", fgColor=hex_color)


def _center(wrap: bool = False) -> Alignment:
    return Alignment(horizontal="center", vertical="center", wrap_text=wrap)


def _vcenter(wrap: bool = False) -> Alignment:
    return Alignment(vertical="center", wrap_text=wrap)


# ═══════════════════════════════════════════════════════════════════════════════
# INTERNAL BUILDERS  (synchronous — called via to_thread)
# ═══════════════════════════════════════════════════════════════════════════════

def _rank_rows(
    rows: list[StudentResultRow],
    sort_field: str,
    sort_desc: bool,
) -> list[StudentResultRow]:
    """Sort rows and assign sequential Rank values (1-indexed)."""

    _key_map: dict[str, str] = {
        "rank":       "rank",
        "name":       "student_name",
        "roll":       "roll_number",
        "marks":      "total_marks",
        "percentage": "percentage",
        "grade":      "grade",
        "date":       "evaluation_date",
    }
    attr = _key_map.get(sort_field, "total_marks")

    sorted_rows = sorted(
        rows,
        key=lambda r: getattr(r, attr, "") or "",
        reverse=sort_desc,
    )
    # Assign rank by percentage (highest = rank 1) regardless of sort field
    ranked_by_pct = sorted(rows, key=lambda r: r.percentage, reverse=True)
    rank_map = {id(r): i + 1 for i, r in enumerate(ranked_by_pct)}

    for row in sorted_rows:
        object.__setattr__(row, "rank", rank_map[id(row)])  # bypass frozen

    return sorted_rows


def _build_xlsx_sync(
    request:     BulkResultRequest,
    rows:        list[StudentResultRow],
    sort_field:  str  = "percentage",
    sort_desc:   bool = True,
    generated_by: str = "TopperGrade",
) -> bytes:
    """
    Build the full .xlsx workbook (synchronous — call via asyncio.to_thread).

    Returns raw bytes of the saved workbook.
    """
    ranked_rows = _rank_rows(rows, sort_field, sort_desc)
    pass_mark   = request.pass_mark
    include_fb  = request.include_feedback

    wb = Workbook()

    # ─────────────────────────────────────────────────────────────────────────
    # SHEET 1: Results
    # ─────────────────────────────────────────────────────────────────────────
    ws = wb.active
    assert ws is not None
    ws.title = "Results"

    # ── Row 1: Title banner ──────────────────────────────────────────────────
    last_col = 12 if include_fb else 11
    ws.merge_cells(f"A1:{get_column_letter(last_col)}1")
    title_cell = ws["A1"]
    title_cell.value     = f"TopperGrade  |  {request.exam_name}  —  Result Sheet"
    title_cell.font      = _font_title()
    title_cell.fill      = _fill(_BRAND)
    title_cell.alignment = _center()
    ws.row_dimensions[1].height = 32

    # ── Row 2: Subtitle ──────────────────────────────────────────────────────
    ws.merge_cells(f"A2:{get_column_letter(last_col)}2")
    sub = ws["A2"]
    subtitle_parts = [
        f"Class: {request.class_name}",
        f"Subject: {request.subject}",
        f"Max Marks: {int(request.max_marks)}",
    ]
    if request.exam_date:
        subtitle_parts.append(f"Date: {request.exam_date}")
    sub.value     = "   ·   ".join(subtitle_parts)
    sub.font      = Font(name="Calibri", size=10, color="6B7280")
    sub.alignment = _center()
    ws.row_dimensions[2].height = 18

    # ── Row 3: Column headers ─────────────────────────────────────────────────
    _COLS: list[tuple[str, int]] = [
        ("Rank",            6),
        ("Student Name",    22),
        ("Roll Number",     14),
        ("Class",           14),
        ("Subject",         18),
        ("Total Marks",     12),
        ("Max Marks",       12),
        ("Percentage",      13),
        ("Grade",           9),
        ("Pass / Fail",     12),
        ("Evaluation Date", 16),
    ]
    if include_fb:
        _COLS.append(("Feedback", 50))

    for col_idx, (header, width) in enumerate(_COLS, start=1):
        cell = ws.cell(row=3, column=col_idx, value=header)
        cell.font      = _font_header()
        cell.fill      = _fill(_BRAND)
        cell.border    = _border()
        cell.alignment = _center(wrap=True)
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    ws.row_dimensions[3].height = 22

    # Freeze rows 1-3
    ws.freeze_panes = "A4"

    # ── Rows 4 +: Data ────────────────────────────────────────────────────────
    for r_idx, row in enumerate(ranked_rows, start=4):
        is_pass   = row.percentage >= pass_mark
        alt_fill  = _fill(_GRAY_LT if r_idx % 2 == 0 else _WHITE)

        def _cell(col: int, value: object, **kwargs: object) -> None:
            c = ws.cell(row=r_idx, column=col, value=value)
            c.font      = kwargs.get("font",      _font_body())   # type: ignore[arg-type]
            c.fill      = kwargs.get("fill",      alt_fill)       # type: ignore[arg-type]
            c.border    = _border()
            c.alignment = kwargs.get("alignment", _vcenter())     # type: ignore[arg-type]

        _cell(1,  row.rank,           alignment=_center())
        _cell(2,  row.student_name)
        _cell(3,  row.roll_number,    alignment=_center())
        _cell(4,  row.class_name or request.class_name)
        _cell(5,  row.subject)
        _cell(6,  row.total_marks,    alignment=_center())
        _cell(7,  row.max_marks,      alignment=_center())

        # Percentage — colour-coded
        _cell(8,  f"{row.percentage:.1f} %",
              font=_font_pct(row.percentage), alignment=_center())

        # Grade — colour-coded background
        _cell(9,  row.grade,
              fill=_fill(_GRADE_COLOUR.get(row.grade, _WHITE)),
              alignment=_center())

        # Pass / Fail
        _cell(10, "Pass" if is_pass else "Fail",
              font=_font_pf(is_pass),
              fill=_fill(_PASS_BG if is_pass else _FAIL_BG),
              alignment=_center())

        _cell(11, row.evaluation_date, alignment=_center())

        if include_fb:
            _cell(12, row.feedback or "", alignment=_vcenter(wrap=True))

        ws.row_dimensions[r_idx].height = 18

    # ─────────────────────────────────────────────────────────────────────────
    # SHEET 2: Summary
    # ─────────────────────────────────────────────────────────────────────────
    ws2 = wb.create_sheet("Summary")

    # ── Stats block ───────────────────────────────────────────────────────────
    pcts        = [r.percentage for r in rows]
    marks_list  = [r.total_marks for r in rows]
    pass_count  = sum(1 for p in pcts if p >= pass_mark)
    fail_count  = len(pcts) - pass_count
    pass_pct    = round(pass_count / len(pcts) * 100, 2) if pcts else 0.0

    stats: list[tuple[str, object]] = [
        ("Exam Name",        request.exam_name),
        ("Class",            request.class_name),
        ("Subject",          request.subject),
        ("Total Students",   len(rows)),
        ("Average Marks",    round(sum(marks_list) / len(marks_list), 2) if marks_list else 0),
        ("Highest Marks",    max(marks_list) if marks_list else 0),
        ("Lowest Marks",     min(marks_list) if marks_list else 0),
        ("Pass Count",       pass_count),
        ("Fail Count",       fail_count),
        ("Pass Percentage",  f"{pass_pct} %"),
        ("Pass Threshold",   f"{pass_mark} %"),
        ("Generated At",     datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC")),
        ("Generated By",     generated_by),
    ]

    ws2.merge_cells("A1:B1")
    hdr       = ws2["A1"]
    hdr.value = "Exam Summary"
    hdr.font  = Font(name="Calibri", bold=True, size=13, color=_BRAND)
    hdr.alignment = _center()
    ws2.row_dimensions[1].height = 26

    for i, (label, value) in enumerate(stats, start=2):
        lc = ws2.cell(row=i, column=1, value=label)
        vc = ws2.cell(row=i, column=2, value=value)
        bg = _fill(_BRAND_LT if i % 2 == 0 else _WHITE)
        for c in (lc, vc):
            c.font      = _font_label() if c.column == 1 else _font_body()
            c.fill      = bg
            c.border    = _border()
            c.alignment = _vcenter()

    ws2.column_dimensions["A"].width = 22
    ws2.column_dimensions["B"].width = 28

    # ── Grade distribution table + bar chart ──────────────────────────────────
    grade_order  = ["A+", "A", "B+", "B", "C", "D", "F"]
    grade_counts: dict[str, int] = {g: 0 for g in grade_order}
    for row in rows:
        g = row.grade.strip()
        if g in grade_counts:
            grade_counts[g] += 1

    start_row = len(stats) + 4
    ws2.cell(row=start_row,     column=1).value = "Grade"
    ws2.cell(row=start_row,     column=2).value = "Students"
    ws2.cell(row=start_row,     column=1).font  = _font_label()
    ws2.cell(row=start_row,     column=2).font  = _font_label()
    ws2.cell(row=start_row,     column=1).fill  = _fill(_BRAND)
    ws2.cell(row=start_row,     column=2).fill  = _fill(_BRAND)
    ws2.cell(row=start_row,     column=1).font  = _font_header()
    ws2.cell(row=start_row,     column=2).font  = _font_header()

    for i, g in enumerate(grade_order, start=start_row + 1):
        gc = ws2.cell(row=i, column=1, value=g)
        nc = ws2.cell(row=i, column=2, value=grade_counts[g])
        gc.fill = _fill(_GRADE_COLOUR.get(g, _WHITE))
        nc.fill = _fill(_GRADE_COLOUR.get(g, _WHITE))
        for c in (gc, nc):
            c.font      = _font_body()
            c.border    = _border()
            c.alignment = _center()

    # Bar chart
    chart = BarChart()
    chart.type          = "col"
    chart.title         = "Grade Distribution"
    chart.y_axis.title  = "Number of Students"
    chart.x_axis.title  = "Grade"
    chart.width         = 16
    chart.height        = 10
    chart.grouping      = "clustered"

    data_ref = Reference(
        ws2,
        min_col=2,
        min_row=start_row,
        max_row=start_row + len(grade_order),
    )
    cats_ref = Reference(
        ws2,
        min_col=1,
        min_row=start_row + 1,
        max_row=start_row + len(grade_order),
    )
    chart.add_data(data_ref, titles_from_data=True)
    chart.set_categories(cats_ref)
    ws2.add_chart(chart, "D4")

    # ── Serialize ─────────────────────────────────────────────────────────────
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _build_csv_sync(
    request:  BulkResultRequest,
    rows:     list[StudentResultRow],
    pass_mark: float,
) -> bytes:
    """Build a UTF-8 BOM CSV string (Excel-compatible)."""
    include_fb = request.include_feedback

    headers = [
        "Rank", "Student Name", "Roll Number", "Class", "Subject",
        "Total Marks", "Max Marks", "Percentage", "Grade", "Pass/Fail",
        "Evaluation Date",
    ]
    if include_fb:
        headers.append("Feedback")

    lines: list[str] = [",".join(f'"{h}"' for h in headers)]

    ranked_rows = _rank_rows(rows, "percentage", True)

    for row in ranked_rows:
        is_pass = row.percentage >= pass_mark
        values  = [
            str(row.rank or ""),
            row.student_name,
            row.roll_number,
            row.class_name or request.class_name,
            row.subject,
            str(row.total_marks),
            str(row.max_marks),
            f"{row.percentage:.1f}",
            row.grade,
            "Pass" if is_pass else "Fail",
            row.evaluation_date,
        ]
        if include_fb:
            values.append(row.feedback or "")

        escaped = [f'"{str(v).replace(chr(34), chr(34)*2)}"' for v in values]
        lines.append(",".join(escaped))

    csv_text = "\n".join(lines)
    return "\ufeff".encode("utf-8") + csv_text.encode("utf-8")


# ═══════════════════════════════════════════════════════════════════════════════
# MOCK DATA  (replace with DB query in production)
# ═══════════════════════════════════════════════════════════════════════════════

def _mock_rows(request: "ResultExportParams") -> list[StudentResultRow]:  # type: ignore[name-defined]
    """Generates sample rows — used by GET /results/export before DB wiring."""
    import random

    random.seed(42)

    names = [
        "Aarav Sharma",  "Priya Patel",   "Rohit Verma",  "Sneha Gupta",
        "Amit Kumar",    "Deepa Nair",    "Rahul Joshi",  "Kavya Reddy",
        "Vikas Singh",   "Ananya Iyer",   "Manish Yadav", "Pooja Mehta",
        "Karan Malhotra","Sunita Rao",    "Arjun Desai",  "Riya Choudhary",
    ]
    max_marks = 50.0
    today     = datetime.now(timezone.utc).strftime("%d %b %Y")
    rows: list[StudentResultRow] = []

    for i, name in enumerate(names, start=1):
        marks = round(random.uniform(10.0, 50.0), 1)
        pct   = round(marks / max_marks * 100, 2)
        grade = (
            "A+" if pct >= 90 else "A"  if pct >= 80 else
            "B+" if pct >= 70 else "B"  if pct >= 60 else
            "C"  if pct >= 50 else "D"  if pct >= 33 else "F"
        )
        rows.append(StudentResultRow(
            student_name    = name,
            roll_number     = f"R{10000 + i}",
            subject         = request.subject,
            total_marks     = marks,
            max_marks       = max_marks,
            percentage      = pct,
            grade           = grade,
            evaluation_date = today,
            class_name      = request.class_name,
            feedback        = (
                "Good conceptual grasp — needs to improve answer depth."
                if request.include_feedback else None
            ),
        ))

    return rows


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC SERVICE
# ═══════════════════════════════════════════════════════════════════════════════

class ExcelService:
    """
    Stateless async service for generating Excel and CSV result files.

    Two entry points
    ----------------
    stream_bulk(request)
        Accepts a BulkResultRequest with inline student data.
        Used by POST /results/export/bulk after evaluation.

    stream_class(params, generated_by)
        Accepts ResultExportParams (query params from GET /results/export).
        Fetches stub data now; replace _mock_rows() with a real DB query.

    Both return
    -----------
        (bytes, filename, content_type)
    """

    async def stream_bulk(
        self,
        request:      BulkResultRequest,
        generated_by: str = "TopperGrade",
        sort_field:   str = "percentage",
        sort_desc:    bool = True,
    ) -> tuple[bytes, str, str]:
        """
        Generate file bytes from inline result data.

        Returns (file_bytes, filename, content_type).
        """
        rows = request.results

        if request.format.value == "csv":
            file_bytes = await asyncio.to_thread(
                _build_csv_sync, request, rows, request.pass_mark
            )
            ext          = "csv"
            content_type = "text/csv; charset=utf-8"
        else:
            file_bytes = await asyncio.to_thread(
                _build_xlsx_sync,
                request, rows, sort_field, sort_desc, generated_by,
            )
            ext          = "xlsx"
            content_type = (
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )

        safe = request.exam_name.replace(" ", "_").replace("/", "-")[:40]
        filename = f"TopperGrade_{safe}_Results.{ext}"

        logger.info(
            "stream_bulk: exam=%r rows=%d format=%s size=%d bytes",
            request.exam_name, len(rows), ext, len(file_bytes),
        )
        return file_bytes, filename, content_type

    async def stream_class(
        self,
        params:       "ResultExportParams",  # type: ignore[name-defined]
        generated_by: str = "TopperGrade",
    ) -> tuple[bytes, str, str]:
        """
        Generate file bytes from query-param-driven export.

        TODO: Replace _mock_rows() with a real async DB query once the
              Exam and GradingResult ORM models are wired.
        """
        from schemas.result import BulkResultRequest as _BR  # noqa: PLC0415

        rows = await asyncio.to_thread(_mock_rows, params)

        bulk_req = _BR(
            exam_name        = params.exam_name,
            class_name       = params.class_name,
            subject          = params.subject,
            max_marks        = 50.0,
            pass_mark        = params.pass_mark,
            format           = params.format,
            include_feedback = params.include_feedback,
            results          = rows,
        )

        return await self.stream_bulk(
            bulk_req,
            generated_by = generated_by,
            sort_field   = params.sort_by.value,
            sort_desc    = params.sort_desc,
        )
