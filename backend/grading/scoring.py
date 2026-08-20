"""
grading/scoring.py

Deterministic semantic scoring for student answers.

Compares meaning (not exact text) using:
  - Normalized text equality (punctuation / case insensitive)
  - Sentence-transformer cosine similarity (with SequenceMatcher fallback)
  - Keyword / synonym coverage from the model answer
"""

from __future__ import annotations

import logging
import re
import string
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Optional

logger = logging.getLogger("toppergrade.grading.scoring")

# ─── Difficulty-adjusted thresholds (deterministic) ───────────────────────────

_DIFFICULTY_THRESHOLDS: dict[str, dict[str, float]] = {
    "easy":   {"full": 0.82, "partial_lo": 0.40, "wrong": 0.28},
    "medium": {"full": 0.86, "partial_lo": 0.45, "wrong": 0.32},
    "hard":   {"full": 0.90, "partial_lo": 0.50, "wrong": 0.36},
}

# Small curated synonym groups for common school-level answers
_SYNONYM_GROUPS: list[frozenset[str]] = [
    frozenset({"increase", "increases", "rise", "rises", "grow", "grows", "expand"}),
    frozenset({"decrease", "decreases", "fall", "falls", "drop", "drops", "reduce"}),
    frozenset({"magnet", "magnets", "magnetic"}),
    frozenset({"pole", "poles"}),
    frozenset({"north", "south"}),
    frozenset({"velocity", "speed"}),
    frozenset({"because", "since", "as"}),
    frozenset({"every", "each", "all"}),
]

_embedder = None


def _load_embedder():
    global _embedder
    if _embedder is None:
        try:
            from sentence_transformers import SentenceTransformer  # noqa: PLC0415
            logger.info("scoring: loading sentence-transformers model…")
            _embedder = SentenceTransformer("all-MiniLM-L6-v2")
        except Exception as exc:
            logger.warning("scoring: embedder unavailable (%s)", exc)
            _embedder = False  # type: ignore[assignment]
    return _embedder if _embedder is not False else None


@dataclass
class ScoreComponents:
    """Raw and combined scores used for mark allocation."""
    exact_match:           bool
    normalized_match:      bool
    semantic_similarity:   float
    keyword_coverage:      float
    synonym_coverage:      float
    combined_score:        float
    matched_keywords:      list[str] = field(default_factory=list)
    missing_keywords:      list[str] = field(default_factory=list)
    spelling_tolerance:    float = 0.0


def normalize_text(text: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace."""
    if not text:
        return ""
    lowered = text.lower()
    no_punct = lowered.translate(str.maketrans("", "", string.punctuation))
    return re.sub(r"\s+", " ", no_punct).strip()


def _tokenize(text: str) -> list[str]:
    return [t for t in normalize_text(text).split() if len(t) > 1]


def _spelling_tolerant_ratio(student: str, correct: str) -> float:
    """
    Token-level similarity tolerant of minor OCR spelling errors.
    Uses SequenceMatcher per aligned token window.
    """
    s_tokens = _tokenize(student)
    c_tokens = _tokenize(correct)
    if not s_tokens or not c_tokens:
        return 0.0
    ratios: list[float] = []
    for ct in c_tokens:
        best = max(SequenceMatcher(None, st, ct).ratio() for st in s_tokens)
        ratios.append(best)
    return sum(ratios) / len(ratios)


def semantic_similarity(student: str, correct: str) -> float:
    """Cosine similarity via sentence-transformers; falls back to token ratio."""
    student_n = normalize_text(student)
    correct_n = normalize_text(correct)
    if not student_n or not correct_n:
        return 0.0
    if student_n == correct_n:
        return 1.0

    model = _load_embedder()
    if model is not None:
        try:
            import numpy as np  # noqa: PLC0415
            embeddings = model.encode([student, correct], convert_to_numpy=True)
            a, b = embeddings[0], embeddings[1]
            norm_a, norm_b = np.linalg.norm(a), np.linalg.norm(b)
            if norm_a == 0 or norm_b == 0:
                return 0.0
            score = float(np.dot(a, b) / (norm_a * norm_b))
            return max(0.0, min(1.0, score))
        except Exception as exc:
            logger.warning("semantic_similarity: embedding failed (%s)", exc)

    # Fallback: blend whole-string and spelling-tolerant token ratios
    whole = SequenceMatcher(None, student_n, correct_n).ratio()
    token = _spelling_tolerant_ratio(student, correct)
    return max(0.0, min(1.0, 0.55 * whole + 0.45 * token))


def _expand_synonyms(keywords: list[str]) -> set[str]:
    expanded: set[str] = set()
    for kw in keywords:
        kw_l = kw.lower()
        expanded.add(kw_l)
        for group in _SYNONYM_GROUPS:
            if kw_l in group:
                expanded.update(group)
    return expanded


def extract_keywords(correct_answer: str, extra: Optional[list[str]] = None) -> list[str]:
    """Derive content keywords from the model answer (+ optional stored keywords)."""
    words = re.findall(r"[a-zA-Z]{3,}", correct_answer.lower())
    # Drop common stop-words
    stops = {
        "the", "and", "for", "that", "this", "with", "from", "have", "has",
        "are", "was", "were", "been", "will", "would", "could", "should",
        "into", "about", "than", "then", "they", "their", "there", "which",
        "when", "what", "where", "while", "also", "such", "each", "every",
    }
    keywords = [w for w in words if w not in stops]
    if extra:
        keywords.extend(w.lower() for w in extra if w.strip())
    return list(dict.fromkeys(keywords))[:15]


def keyword_coverage(
    student: str,
    keywords: list[str],
) -> tuple[float, list[str], list[str]]:
    """Measure how many model-answer keywords (incl. synonyms) appear in student text."""
    if not keywords:
        return 0.5, [], []

    student_n = normalize_text(student)
    matched: list[str] = []
    missing: list[str] = []

    for kw in keywords:
        kw_l = kw.lower()
        found = kw_l in student_n
        if not found:
            for syn in _expand_synonyms([kw]):
                if syn in student_n:
                    found = True
                    break
        if found:
            matched.append(kw)
        else:
            missing.append(kw)

    score = len(matched) / len(keywords) if keywords else 0.0
    return score, matched, missing


def compute_score_components(
    student_answer: str,
    correct_answer: str,
    keywords: Optional[list[str]] = None,
) -> ScoreComponents:
    """
    Compute all scoring signals for one answer pair.

    Deterministic: same inputs always yield the same component scores.
    """
    student = (student_answer or "").strip()
    correct = (correct_answer or "").strip()

    if not student:
        return ScoreComponents(
            exact_match=False, normalized_match=False,
            semantic_similarity=0.0, keyword_coverage=0.0,
            synonym_coverage=0.0, combined_score=0.0,
        )

    if not correct:
        return ScoreComponents(
            exact_match=False, normalized_match=False,
            semantic_similarity=0.0, keyword_coverage=0.5,
            synonym_coverage=0.0, combined_score=0.25,
        )

    exact = student.strip() == correct.strip()
    norm_match = normalize_text(student) == normalize_text(correct)

    if exact or norm_match:
        kw_list = extract_keywords(correct, keywords)
        return ScoreComponents(
            exact_match=exact,
            normalized_match=norm_match,
            semantic_similarity=1.0,
            keyword_coverage=1.0,
            synonym_coverage=1.0,
            combined_score=1.0,
            matched_keywords=kw_list,
            missing_keywords=[],
            spelling_tolerance=1.0,
        )

    sem = semantic_similarity(student, correct)
    spell_tol = _spelling_tolerant_ratio(student, correct)
    kw_list = extract_keywords(correct, keywords)
    kw_score, matched_kw, missing_kw = keyword_coverage(student, kw_list)

    # Weight semantic meaning highest; keywords confirm content; spelling tolerance helps OCR
    combined = (
        0.50 * sem
        + 0.30 * kw_score
        + 0.15 * spell_tol
        + 0.05 * min(sem, kw_score)
    )
    combined = max(0.0, min(1.0, combined))

    return ScoreComponents(
        exact_match=exact,
        normalized_match=norm_match,
        semantic_similarity=round(sem, 4),
        keyword_coverage=round(kw_score, 4),
        synonym_coverage=round(kw_score, 4),
        combined_score=round(combined, 4),
        matched_keywords=matched_kw,
        missing_keywords=missing_kw,
        spelling_tolerance=round(spell_tol, 4),
    )


def allocate_marks(
    components: ScoreComponents,
    max_marks: float,
    difficulty: str = "medium",
) -> tuple[float, float]:
    """
    Convert combined score to awarded marks and percentage.

    Rules (deterministic):
      - Equivalent / exact → full marks
      - Strong partial → linear scale between partial_lo and full thresholds
      - Wrong → zero marks
    """
    max_m = float(max_marks or 0)
    if max_m <= 0:
        return 0.0, 0.0

    diff = (difficulty or "medium").lower()
    if diff not in _DIFFICULTY_THRESHOLDS:
        diff = "medium"
    th = _DIFFICULTY_THRESHOLDS[diff]

    score = components.combined_score

    # Full marks: exact, normalized match, or semantic equivalence
    if (
        components.exact_match
        or components.normalized_match
        or score >= th["full"]
        or components.semantic_similarity >= th["full"]
        or (
            components.semantic_similarity >= 0.78
            and components.keyword_coverage >= 0.55
        )
    ):
        return max_m, 100.0

    # Wrong answer band
    if score < th["wrong"] and components.semantic_similarity < th["wrong"]:
        return 0.0, 0.0

    # Partial marks — linear interpolation
    band_hi = th["full"]
    band_lo = th["partial_lo"]
    if score <= band_lo:
        ratio = score / band_lo * 0.5 if band_lo > 0 else 0.0
    else:
        ratio = 0.5 + 0.5 * ((score - band_lo) / (band_hi - band_lo))

    ratio = max(0.0, min(1.0, ratio))
    awarded = round(ratio * max_m, 1)
    pct = round(ratio * 100, 1)
    return awarded, pct


def compute_confidence(components: ScoreComponents, ocr_confidence: float = 55.0) -> float:
    """
    Grading confidence 0–100 based on score agreement across signals.
    """
    vals = [
        components.semantic_similarity,
        components.keyword_coverage,
        components.spelling_tolerance,
    ]
    import statistics  # noqa: PLC0415
    try:
        spread = statistics.stdev(vals)
        agreement = max(0.0, 1.0 - spread)
    except statistics.StatisticsError:
        agreement = 0.5

    match_conf = components.combined_score * 100 * agreement
    blended = (ocr_confidence * 0.2) + (match_conf * 0.8)
    return round(min(100.0, max(0.0, blended)), 1)
