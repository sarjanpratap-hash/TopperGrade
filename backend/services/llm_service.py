"""
services/llm_service.py

Optional LLM integration for question generation.
Falls back to deterministic template generation when no API key is set.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Optional

logger = logging.getLogger("toppergrade.services.llm")


async def generate_questions_via_llm(
    *,
    subject: str,
    class_name: str,
    topics: list[dict[str, str]],
    question_specs: list[dict[str, Any]],
    rules: dict[str, bool],
    pattern_hint: Optional[dict[str, Any]] = None,
) -> Optional[list[dict[str, Any]]]:
    """
    Call OpenAI if OPENAI_API_KEY is set. Returns None to trigger fallback.
    """
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None

    try:
        import httpx  # noqa: PLC0415
    except ImportError:
        logger.warning("httpx not available for LLM calls")
        return None

    topic_names = [t.get("topic", "") for t in topics[:30]]
    system = (
        "You are an expert exam paper setter for Indian schools. "
        "Generate COMPLETELY ORIGINAL questions aligned ONLY to the provided syllabus topics. "
        "NEVER copy or paraphrase previous exam questions. "
        "Return valid JSON array of question objects with fields: "
        "question_type, question_text, correct_answer, model_answer, marking_scheme, "
        "keywords (array), bloom_level, difficulty, unit, chapter, topic, max_marks, estimated_minutes."
    )
    user_payload = {
        "subject": subject,
        "class": class_name,
        "syllabus_topics": topic_names,
        "question_specs": question_specs,
        "rules": rules,
        "pattern_reference_only": pattern_hint,
    }

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": json.dumps(user_payload)},
                    ],
                    "temperature": 0.7,
                    "response_format": {"type": "json_object"},
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            data = json.loads(content)
            if isinstance(data, list):
                return data
            if isinstance(data, dict) and "questions" in data:
                return data["questions"]
    except Exception as exc:
        logger.warning("LLM generation failed, using fallback: %s", exc)

    return None
