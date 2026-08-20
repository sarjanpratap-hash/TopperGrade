"""
services/model_answer_service.py

Generate reviewable model answers from question stems when no answer key
was provided (AI Evaluation upload — Step 2 skip).
"""

from __future__ import annotations

import json
import re
from typing import Any

_REVIEW_NOTE = (
    "AI-generated model answer — please review and edit before evaluating students."
)

_STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "from", "have", "has",
    "are", "was", "were", "been", "will", "would", "could", "should",
    "into", "about", "than", "then", "they", "their", "there", "which",
    "when", "what", "where", "while", "also", "such", "each", "every",
    "your", "answer", "question", "following", "below", "above", "marks",
    "explain", "describe", "define", "write", "state", "name", "list",
}


def _keywords_from_question(question_text: str) -> list[str]:
    words = re.findall(r"[a-zA-Z]{3,}", question_text.lower())
    return list(dict.fromkeys(w for w in words if w not in _STOPWORDS))[:12]


def _infer_answer_style(question_text: str) -> str:
    qt = question_text.lower().strip()
    if re.search(r"\([a-d]\)|option\s+[a-d]|choose|select the", qt):
        return "mcq"
    if any(w in qt for w in ("calculate", "find the value", "solve", "compute")):
        return "numeric"
    if any(w in qt for w in ("define", "what is", "what are", "meaning of")):
        return "definition"
    if any(w in qt for w in ("explain", "describe", "discuss", "why", "how")):
        return "explanation"
    if any(w in qt for w in ("list", "enumerate", "mention")):
        return "list"
    if any(w in qt for w in ("compare", "differentiate", "contrast")):
        return "compare"
    return "general"


def generate_model_answer(question_text: str, subject: str = "") -> tuple[str, list[str]]:
    """
    Build a concise expected-answer draft from the question stem.

    Returns (correct_answer, keywords).
    """
    stem = (question_text or "").strip()
    if not stem:
        return "", []

    keywords = _keywords_from_question(stem)
    style = _infer_answer_style(stem)
    subject_hint = f" ({subject.strip()})" if subject.strip() else ""

    if style == "mcq":
        answer = (
            "Select the correct option based on the question. "
            "Verify against your curriculum key before evaluating."
        )
    elif style == "numeric":
        answer = (
            "Show complete working with correct formula/units. "
            "Final numeric result must match the expected solution."
        )
    elif style == "definition":
        answer = (
            f"Provide a precise definition covering the concept asked in the question{subject_hint}. "
            + (f"Include key terms: {', '.join(keywords[:6])}." if keywords else "")
        )
    elif style == "explanation":
        answer = (
            f"Give a clear, step-by-step explanation{subject_hint} addressing every part of the question. "
            + (f"Cover: {', '.join(keywords[:8])}." if keywords else "")
        )
    elif style == "list":
        answer = (
            "List all required points clearly (one per line or numbered). "
            + (f"Expected topics include: {', '.join(keywords[:8])}." if keywords else "")
        )
    elif style == "compare":
        answer = (
            "Compare both items with similarities and differences in structured points."
        )
    else:
        answer = (
            f"Answer should fully address: {stem[:400]}"
            + (f" Key concepts: {', '.join(keywords[:8])}." if keywords else "")
        )

    return answer.strip(), keywords


def apply_model_answers_to_rows(
    rows: list[dict[str, Any]],
    *,
    subject: str = "",
) -> tuple[list[dict[str, Any]], int]:
    """
    Populate empty correct_answer fields from question_text.

    Returns (updated_rows, generated_count).
    """
    updated: list[dict[str, Any]] = []
    generated = 0

    for row in rows:
        new_row = dict(row)
        existing = (new_row.get("correct_answer") or "").strip()
        if existing:
            updated.append(new_row)
            continue

        qt = (new_row.get("question_text") or new_row.get("notes") or "").strip()
        if not qt:
            updated.append(new_row)
            continue

        answer, keywords = generate_model_answer(qt, subject)
        if answer:
            new_row["correct_answer"] = answer[:2000]
            new_row["teacher_notes"] = _REVIEW_NOTE
            new_row["ocr_confidence"] = 55.0
            if keywords:
                new_row["keywords"] = json.dumps(keywords[:10])
            generated += 1

        updated.append(new_row)

    return updated, generated
