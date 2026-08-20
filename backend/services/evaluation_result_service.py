"""

services/evaluation_result_service.py



Aggregates per-question grading results and persists them on EvaluationJob.

"""



from __future__ import annotations



import json

import logging

from datetime import datetime

from typing import Any, Optional



from core.grading import compute_aggregate

from models.evaluation_job import EvaluationJob



logger = logging.getLogger("toppergrade.services.evaluation_result")





def serialize_question_results(results: list[dict[str, Any]]) -> str:

    return json.dumps(results, ensure_ascii=False)





def serialize_extracted_payload(
    raw_text: str,
    segmented_answers: Optional[list[dict[str, Any]]] = None,
    mapping_audit: Optional[dict[str, Any]] = None,
) -> str:
    """
    Persist OCR text plus segmented answers and mapping audit in extracted_text.
    """
    if not segmented_answers and not mapping_audit:
        return raw_text

    payload: dict[str, Any] = {"raw_text": raw_text}
    if segmented_answers:
        payload["segmented_answers"] = segmented_answers
    if mapping_audit:
        payload["mapping_audit"] = mapping_audit
    return json.dumps(payload, ensure_ascii=False)


def parse_extracted_payload(extracted_text: Optional[str]) -> dict[str, Any]:
    """Parse stored extracted_text — plain string or JSON envelope."""
    if not extracted_text:
        return {"raw_text": "", "segmented_answers": [], "mapping_audit": None}
    try:
        parsed = json.loads(extracted_text)
        if isinstance(parsed, dict):
            return {
                "raw_text": parsed.get("raw_text") or "",
                "segmented_answers": parsed.get("segmented_answers") or [],
                "mapping_audit": parsed.get("mapping_audit"),
            }
    except (json.JSONDecodeError, TypeError):
        pass
    return {"raw_text": extracted_text, "segmented_answers": [], "mapping_audit": None}





def apply_results_to_job(

    job: EvaluationJob,

    *,

    extracted_text: Optional[str],

    question_results: list[dict[str, Any]],

    segmented_answers: Optional[list[dict[str, Any]]] = None,
    raw_ocr_text: Optional[str] = None,
    mapping_audit: Optional[dict[str, Any]] = None,
    status: str = "ready_for_review",

    error_message: Optional[str] = None,

) -> dict[str, Any]:

    """

    Write OCR text, segmented answers, per-question results, and aggregate marks.

    """

    aggregate = compute_aggregate(question_results)



    if raw_ocr_text is not None and (segmented_answers is not None or mapping_audit is not None):
        job.extracted_text = serialize_extracted_payload(
            raw_ocr_text,
            segmented_answers,
            mapping_audit=mapping_audit,
        )

    else:

        job.extracted_text = extracted_text

    job.question_results = serialize_question_results(question_results)

    job.total_marks = aggregate["total_marks"]

    job.max_marks = aggregate["max_marks"]

    job.percentage = aggregate["percentage"]

    job.grade = aggregate["grade"]

    job.pass_fail = aggregate["pass_fail"]

    job.status = status

    job.error_message = error_message

    job.updated_at = datetime.utcnow()



    logger.info(

        "apply_results_to_job: job=%s score=%.1f/%.1f pct=%.1f grade=%s status=%s",

        job.id,

        aggregate["total_marks"],

        aggregate["max_marks"],

        aggregate["percentage"],

        aggregate["grade"],

        status,

    )



    return aggregate





def build_run_summary(

    question_results: list[dict[str, Any]],

    aggregate: dict[str, Any],

) -> str:

    """Human-readable message returned by POST /evaluations/{id}/run."""

    n = len(question_results)

    detected = sum(

        1 for r in question_results

        if r.get("student_answer") and r["student_answer"] != "No answer detected."

    )

    return (

        f"AI evaluation complete. {n} question{'s' if n != 1 else ''} graded "

        f"({detected} answer{'s' if detected != 1 else ''} detected from OCR). "

        f"Score: {aggregate['total_marks']}/{aggregate['max_marks']} "

        f"({aggregate['percentage']}%) — {aggregate['grade']} ({aggregate['pass_fail']})"

    )


