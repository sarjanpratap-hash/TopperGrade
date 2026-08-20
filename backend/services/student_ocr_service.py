"""
services/student_ocr_service.py

OCR extraction for uploaded student answer sheets (evaluation jobs).

Responsibilities
----------------
1. Run the OCR engine on the stored PDF/image.
2. Log raw line-level output BEFORE any answer parsing.
3. Persist a debug JSON snapshot to the system temp directory.
4. Return per-page structured output for the debug API.

This module does NOT perform grading or AI evaluation.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("toppergrade.services.student_ocr")

_OCR_ENGINE_TIMEOUT_SEC = int(os.getenv("OCR_ENGINE_TIMEOUT_SEC", "240"))


def _confidence_to_percent(value: float) -> float:
    """Normalise engine confidence (0–1 or already percent) to 0–100."""
    if value <= 1.0:
        return round(value * 100, 1)
    return round(value, 1)


def _group_raw_lines(raw_lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate raw OCR lines into per-page structures."""
    by_page: dict[int, dict[str, Any]] = {}

    for line in raw_lines:
        page = int(line.get("page") or 1)
        text = (line.get("text") or "").strip()
        conf = float(line.get("confidence") or 0)

        bucket = by_page.setdefault(page, {"lines": [], "confidences": []})
        if text:
            bucket["lines"].append(text)
        bucket["confidences"].append(conf)

    pages: list[dict[str, Any]] = []
    for page_num in sorted(by_page):
        bucket = by_page[page_num]
        lines: list[str] = bucket["lines"]
        confs: list[float] = bucket["confidences"]
        avg_conf = (
            round(sum(_confidence_to_percent(c) for c in confs) / len(confs), 1)
            if confs else 0.0
        )
        raw_text = "\n".join(lines)
        pages.append({
            "page":       page_num,
            "raw_text":   raw_text,
            "lines":      lines,
            "confidence": avg_conf,
        })

    return pages


def _save_debug_json(payload: dict[str, Any], evaluation_id: Optional[str]) -> Path:
    """Write OCR debug payload to a temp JSON file and return its path."""
    debug_dir = Path(tempfile.gettempdir()) / "toppergrade_ocr_debug"
    debug_dir.mkdir(parents=True, exist_ok=True)
    safe_id = (evaluation_id or "unknown").replace("/", "_")
    out_path = debug_dir / f"student_ocr_{safe_id}.json"
    out_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return out_path


async def run_student_ocr(
    file_path: Path,
    evaluation_id: Optional[str] = None,
) -> dict[str, Any]:
    """
    Execute OCR on a student answer sheet and return structured debug output.

    Logs every raw line to the terminal BEFORE any downstream parsing.
    Saves the complete result to a temporary JSON file.

    Returns
    -------
    {
        "evaluation_id": str | null,
        "file_path": str,
        "file_exists": bool,
        "engine": "paddleocr" | "tesseract" | "none",
        "total_pages": int,
        "total_lines": int,
        "full_text": str,
        "pages": [{page, raw_text, lines, confidence}, ...],
        "debug_json_path": str,
        "error": str | null,
    }
    """
    result: dict[str, Any] = {
        "evaluation_id":   evaluation_id,
        "file_path":       str(file_path),
        "file_exists":     file_path.is_file(),
        "engine":          "none",
        "total_pages":     0,
        "total_lines":     0,
        "full_text":       "",
        "pages":           [],
        "debug_json_path": "",
        "error":           None,
    }

    if not file_path.is_file():
        result["error"] = f"File not found: {file_path}"
        logger.error("run_student_ocr: %s", result["error"])
        out = _save_debug_json(result, evaluation_id)
        result["debug_json_path"] = str(out)
        return result

    raw_lines: list[dict[str, Any]] = []
    engine_error: Optional[str] = None

    # ── Run OCR engine ────────────────────────────────────────────────────────
    try:
        from ocr.ocr_service import OcrService  # noqa: PLC0415

        ocr_engine = OcrService()
        t_ocr = time.perf_counter()
        logger.info(
            "run_student_ocr: OCR engine started evaluation_id=%s timeout_sec=%d",
            evaluation_id, _OCR_ENGINE_TIMEOUT_SEC,
        )
        try:
            raw_lines = await asyncio.wait_for(
                ocr_engine.get_raw_lines(str(file_path)),
                timeout=_OCR_ENGINE_TIMEOUT_SEC,
            )
        except asyncio.TimeoutError as exc:
            engine_error = "OCR Timeout"
            logger.error(
                "run_student_ocr: OCR TIMEOUT evaluation_id=%s elapsed=%.2fs",
                evaluation_id, time.perf_counter() - t_ocr,
            )
            raise TimeoutError("OCR Timeout") from exc

        result["engine"] = "paddleocr/tesseract"
        logger.info(
            "run_student_ocr: OCR engine finished evaluation_id=%s lines=%d elapsed=%.2fs",
            evaluation_id, len(raw_lines), time.perf_counter() - t_ocr,
        )

        logger.info(
            "=== STUDENT OCR RAW OUTPUT evaluation_id=%s file=%s lines=%d ===",
            evaluation_id, file_path.name, len(raw_lines),
        )
        for i, line in enumerate(raw_lines, 1):
            logger.info(
                "RAW[%d] page=%s conf=%.4f text=%r",
                i, line.get("page"), float(line.get("confidence") or 0), line.get("text"),
            )

    except TimeoutError:
        raise
    except Exception as exc:
        engine_error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()[-2000:]}"
        logger.exception("run_student_ocr: OCR engine failed evaluation_id=%s", evaluation_id)

    pages = _group_raw_lines(raw_lines)
    full_text = "\n\n".join(p["raw_text"] for p in pages if p["raw_text"])

    result["total_pages"] = len(pages)
    result["total_lines"] = len(raw_lines)
    result["full_text"]   = full_text
    result["pages"]       = pages
    result["raw_lines"]   = raw_lines

    if not full_text.strip():
        result["error"] = engine_error or "OCR returned no readable text."
        logger.warning(
            "run_student_ocr: empty OCR evaluation_id=%s error=%s",
            evaluation_id, result["error"],
        )
    else:
        logger.info(
            "run_student_ocr: OK evaluation_id=%s pages=%d chars=%d",
            evaluation_id, len(pages), len(full_text),
        )

    out_path = _save_debug_json(result, evaluation_id)
    result["debug_json_path"] = str(out_path)
    logger.info("run_student_ocr: debug JSON saved → %s", out_path)

    return result


async def extract_student_ocr_bundle(
    file_path: Path,
    evaluation_id: Optional[str] = None,
) -> dict[str, Any]:
    """
    OCR extraction returning full text, confidence, and line-level detail
    (including page positions when available) for answer segmentation.
    """
    try:
        ocr_result = await run_student_ocr(file_path, evaluation_id=evaluation_id)
    except TimeoutError:
        logger.error(
            "extract_student_ocr_bundle: timeout evaluation_id=%s", evaluation_id,
        )
        raise

    full_text = ocr_result.get("full_text") or ""
    raw_lines = ocr_result.get("raw_lines") or []
    pages = ocr_result.get("pages") or []

    if not full_text.strip():
        return {
            "full_text": "",
            "ocr_confidence": 0.0,
            "raw_lines": raw_lines,
            "error": ocr_result.get("error"),
        }

    confs = [float(p.get("confidence") or 0) for p in pages if p.get("confidence")]
    avg_conf = round(sum(confs) / len(confs), 1) if confs else 55.0

    return {
        "full_text": full_text.strip(),
        "ocr_confidence": avg_conf,
        "raw_lines": raw_lines,
        "error": None,
    }


async def extract_student_text(
    file_path: Path,
    evaluation_id: Optional[str] = None,
) -> tuple[str, float]:
    """
    Thin wrapper used by the evaluation pipeline for OCR text only.

    Returns (full_text, average_confidence_percent).
    Does NOT run grading.
    """
    ocr_result = await run_student_ocr(file_path, evaluation_id=evaluation_id)

    full_text = ocr_result.get("full_text") or ""
    pages = ocr_result.get("pages") or []

    if not full_text.strip():
        return "", 0.0

    confs = [float(p.get("confidence") or 0) for p in pages if p.get("confidence")]
    avg_conf = round(sum(confs) / len(confs), 1) if confs else 55.0
    return full_text.strip(), avg_conf
