"""

services/ai_grading_service.py



Facade over the semantic AI Grading Engine for the evaluation pipeline.



Every graded question requires:

  - Question text

  - Expected answer

  - Student answer (may be empty → 0 marks)

  - Maximum marks



Low-confidence student→question mapping yields "Needs Teacher Review" (0 marks).

"""



from __future__ import annotations



import json

import logging

from typing import Optional



from grading.grading_service import GradingEngineInput, SemanticGradingEngine

from services.exam_readiness_service import PER_QUESTION_MAPPING_MIN, effective_question_text



logger = logging.getLogger("toppergrade.services.ai_grading")



_NO_ANSWER = "No answer detected."

_engine = SemanticGradingEngine()





def _parse_keywords_raw(keywords_raw: Optional[str], correct_answer: str) -> list[str]:

    if keywords_raw:

        try:

            parsed = json.loads(keywords_raw)

            if isinstance(parsed, list):

                return [str(k).strip() for k in parsed if str(k).strip()]

        except (json.JSONDecodeError, TypeError):

            pass

        parts = [k.strip() for k in keywords_raw.split(",") if k.strip()]

        if parts:

            return parts

    return []





def _resolve_question_text(q) -> str:

    if hasattr(q, "question_text") and getattr(q, "question_text", None):

        return str(q.question_text).strip()

    return effective_question_text(q)





def _needs_review_result(

    *,

    question_number: int,

    question_text: str,

    correct_answer: str,

    student_raw: str,

    max_marks: float,

    reason: str,

) -> dict:

    student_display = student_raw.strip() if student_raw.strip() else _NO_ANSWER

    return {

        "question_number":  question_number,

        "max_marks":        max_marks,

        "awarded_marks":    0.0,

        "correct_answer":   correct_answer,

        "student_answer":   student_display,

        "feedback":         f"Needs teacher review — {reason}",

        "confidence":       0.0,

        "percentage":       0.0,

        "strengths":        [],

        "mistakes":         [reason],

        "reasoning":        reason,

        "needs_teacher_review": True,

        "missing_points":   [],

        "suggested_improvement": "Verify question mapping and re-run or grade manually.",

    }





def _to_eval_result(

    *,

    question_number: int,

    correct_answer: str,

    student_raw: str,

    max_marks: float,

    engine_out,

) -> dict:

    """Map GradingEngineOutput to EvalQuestionResult-compatible dict."""

    student_display = student_raw.strip() if student_raw.strip() else _NO_ANSWER



    return {

        "question_number": question_number,

        "max_marks":       max_marks,

        "awarded_marks":   engine_out.awarded_marks,

        "correct_answer":  correct_answer,

        "student_answer":  student_display,

        "feedback":        engine_out.feedback,

        "confidence":      engine_out.confidence,

        "percentage":      engine_out.percentage,

        "strengths":       engine_out.strengths,

        "mistakes":        engine_out.mistakes,

        "reasoning":       engine_out.reasoning,

        "needs_teacher_review": False,

        "missing_points":  list(engine_out.mistakes or []),

        "suggested_improvement": engine_out.feedback,

    }





async def grade_answer(

    *,

    question_number: int,

    question_text: str,

    correct_answer: str,

    student_answer: str,

    max_marks: float,

    keywords_raw: Optional[str] = None,

    ocr_confidence: float = 55.0,

    difficulty: str = "medium",

    mapping_confidence: float = 1.0,

) -> dict:

    """

    Grade one question using the semantic AI engine.



    Returns dict compatible with EvalQuestionResult (+ optional semantic fields).

    """

    q_text = (question_text or "").strip()

    correct = (correct_answer or "").strip()

    student = (student_answer or "").strip()

    max_m = float(max_marks or 0)



    if not q_text:

        return _needs_review_result(

            question_number=question_number,

            question_text=q_text,

            correct_answer=correct,

            student_raw=student,

            max_marks=max_m,

            reason="question text is missing for this item",

        )



    if not correct:

        return _needs_review_result(

            question_number=question_number,

            question_text=q_text,

            correct_answer=correct,

            student_raw=student,

            max_marks=max_m,

            reason="expected answer is missing for this item",

        )



    if mapping_confidence < PER_QUESTION_MAPPING_MIN:

        return _needs_review_result(

            question_number=question_number,

            question_text=q_text,

            correct_answer=correct,

            student_raw=student,

            max_marks=max_m,

            reason=(

                f"answer-to-question mapping confidence too low "

                f"({mapping_confidence:.0%})"

            ),

        )



    keywords = _parse_keywords_raw(keywords_raw, correct)



    try:

        engine_out = _engine.grade(GradingEngineInput(

            question=q_text,

            correct_answer=correct,

            student_answer=student,

            maximum_marks=max_m,

            difficulty=difficulty or "medium",

            keywords=keywords or None,

            ocr_confidence=ocr_confidence,

        ))

    except Exception as exc:

        logger.exception("grade_answer: engine failed q=%s", question_number)

        return {

            "question_number": question_number,

            "max_marks":       max_m,

            "awarded_marks":   0.0,

            "correct_answer":  correct,

            "student_answer":  student or _NO_ANSWER,

            "feedback":        f"Grading error: {exc}",

            "confidence":      0.0,

            "percentage":      0.0,

            "strengths":       [],

            "mistakes":        ["Grading engine encountered an error."],

            "reasoning":       str(exc),

            "needs_teacher_review": True,

            "missing_points":  [],

            "suggested_improvement": "Re-run evaluation or grade manually.",

        }



    return _to_eval_result(

        question_number=question_number,

        correct_answer=correct,

        student_raw=student,

        max_marks=max_m,

        engine_out=engine_out,

    )





async def grade_exam_questions(

    questions: list,

    student_answers: dict[int, str],

    ocr_confidence: float,

    mapping_confidence_by_q: Optional[dict[int, float]] = None,

) -> list[dict]:

    """Grade every answer-key question against mapped student answers."""

    sorted_qs = sorted(questions, key=lambda q: q.question_number)

    results: list[dict] = []

    map_by_q = mapping_confidence_by_q or {}



    for q in sorted_qs:

        raw = student_answers.get(q.question_number, "")

        q_conf = float(map_by_q.get(q.question_number, 1.0))

        result = await grade_answer(
            question_number=q.question_number,
            question_text=_resolve_question_text(q),
            correct_answer=q.correct_answer or "",
            student_answer=raw,
            max_marks=float(q.max_marks or 0),
            keywords_raw=getattr(q, "keywords", None),
            ocr_confidence=ocr_confidence,
            difficulty=getattr(q, "difficulty", None) or "medium",
            mapping_confidence=q_conf,
        )
        result["mapping_confidence"] = round(q_conf * 100, 1)
        results.append(result)

        logger.info(

            "grade_exam_questions: q=%s awarded=%.1f/%.1f conf=%.1f review=%s",

            q.question_number,

            result["awarded_marks"],

            result["max_marks"],

            result["confidence"],

            result.get("needs_teacher_review"),

        )



    return results


