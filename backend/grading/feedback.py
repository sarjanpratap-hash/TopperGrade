"""
grading/feedback.py

Generate strengths, mistakes, feedback, and reasoning from scoring components.
"""

from __future__ import annotations

from grading.scoring import ScoreComponents


def build_strengths(components: ScoreComponents) -> list[str]:
    strengths: list[str] = []

    if components.exact_match:
        strengths.append("Answer matches the model answer exactly.")
    elif components.normalized_match:
        strengths.append("Answer is equivalent when punctuation and capitalization are ignored.")

    if components.semantic_similarity >= 0.85:
        strengths.append("Strong semantic match — the core meaning is correct.")
    elif components.semantic_similarity >= 0.65:
        strengths.append("Captures the main idea of the expected answer.")

    if components.keyword_coverage >= 0.7 and components.matched_keywords:
        strengths.append(
            f"Includes key terms: {', '.join(components.matched_keywords[:5])}."
        )

    if components.spelling_tolerance >= 0.85 and not components.exact_match:
        strengths.append("Minor spelling differences do not change the meaning.")

    if not strengths and components.combined_score > 0.2:
        strengths.append("Some relevant content was identified in the response.")

    return strengths


def build_mistakes(components: ScoreComponents, correct_answer: str) -> list[str]:
    mistakes: list[str] = []

    if components.combined_score < 0.35:
        mistakes.append("Answer does not match the expected concept.")
    elif components.combined_score < 0.65:
        mistakes.append("Answer is incomplete or only partially addresses the question.")

    if components.missing_keywords:
        mistakes.append(
            f"Missing expected terms: {', '.join(components.missing_keywords[:5])}."
        )

    if components.semantic_similarity < 0.45 and correct_answer.strip():
        mistakes.append("The response diverges significantly from the model answer.")

    if components.spelling_tolerance < 0.5 and components.semantic_similarity < 0.7:
        mistakes.append("Spelling or OCR errors make the answer hard to interpret.")

    return mistakes


def build_reasoning(
    components: ScoreComponents,
    awarded: float,
    max_marks: float,
    difficulty: str,
) -> str:
    parts = [
        f"Semantic similarity: {components.semantic_similarity * 100:.0f}%.",
        f"Keyword coverage: {components.keyword_coverage * 100:.0f}%.",
        f"Spelling-tolerant match: {components.spelling_tolerance * 100:.0f}%.",
        f"Combined score: {components.combined_score * 100:.0f}% (difficulty: {difficulty}).",
    ]

    if components.exact_match or components.normalized_match:
        parts.append("Exact/equivalent answer -> full marks.")
    elif awarded >= max_marks:
        parts.append("Equivalent wording detected -> full marks.")
    elif awarded <= 0:
        parts.append("Answer judged incorrect -> zero marks.")
    else:
        parts.append("Partial answer -> partial marks.")

    return " ".join(parts)


def build_feedback_summary(
    strengths: list[str],
    mistakes: list[str],
    reasoning: str,
    awarded: float,
    max_marks: float,
) -> str:
    """
    Single feedback string for the existing Review page (no UI changes).
    """
    lines: list[str] = []

    if awarded >= max_marks:
        lines.append("Correct — full marks awarded.")
    elif awarded <= 0:
        lines.append("Incorrect or not attempted — no marks awarded.")
    else:
        lines.append("Partially correct — partial marks awarded.")

    if strengths:
        lines.append("Strengths: " + " ".join(strengths))
    if mistakes:
        lines.append("Mistakes: " + " ".join(mistakes))

    lines.append(f"Reasoning: {reasoning}")
    lines.append(f"Awarded {awarded}/{max_marks} marks.")

    return "\n".join(lines)
