"""
Shared grading thresholds used by manual evaluation, AI pipeline, and exports.
"""

from __future__ import annotations

from typing import Any

GRADE_THRESHOLDS: list[tuple[float, str]] = [
    (90.0, "A+"),
    (80.0, "A"),
    (70.0, "B+"),
    (60.0, "B"),
    (50.0, "C"),
    (33.0, "D"),
]
PASS_THRESHOLD_PCT = 33.0


def letter_grade(pct: float) -> str:
    for threshold, grade in GRADE_THRESHOLDS:
        if pct >= threshold:
            return grade
    return "F"


def pass_fail_label(pct: float) -> str:
    return "Pass" if pct >= PASS_THRESHOLD_PCT else "Fail"


def compute_aggregate(question_results: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute totals from per-question rows (manual or AI format)."""
    total_awarded = round(
        sum(
            float(
                r.get("awarded_marks")
                if r.get("awarded_marks") is not None
                else r.get("awarded") or 0
            )
            for r in question_results
        ),
        1,
    )
    max_marks = round(
        sum(float(r.get("max_marks") or 0) for r in question_results),
        1,
    )
    percentage = round(total_awarded / max_marks * 100, 1) if max_marks > 0 else 0.0
    grade = letter_grade(percentage)
    return {
        "total_marks": total_awarded,
        "max_marks": max_marks,
        "percentage": percentage,
        "grade": grade,
        "pass_fail": pass_fail_label(percentage),
    }
