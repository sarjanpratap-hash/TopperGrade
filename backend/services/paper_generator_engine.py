"""
services/paper_generator_engine.py

Original exam paper generation from syllabus (primary) + pattern (reference).
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
from typing import Any, Optional

from services.llm_service import generate_questions_via_llm
from services.syllabus_extraction_service import all_topics_flat

logger = logging.getLogger("toppergrade.services.paper_generator_engine")

DIFFICULTY_PRESETS: dict[str, dict[str, float]] = {
    "easy": {"easy": 60, "medium": 30, "hard": 10},
    "balanced": {"easy": 30, "medium": 40, "hard": 30},
    "hard": {"easy": 10, "medium": 30, "hard": 60},
    "competitive": {"easy": 5, "medium": 25, "hard": 70},
}

BLOOM_LEVELS = ["remember", "understand", "apply", "analyze", "evaluate", "create"]

_QTYPE_TEMPLATES: dict[str, list[str]] = {
    "mcq": [
        "Which of the following best describes {topic}?",
        "Identify the correct statement about {topic}.",
        "Select the most accurate option regarding {topic} in {subject}.",
    ],
    "true_false": [
        "State whether the following is True or False: {topic} is a fundamental concept in {chapter}.",
        "True or False: {topic} always applies uniformly in all conditions.",
    ],
    "fill_blank": [
        "Complete the statement: The key principle of {topic} is ________.",
        "Fill in the blank: {topic} is primarily associated with ________.",
    ],
    "short_answer": [
        "Define {topic} in 2-3 sentences.",
        "Explain the significance of {topic} in {chapter}.",
        "List two important points about {topic}.",
    ],
    "long_answer": [
        "Describe {topic} in detail with suitable examples from {chapter}.",
        "Discuss the applications of {topic} in real-life contexts.",
        "Analyze the role of {topic} within {unit}.",
    ],
    "numerical": [
        "Solve a numerical problem based on the principles of {topic}. Show all steps.",
        "Calculate the value using concepts from {topic} (show working).",
    ],
    "programming": [
        "Write a program to demonstrate {topic}. Include comments.",
        "Implement a solution using {topic} concepts. State time complexity.",
    ],
    "case_study": [
        "Read the scenario related to {topic} and answer: (a) Identify the core issue (b) Propose a solution.",
    ],
    "assertion_reason": [
        "Assertion (A): {topic} is essential in {chapter}. Reason (R): It forms the foundation of related concepts. Analyze both.",
    ],
    "essay": [
        "Write an essay on the importance of {topic} in modern {subject} education.",
    ],
    "diagram": [
        "Draw a labelled diagram illustrating {topic}. Explain each part.",
    ],
}


def _difficulty_mix(paper: Any) -> dict[str, float]:
    custom = None
    if paper.difficulty_custom:
        try:
            custom = json.loads(paper.difficulty_custom)
        except json.JSONDecodeError:
            pass
    if custom and abs(sum(custom.values()) - 100) < 1:
        return custom
    return DIFFICULTY_PRESETS.get(paper.difficulty_preset or "balanced", DIFFICULTY_PRESETS["balanced"])


def _pick_difficulty(mix: dict[str, float], rng: random.Random) -> str:
    roll = rng.uniform(0, 100)
    cumulative = 0.0
    for level, pct in mix.items():
        cumulative += pct
        if roll <= cumulative:
            return level if level in ("easy", "medium", "hard") else "medium"
    return "medium"


def _question_specs_from_paper(paper: Any) -> list[dict[str, Any]]:
    if paper.question_types:
        try:
            specs = json.loads(paper.question_types)
            if specs:
                return specs
        except json.JSONDecodeError:
            pass
    return [
        {"type": "mcq", "count": 5, "marks_each": 1, "total": 5},
        {"type": "short_answer", "count": 5, "marks_each": 2, "total": 10},
        {"type": "long_answer", "count": 3, "marks_each": 5, "total": 15},
    ]


def _rules_from_paper(paper: Any) -> dict[str, bool]:
    from schemas.paper_generator import DEFAULT_GENERATION_RULES  # noqa: PLC0415
    if paper.generation_rules:
        try:
            stored = json.loads(paper.generation_rules)
            return {**DEFAULT_GENERATION_RULES, **stored}
        except json.JSONDecodeError:
            pass
    return dict(DEFAULT_GENERATION_RULES)


async def generate_paper_questions(
    paper: Any,
    syllabus_structure: dict[str, Any],
    pattern: Optional[dict[str, Any]] = None,
    *,
    seed: Optional[int] = None,
    regenerate_question_index: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Generate original questions aligned to syllabus."""
    topics = all_topics_flat(syllabus_structure)
    if not topics:
        topics = [{"unit": "Syllabus", "chapter": "General", "topic": paper.subject or "General"}]

    specs = _question_specs_from_paper(paper)
    rules = _rules_from_paper(paper)
    mix = _difficulty_mix(paper)

    llm_result = await generate_questions_via_llm(
        subject=paper.subject,
        class_name=paper.class_name,
        topics=topics,
        question_specs=specs,
        rules=rules,
        pattern_hint=pattern if rules.get("follow_previous_pattern") else None,
    )
    if llm_result:
        return _normalize_llm_questions(llm_result, specs, topics)

    rng = random.Random(seed or hash(paper.id) % 2**31)
    questions: list[dict[str, Any]] = []
    used_concepts: set[str] = set()
    qnum = 1
    section_labels = (pattern or {}).get("section_format", ["Section A", "Section B"])
    section_idx = 0

    for spec in specs:
        qtype = spec.get("type", "short_answer")
        count = int(spec.get("count", 0))
        marks_each = float(spec.get("marks_each", 1))

        for _ in range(count):
            if regenerate_question_index is not None and qnum - 1 != regenerate_question_index:
                qnum += 1
                continue

            topic_row = _pick_topic(topics, used_concepts, rules.get("avoid_duplicate_concepts", True), rng)
            concept_key = topic_row["topic"].lower()
            used_concepts.add(concept_key)

            difficulty = _pick_difficulty(mix, rng)
            if rules.get("include_hots") and rng.random() < 0.15:
                difficulty = "hard"

            bloom = _pick_bloom(paper, difficulty, rng)
            qtext = _build_question_text(qtype, topic_row, paper.subject, rng)
            answers = _build_answers(qtext, topic_row, qtype, marks_each, rules, difficulty)

            if qnum > 1 and qnum % max(1, len(specs)) == 0 and section_idx < len(section_labels) - 1:
                section_idx += 1

            questions.append({
                "question_number": qnum,
                "section": section_labels[min(section_idx, len(section_labels) - 1)],
                "question_type": qtype,
                "question_text": qtext,
                "correct_answer": answers["correct"],
                "model_answer": answers["model"],
                "marking_scheme": answers["marking"],
                "keywords": answers["keywords"],
                "bloom_level": bloom,
                "difficulty": difficulty,
                "unit": topic_row.get("unit"),
                "chapter": topic_row.get("chapter"),
                "topic": topic_row.get("topic"),
                "max_marks": marks_each,
                "estimated_minutes": round(marks_each * 1.5, 1) if rules.get("estimate_solving_time") else None,
                "sort_order": qnum,
            })
            qnum += 1

            if regenerate_question_index is not None:
                break

    return questions


def _pick_topic(
    topics: list[dict[str, str]],
    used: set[str],
    avoid_dup: bool,
    rng: random.Random,
) -> dict[str, str]:
    pool = [t for t in topics if not avoid_dup or t["topic"].lower() not in used]
    if not pool:
        pool = topics
    return rng.choice(pool)


def _pick_bloom(paper: Any, difficulty: str, rng: random.Random) -> str:
    if paper.bloom_distribution:
        try:
            dist = json.loads(paper.bloom_distribution)
            if dist:
                levels = list(dist.keys())
                weights = [dist[l] for l in levels]
                return rng.choices(levels, weights=weights, k=1)[0]
        except (json.JSONDecodeError, KeyError):
            pass
    if difficulty == "easy":
        return rng.choice(["remember", "understand"])
    if difficulty == "hard":
        return rng.choice(["analyze", "evaluate", "create"])
    return rng.choice(["understand", "apply", "analyze"])


def _build_question_text(
    qtype: str,
    topic_row: dict[str, str],
    subject: str,
    rng: random.Random,
) -> str:
    templates = _QTYPE_TEMPLATES.get(qtype, _QTYPE_TEMPLATES["short_answer"])
    tpl = rng.choice(templates)
    return tpl.format(
        topic=topic_row.get("topic", "the topic"),
        chapter=topic_row.get("chapter", "this chapter"),
        unit=topic_row.get("unit", "this unit"),
        subject=subject or "the subject",
    )


def _build_answers(
    qtext: str,
    topic_row: dict[str, str],
    qtype: str,
    marks: float,
    rules: dict[str, bool],
    difficulty: str,
) -> dict[str, Any]:
    topic = topic_row.get("topic", "")
    keywords = [w.lower() for w in topic.split() if len(w) > 3][:8]

    if qtype == "mcq":
        correct = f"(A) The correct option demonstrating understanding of {topic}."
        model = f"Option A is correct because it accurately reflects {topic} principles."
    elif qtype == "true_false":
        correct = "True — with brief justification based on syllabus definition."
        model = f"True. {topic} is established in the syllabus for {topic_row.get('chapter', '')}."
    elif qtype == "numerical":
        correct = "Step-by-step solution with correct formula, substitution, and final answer with units."
        model = f"Apply formulas from {topic}; show givens, formula, calculation, and boxed answer."
    else:
        correct = f"A complete answer covering key aspects of {topic} as per latest syllabus."
        model = (
            f"1) Definition/core idea of {topic}. "
            f"2) Relevant details from {topic_row.get('chapter', '')}. "
            f"3) Example or application."
        )

    marking = f"1 mark: mentions {topic}" if marks <= 2 else (
        f"Distribute {marks} marks: definition ({marks*0.3:.1f}), explanation ({marks*0.4:.1f}), example ({marks*0.3:.1f})"
    )
    if rules.get("generate_stepwise_marking") and marks >= 3:
        marking = "; ".join(
            f"Step {i+1}: {marks/(3):.1f} mark(s)" for i in range(3)
        )

    return {
        "correct": correct if rules.get("generate_answer_key") else "",
        "model": model if rules.get("generate_model_answers") else "",
        "marking": marking if rules.get("generate_marking_scheme") else "",
        "keywords": keywords if rules.get("generate_keywords") else [],
    }


def _normalize_llm_questions(
    raw: list[dict[str, Any]],
    specs: list[dict[str, Any]],
    topics: list[dict[str, str]],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, q in enumerate(raw):
        topic_row = topics[i % len(topics)] if topics else {}
        out.append({
            "question_number": i + 1,
            "section": q.get("section", "Section A"),
            "question_type": q.get("question_type", "short_answer"),
            "question_text": q.get("question_text", ""),
            "correct_answer": q.get("correct_answer", ""),
            "model_answer": q.get("model_answer", ""),
            "marking_scheme": q.get("marking_scheme", ""),
            "keywords": q.get("keywords", []),
            "bloom_level": q.get("bloom_level", "understand"),
            "difficulty": q.get("difficulty", "medium"),
            "unit": q.get("unit") or topic_row.get("unit"),
            "chapter": q.get("chapter") or topic_row.get("chapter"),
            "topic": q.get("topic") or topic_row.get("topic"),
            "max_marks": float(q.get("max_marks", 1)),
            "estimated_minutes": q.get("estimated_minutes"),
            "sort_order": i + 1,
        })
    return out


def similarity_hash(text: str) -> str:
    return hashlib.md5(text.lower().strip().encode()).hexdigest()[:12]
