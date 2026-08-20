"""
backend/services/analytics_service.py

Analytics computation service for TopperGrade exam results.

Architecture
------------
AnalyticsService
  ├── fetch_scores()           — async: fetch all graded scores from DB
  ├── _compute_stats()         — sync:  core stats via NumPy/Pandas
  ├── _grade_distribution()    — sync:  grade bucket counts
  ├── _pass_fail()             — sync:  pass/fail counts and percentages
  ├── _question_performance()  — sync:  per-question aggregates (if OCR data)
  ├── _percentile_points()     — sync:  p10/p25/p50/p75/p90/p95/p99
  └── compute()                — async: orchestrates all of the above

All CPU-bound computations run inside asyncio.to_thread() so the
FastAPI event loop is never blocked.

Grade assignment thresholds (Indian exam scale)
-----------------------------------------------
  A+ ≥ 90%    A ≥ 80%    B+ ≥ 70%    B ≥ 60%
  C  ≥ 50%    D ≥ 33%    F  < 33%
"""

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

import numpy as np
import pandas as pd

from schemas.export import (
    ExamAnalytics,
    PercentilePoint,
    QuestionPerformance,
)

logger = logging.getLogger(__name__)

# ─── Grade thresholds ─────────────────────────────────────────────────────────

_GRADE_THRESHOLDS: list[tuple[float, str]] = [
    (90.0, "A+"),
    (80.0, "A"),
    (70.0, "B+"),
    (60.0, "B"),
    (50.0, "C"),
    (33.0, "D"),
    (0.0,  "F"),
]

_GRADE_ORDER = ["A+", "A", "B+", "B", "C", "D", "F"]


def _assign_grade(pct: float) -> str:
    for threshold, grade in _GRADE_THRESHOLDS:
        if pct >= threshold:
            return grade
    return "F"


# ─── Mock data builder ────────────────────────────────────────────────────────

def _mock_scores(
    exam_id:   uuid.UUID,
    pass_mark: float,
) -> tuple[pd.DataFrame, str, Optional[str], Optional[str], Optional[str]]:
    """
    Generate a realistic score DataFrame for stub mode.
    Replace with a real DB query in production.

    Returns
    -------
    (df, exam_name, subject, class_name, exam_date)

    DataFrame columns:
        student_name, roll_number, marks, max_marks, percentage, grade,
        question_number (optional), q_marks (optional), ocr_confidence (optional)
    """
    import random  # noqa: PLC0415
    rng = random.Random(int(exam_id.int % 99_999))

    n_students = rng.randint(30, 80)
    max_marks  = 50.0

    records = []
    for i in range(1, n_students + 1):
        # Gaussian distribution centred at 65% with 20% spread
        raw_pct = min(100.0, max(0.0, rng.gauss(65.0, 20.0)))
        marks   = round(raw_pct / 100 * max_marks, 1)
        pct     = round(marks / max_marks * 100, 2)
        grade   = _assign_grade(pct)

        # Simulate 5 questions per student
        for q_num in range(1, 6):
            q_max    = max_marks / 5
            q_marks  = round(rng.uniform(0, q_max), 1)
            records.append({
                "student_name":   f"Student_{i:03d}",
                "roll_number":    f"R{10000 + i}",
                "marks":          marks,
                "max_marks":      max_marks,
                "percentage":     pct,
                "grade":          grade,
                "question_number": str(q_num),
                "q_marks":        q_marks,
                "q_max":          q_max,
                "ocr_confidence": round(rng.uniform(0.70, 0.99), 3),
            })

    df = pd.DataFrame(records)
    return df, "Unit Test 1", "Mathematics", "Class 10 A", "10 Jun 2026"


# ═══════════════════════════════════════════════════════════════════════════════
# COMPUTATION FUNCTIONS  (synchronous, called via to_thread)
# ═══════════════════════════════════════════════════════════════════════════════


def _compute_stats(
    df:       pd.DataFrame,
    pass_mark: float,
) -> dict:
    """
    Derive all scalar statistics from the per-student subset of the DataFrame.
    """
    # De-duplicate to one row per student
    student_df = df.drop_duplicates("student_name")[
        ["student_name", "marks", "max_marks", "percentage", "grade"]
    ].copy()

    marks_arr   = student_df["marks"].to_numpy(dtype=float)
    pct_arr     = student_df["percentage"].to_numpy(dtype=float)
    n           = len(marks_arr)
    max_marks   = float(student_df["max_marks"].iloc[0]) if n else 0.0

    pass_mask   = pct_arr >= pass_mark
    pass_count  = int(pass_mask.sum())
    fail_count  = n - pass_count
    pass_pct    = round(pass_count / n * 100, 2) if n else 0.0

    return {
        "n":              n,
        "max_marks":      max_marks,
        "average_marks":  round(float(np.mean(marks_arr)), 2)   if n else 0.0,
        "highest_marks":  float(np.max(marks_arr))               if n else 0.0,
        "lowest_marks":   float(np.min(marks_arr))               if n else 0.0,
        "median_marks":   round(float(np.median(marks_arr)), 2)  if n else 0.0,
        "std_deviation":  round(float(np.std(marks_arr, ddof=1)), 2) if n > 1 else 0.0,
        "pass_count":     pass_count,
        "fail_count":     fail_count,
        "pass_percentage": pass_pct,
        "student_df":     student_df,
        "marks_arr":      marks_arr,
        "pct_arr":        pct_arr,
    }


def _grade_distribution(student_df: pd.DataFrame) -> dict[str, int]:
    """Count students per grade, preserving the full grade order (0 if absent)."""
    counts = student_df["grade"].value_counts().to_dict()
    return {g: int(counts.get(g, 0)) for g in _GRADE_ORDER}


def _question_performance(df: pd.DataFrame) -> Optional[list[QuestionPerformance]]:
    """Aggregate per-question stats. Returns None if question data is absent."""
    if "question_number" not in df.columns or df["question_number"].isna().all():
        return None

    result = []
    for q_num, grp in df.groupby("question_number", sort=False):
        q_arr = grp["q_marks"].to_numpy(dtype=float)
        result.append(QuestionPerformance(
            question_number    = str(q_num),
            total_attempted    = int(grp["student_name"].nunique()),
            average_marks      = round(float(np.mean(q_arr)), 2),
            average_confidence = round(float(grp["ocr_confidence"].mean()), 3)
                                 if "ocr_confidence" in grp.columns else 0.0,
            high_score         = float(np.max(q_arr)),
            low_score          = float(np.min(q_arr)),
        ))

    # Sort by question number (numeric when possible)
    result.sort(key=lambda x: (int(x.question_number) if x.question_number.isdigit() else float("inf")))
    return result or None


def _percentile_points(marks_arr: np.ndarray) -> Optional[list[PercentilePoint]]:
    """
    Compute score-to-percentile mapping at standard breakpoints.
    Returns None when fewer than 5 students (insufficient data).
    """
    if len(marks_arr) < 5:
        return None
    percentiles = [10, 25, 50, 75, 90, 95, 99]
    return [
        PercentilePoint(
            percentile = float(p),
            score      = round(float(np.percentile(marks_arr, p)), 2),
        )
        for p in percentiles
    ]


def _run_full_analytics(
    df:        pd.DataFrame,
    exam_id:   uuid.UUID,
    exam_name: str,
    subject:   Optional[str],
    class_name: Optional[str],
    exam_date:  Optional[str],
    pass_mark:  float,
) -> ExamAnalytics:
    """Synchronous orchestration of all analytics computations."""
    stats      = _compute_stats(df, pass_mark)
    grade_dist = _grade_distribution(stats["student_df"])
    q_perf     = _question_performance(df)
    pct_pts    = _percentile_points(stats["marks_arr"])

    # Convert exam_date string → date
    from datetime import date as _date  # noqa: PLC0415
    parsed_date: Optional[_date] = None
    if exam_date:
        try:
            from dateutil.parser import parse as _parse  # noqa: PLC0415
            parsed_date = _parse(exam_date).date()
        except Exception:
            parsed_date = None

    return ExamAnalytics(
        exam_id          = exam_id,
        exam_name        = exam_name,
        subject          = subject,
        class_name       = class_name,
        exam_date        = parsed_date,
        total_students   = stats["n"],
        average_marks    = stats["average_marks"],
        highest_marks    = stats["highest_marks"],
        lowest_marks     = stats["lowest_marks"],
        median_marks     = stats["median_marks"],
        std_deviation    = stats["std_deviation"],
        pass_percentage  = stats["pass_percentage"],
        pass_count       = stats["pass_count"],
        fail_count       = stats["fail_count"],
        max_marks        = stats["max_marks"],
        grade_distribution       = grade_dist,
        question_performance     = q_perf,
        percentile_distribution  = pct_pts,
        computed_at      = datetime.now(timezone.utc),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC SERVICE
# ═══════════════════════════════════════════════════════════════════════════════


class AnalyticsService:
    """
    Async service that fetches exam results from the DB and computes
    comprehensive analytics.

    Usage
    -----
        analytics = await AnalyticsService().compute(exam_id, pass_mark=33.0)
    """

    # ── Data fetch ────────────────────────────────────────────────────────────

    async def fetch_scores(
        self,
        exam_id:   uuid.UUID,
        pass_mark: float = 33.0,
        db=None,
    ) -> tuple[pd.DataFrame, str, Optional[str], Optional[str], Optional[str]]:
        """
        Fetch all graded submissions for an exam from the DB.

        TODO: replace mock with real ORM query.

        Returns (df, exam_name, subject, class_name, exam_date_str)
        """
        # ── TODO: Real DB query ──────────────────────────────────────────────
        # async with db:
        #     stmt = (
        #         select(GradingResult, AnswerSheet, Exam)
        #         .join(AnswerSheet, GradingResult.answer_sheet_id == AnswerSheet.id)
        #         .join(Exam, GradingResult.exam_id == Exam.id)
        #         .where(GradingResult.exam_id == exam_id)
        #         .where(GradingResult.status == "completed")
        #     )
        #     rows = (await db.execute(stmt)).all()
        # df = _build_df_from_orm(rows)
        # ────────────────────────────────────────────────────────────────────
        return await asyncio.to_thread(_mock_scores, exam_id, pass_mark)

    # ── Compute ───────────────────────────────────────────────────────────────

    async def compute(
        self,
        exam_id:   uuid.UUID,
        pass_mark: float = 33.0,
        db=None,
    ) -> ExamAnalytics:
        """
        Fetch data and compute the full analytics payload.

        Raises
        ------
        ValueError — if no graded submissions exist for this exam.
        """
        df, exam_name, subject, class_name, exam_date = await self.fetch_scores(
            exam_id, pass_mark, db
        )
        if df.empty:
            raise ValueError(f"No graded results found for exam {exam_id}.")

        logger.info(
            "analytics.compute: exam_id=%s students=%d",
            exam_id, df["student_name"].nunique(),
        )

        result = await asyncio.to_thread(
            _run_full_analytics,
            df, exam_id, exam_name, subject, class_name, exam_date, pass_mark,
        )
        return result

    # ── Convenience: summary-only (lighter than full compute) ─────────────────

    async def compute_summary(
        self,
        exam_id:   uuid.UUID,
        pass_mark: float = 33.0,
        db=None,
    ) -> dict:
        """
        Returns the flat summary dict matching the API spec:
        {total_students, average_marks, highest_marks, lowest_marks,
         pass_percentage, grade_distribution}
        """
        analytics = await self.compute(exam_id, pass_mark, db)
        return {
            "total_students":    analytics.total_students,
            "average_marks":     analytics.average_marks,
            "highest_marks":     analytics.highest_marks,
            "lowest_marks":      analytics.lowest_marks,
            "pass_percentage":   analytics.pass_percentage,
            "grade_distribution": analytics.grade_distribution,
        }
