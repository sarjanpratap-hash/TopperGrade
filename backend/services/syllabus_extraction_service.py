"""
services/syllabus_extraction_service.py

Extract units, chapters, topics from syllabus text (OCR or embedded).
"""

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger("toppergrade.services.syllabus_extraction")

_UNIT_PAT = re.compile(
    r"(?:^|\n)\s*(?:Unit|UNIT)\s*[-:.]?\s*(\d{1,2})[:\s\-]+(.+?)(?=\n|$)",
    re.MULTILINE,
)
_CHAPTER_PAT = re.compile(
    r"(?:^|\n)\s*(?:Chapter|CHAPTER|Ch\.?)\s*[-:.]?\s*(\d{1,2})[:\s\-]+(.+?)(?=\n|$)",
    re.MULTILINE,
)
_TOPIC_PAT = re.compile(
    r"(?:^|\n)\s*(?:Topic|TOPIC|\d+\.\d+)[:\s\-]+(.+?)(?=\n|$)",
    re.MULTILINE,
)
_BULLET_PAT = re.compile(r"(?:^|\n)\s*[-•*]\s+(.+)", re.MULTILINE)
_WEIGHT_PAT = re.compile(r"(\d{1,3})\s*%", re.IGNORECASE)


def extract_syllabus_structure(text: str) -> dict[str, Any]:
    """Build hierarchical syllabus from raw OCR/text."""
    if not text or len(text.strip()) < 20:
        return {"units": [], "raw_topic_list": []}

    units: list[dict[str, Any]] = []
    unit_matches = list(_UNIT_PAT.finditer(text))

    if unit_matches:
        for i, um in enumerate(unit_matches):
            start = um.end()
            end = unit_matches[i + 1].start() if i + 1 < len(unit_matches) else len(text)
            block = text[start:end]
            unit_name = um.group(2).strip()
            chapters = _extract_chapters_from_block(block, unit_name)
            units.append({
                "name": f"Unit {um.group(1)}: {unit_name}",
                "chapters": chapters,
                "weightage": _find_weightage(block),
            })
    else:
        chapters = _extract_chapters_from_block(text, "Syllabus")
        if chapters:
            units.append({"name": "Main Syllabus", "chapters": chapters, "weightage": None})
        else:
            topics = _extract_topics_flat(text)
            if topics:
                units.append({
                    "name": "Main Syllabus",
                    "chapters": [{"name": "General", "topics": topics, "weightage": None}],
                    "weightage": None,
                })

    raw_topics = _flatten_topics(units)
    return {"units": units, "raw_topic_list": raw_topics}


def _extract_chapters_from_block(block: str, fallback_unit: str) -> list[dict[str, Any]]:
    chapters: list[dict[str, Any]] = []
    ch_matches = list(_CHAPTER_PAT.finditer(block))
    if ch_matches:
        for i, cm in enumerate(ch_matches):
            start = cm.end()
            end = ch_matches[i + 1].start() if i + 1 < len(ch_matches) else len(block)
            sub = block[start:end]
            chapters.append({
                "name": f"Chapter {cm.group(1)}: {cm.group(2).strip()}",
                "topics": _extract_topics_in_text(sub),
                "weightage": _find_weightage(sub),
            })
    else:
        topics = _extract_topics_in_text(block)
        if topics:
            chapters.append({"name": fallback_unit, "topics": topics, "weightage": None})
    return chapters


def _extract_topics_in_text(text: str) -> list[dict[str, Any]]:
    topics: list[dict[str, Any]] = []
    seen: set[str] = set()

    for pat in (_TOPIC_PAT, _BULLET_PAT):
        for m in pat.finditer(text):
            name = m.group(1).strip()
            if len(name) < 3 or name.lower() in seen:
                continue
            seen.add(name.lower())
            topics.append({
                "name": name[:200],
                "learning_outcomes": [],
                "weightage": _find_weightage(name),
            })

    if not topics:
        lines = [ln.strip() for ln in text.splitlines() if 10 < len(ln.strip()) < 120]
        for ln in lines[:30]:
            key = ln.lower()
            if key not in seen:
                seen.add(key)
                topics.append({"name": ln, "learning_outcomes": [], "weightage": None})

    return topics[:40]


def _extract_topics_flat(text: str) -> list[dict[str, Any]]:
    return _extract_topics_in_text(text)


def _find_weightage(text: str) -> float | None:
    m = _WEIGHT_PAT.search(text)
    return float(m.group(1)) if m else None


def _flatten_topics(units: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    for u in units:
        for ch in u.get("chapters", []):
            for t in ch.get("topics", []):
                name = t.get("name", "")
                if name:
                    out.append(name)
            if not ch.get("topics"):
                out.append(ch.get("name", ""))
    return [t for t in out if t]


def all_topics_flat(structure: dict[str, Any]) -> list[dict[str, str]]:
    """Return list of {unit, chapter, topic} for generation."""
    rows: list[dict[str, str]] = []
    for u in structure.get("units", []):
        uname = u.get("name", "")
        for ch in u.get("chapters", []):
            cname = ch.get("name", "")
            topics = ch.get("topics", [])
            if topics:
                for t in topics:
                    rows.append({
                        "unit": uname,
                        "chapter": cname,
                        "topic": t.get("name", ""),
                    })
            else:
                rows.append({"unit": uname, "chapter": cname, "topic": cname})
    if not rows and structure.get("raw_topic_list"):
        for t in structure["raw_topic_list"]:
            rows.append({"unit": "Syllabus", "chapter": "General", "topic": t})
    return rows
