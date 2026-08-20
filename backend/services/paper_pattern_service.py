"""
services/paper_pattern_service.py

Analyze previous year papers for PATTERN ONLY — never extract questions for reuse.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from typing import Any

logger = logging.getLogger("toppergrade.services.paper_pattern")

_SECTION_PAT = re.compile(
    r"(?:^|\n)\s*(?:Section|SECTION)\s*[-:]?\s*([A-Z])",
    re.MULTILINE,
)
_QTYPE_HINTS = {
    "mcq": re.compile(r"\b(?:mcq|multiple\s*choice|choose\s+the\s+correct)\b", re.I),
    "true_false": re.compile(r"\b(?:true\s+or\s+false|t/f)\b", re.I),
    "short_answer": re.compile(r"\b(?:short\s+answer|answer\s+in\s+\d+\s+(?:word|line))\b", re.I),
    "long_answer": re.compile(r"\b(?:long\s+answer|essay|describe\s+in\s+detail)\b", re.I),
    "numerical": re.compile(r"\b(?:numerical|calculate|solve|find\s+the\s+value)\b", re.I),
    "programming": re.compile(r"\b(?:program|code|write\s+a\s+function|algorithm)\b", re.I),
}
_MARKS_PAT = re.compile(r"\[?\s*(\d{1,3})\s*marks?\s*\]?", re.I)
_QNUM_PAT = re.compile(
    r"(?:^|\n)\s*(?:Q\.?\s*)?(\d{1,2})[.)]",
    re.MULTILINE,
)


def analyze_paper_pattern(text: str) -> dict[str, Any]:
    """
    Extract structural metadata only. No question text is stored for regeneration.
    """
    if not text or len(text.strip()) < 50:
        return _empty_pattern()

    sections = [f"Section {m.group(1)}" for m in _SECTION_PAT.finditer(text)]
    q_numbers = [int(m.group(1)) for m in _QNUM_PAT.finditer(text)]
    marks_found = [int(m.group(1)) for m in _MARKS_PAT.finditer(text)]

    type_counts: dict[str, int] = {}
    for qtype, pat in _QTYPE_HINTS.items():
        if pat.search(text):
            type_counts[qtype] = type_counts.get(qtype, 0) + 1

    if not type_counts:
        type_counts["short_answer"] = max(1, len(q_numbers) // 2)
        type_counts["long_answer"] = max(1, len(q_numbers) - type_counts["short_answer"])

    avg_marks = sum(marks_found) / len(marks_found) if marks_found else 2.0

    concepts = _extract_concept_keywords(text)
    difficulty = "balanced"
    if avg_marks >= 5:
        difficulty = "hard"
    elif avg_marks <= 2:
        difficulty = "easy"

    structure_parts: list[str] = []
    if sections:
        structure_parts.append(f"{' → '.join(sections[:6])}")
    if q_numbers:
        structure_parts.append(f"{max(q_numbers)} questions detected")
    if marks_found:
        structure_parts.append(f"marks range {min(marks_found)}–{max(marks_found)}")

    return {
        "question_style": "mixed" if len(type_counts) > 2 else list(type_counts.keys())[0] if type_counts else "standard",
        "paper_structure": "; ".join(structure_parts) or "standard multi-section",
        "difficulty_trend": difficulty,
        "marks_pattern": f"avg {avg_marks:.1f} marks per question",
        "question_distribution": type_counts,
        "frequent_concepts": concepts[:15],
        "section_format": sections[:10] or ["Section A", "Section B"],
        "important_topics": concepts[:10],
        "avg_marks_per_question": round(avg_marks, 1),
    }


def merge_patterns(patterns: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate pattern from multiple previous papers."""
    if not patterns:
        return _empty_pattern()

    merged_dist: Counter[str] = Counter()
    all_concepts: list[str] = []
    all_sections: list[str] = []
    avg_marks_list: list[float] = []

    for p in patterns:
        for k, v in p.get("question_distribution", {}).items():
            merged_dist[k] += v
        all_concepts.extend(p.get("frequent_concepts", []))
        all_sections.extend(p.get("section_format", []))
        if p.get("avg_marks_per_question"):
            avg_marks_list.append(float(p["avg_marks_per_question"]))

    concept_counts = Counter(c.lower() for c in all_concepts)
    top_concepts = [c for c, _ in concept_counts.most_common(15)]

    return {
        "question_style": "mixed",
        "paper_structure": patterns[0].get("paper_structure", "standard"),
        "difficulty_trend": patterns[0].get("difficulty_trend", "balanced"),
        "marks_pattern": patterns[0].get("marks_pattern", ""),
        "question_distribution": dict(merged_dist),
        "frequent_concepts": top_concepts,
        "section_format": list(dict.fromkeys(all_sections))[:8] or ["Section A", "Section B"],
        "important_topics": top_concepts[:10],
        "avg_marks_per_question": round(sum(avg_marks_list) / len(avg_marks_list), 1) if avg_marks_list else 2.0,
    }


def _extract_concept_keywords(text: str) -> list[str]:
    words = re.findall(r"\b[A-Z][a-z]{3,}(?:\s+[A-Z][a-z]+)*\b", text)
    stops = {"Section", "Question", "Answer", "Marks", "Total", "Time", "Hours", "Minutes"}
    return list(dict.fromkeys(w for w in words if w not in stops))[:20]


def _empty_pattern() -> dict[str, Any]:
    return {
        "question_style": "standard",
        "paper_structure": "standard",
        "difficulty_trend": "balanced",
        "marks_pattern": "",
        "question_distribution": {},
        "frequent_concepts": [],
        "section_format": ["Section A"],
        "important_topics": [],
        "avg_marks_per_question": 2.0,
    }
