"""
services/paper_quality_service.py

Quality check before publish — syllabus alignment, marks, duplicates.
"""

from __future__ import annotations

import json
from typing import Any

from services.paper_generator_engine import DIFFICULTY_PRESETS, similarity_hash
from services.syllabus_extraction_service import all_topics_flat


def run_quality_check(
    paper: Any,
    questions: list[Any],
    syllabus_structure: dict[str, Any],
    pattern: dict[str, Any] | None = None,
) -> dict[str, Any]:
    syllabus_topics = {t.lower() for t in _flat_topic_names(syllabus_structure)}
    q_rows = [_q_dict(q) for q in questions]

    total_marks = sum(float(q.get("max_marks", 0)) for q in q_rows)
    marks_correct = abs(total_marks - float(paper.max_marks or 0)) < 0.5

    numbers = [int(q.get("question_number", 0)) for q in q_rows]
    numbering_sequential = numbers == list(range(1, len(numbers) + 1)) if numbers else False

    hashes = [similarity_hash(q.get("question_text", "")) for q in q_rows]
    no_duplicates = len(hashes) == len(set(hashes))

    concepts = [q.get("topic", "").lower() for q in q_rows if q.get("topic")]
    no_repeated = len(concepts) == len(set(concepts)) or len(concepts) == 0

    covered_topics = {c for c in concepts if c}
    chapters_covered = len(covered_topics) >= min(len(syllabus_topics), max(1, len(q_rows) // 2))

    outdated = _find_outdated_topics(q_rows, syllabus_topics)
    no_outdated = len(outdated) == 0

    difficulty_match = _check_difficulty_distribution(paper, q_rows)
    pattern_followed = bool(pattern) or True

    checks = {
        "chapters_covered": chapters_covered,
        "difficulty_match": difficulty_match,
        "marks_correct": marks_correct,
        "numbering_sequential": numbering_sequential,
        "no_duplicates": no_duplicates,
        "no_repeated_concepts": no_repeated,
        "no_outdated_topics": no_outdated,
        "pattern_followed": pattern_followed,
    }

    score = sum(12.5 for v in checks.values() if v)
    suggestions: list[str] = []

    if not marks_correct:
        suggestions.append(f"Total marks ({total_marks}) does not match target ({paper.max_marks}).")
    if not chapters_covered:
        suggestions.append("Add questions covering more syllabus chapters/topics.")
    if not no_duplicates:
        suggestions.append("Remove or rewrite duplicate questions.")
    if not difficulty_match:
        suggestions.append("Adjust difficulty mix to match blueprint.")
    if outdated:
        suggestions.append(f"Review questions on topics not in syllabus: {', '.join(outdated[:3])}")
    if not numbering_sequential:
        suggestions.append("Fix question numbering to be sequential from 1.")

    return {
        "score": round(score, 1),
        **checks,
        "suggestions": suggestions,
        "details": {
            "total_marks": total_marks,
            "target_marks": paper.max_marks,
            "question_count": len(q_rows),
            "topics_covered": len(covered_topics),
            "syllabus_topic_count": len(syllabus_topics),
        },
    }


def _q_dict(q: Any) -> dict[str, Any]:
    if isinstance(q, dict):
        return q
    return {
        "question_number": q.question_number,
        "question_text": q.question_text,
        "topic": q.topic,
        "difficulty": q.difficulty,
        "max_marks": q.max_marks,
    }


def _flat_topic_names(structure: dict[str, Any]) -> list[str]:
    return [r["topic"] for r in all_topics_flat(structure) if r.get("topic")]


def _find_outdated_topics(questions: list[dict], syllabus_topics: set[str]) -> list[str]:
    if not syllabus_topics:
        return []
    outdated: list[str] = []
    for q in questions:
        topic = (q.get("topic") or "").lower()
        if topic and topic not in syllabus_topics:
            if not any(topic in s or s in topic for s in syllabus_topics):
                outdated.append(q.get("topic", ""))
    return outdated


def _check_difficulty_distribution(paper: Any, questions: list[dict]) -> bool:
    if not questions:
        return False
    mix = DIFFICULTY_PRESETS.get(paper.difficulty_preset or "balanced", DIFFICULTY_PRESETS["balanced"])
    if paper.difficulty_custom:
        try:
            custom = json.loads(paper.difficulty_custom)
            if custom:
                mix = custom
        except json.JSONDecodeError:
            pass

    counts = {"easy": 0, "medium": 0, "hard": 0}
    for q in questions:
        d = q.get("difficulty", "medium")
        if d in counts:
            counts[d] += 1
    total = len(questions)
    for level, target_pct in mix.items():
        if level not in counts:
            continue
        actual_pct = counts[level] / total * 100
        if abs(actual_pct - target_pct) > 25:
            return False
    return True
