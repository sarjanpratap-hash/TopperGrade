"""

services/evaluation_grading_service.py



Backward-compatible facade for the AI evaluation pipeline.



New code should import from:

  - services.student_ocr_service          (OCR)

  - services.question_mapping_service     (question mapping)

  - services.ai_grading_service           (AI grading)

  - services.evaluation_result_service    (results / persistence)

  - services.evaluation_pipeline_service  (orchestration)

"""



from __future__ import annotations



from models.exam import ExamQuestion

from services.ai_grading_service import grade_answer, grade_exam_questions

from services.evaluation_pipeline_service import run_evaluation_pipeline

from services.evaluation_result_service import compute_aggregate

from services.question_mapping_service import map_ocr_to_exam_questions, map_ocr_to_questions

from services.student_ocr_service import extract_student_text



# Legacy alias

parse_student_answers = map_ocr_to_questions



__all__ = [

    "extract_student_text",

    "parse_student_answers",

    "map_ocr_to_questions",

    "map_ocr_to_exam_questions",

    "grade_answer",

    "grade_exam_questions",

    "evaluate_student_sheet",

    "run_evaluation_pipeline",

]





async def evaluate_student_sheet(

    questions: list[ExamQuestion],

    ocr_text: str,

    ocr_confidence: float,

) -> dict:

    """Run mapping + grading for legacy async callers."""

    student_answers = map_ocr_to_exam_questions(ocr_text, questions)

    results = await grade_exam_questions(questions, student_answers, ocr_confidence)

    aggregate = compute_aggregate(results)

    return {

        "results":     results,

        "total_marks": aggregate["total_marks"],

        "max_marks":   aggregate["max_marks"],

        "percentage":  aggregate["percentage"],

        "grade":       aggregate["grade"],

        "pass_fail":   aggregate["pass_fail"],

    }


