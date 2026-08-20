"""
schemas/ocr.py

Pydantic v2 request and response schemas for the TopperGrade OCR module.

POST /api/v1/ocr/extract-text  accepts multipart/form-data (UploadFile).
Response shape matches the documented API contract:

    {
        "status":       "success",
        "file_name":    "answer_sheet.pdf",
        "file_type":    "pdf",
        "total_pages":  3,
        "processing_time_ms": 1240.5,
        "pages": [
            { "page": 1, "text": "…", "confidence": 97.4, "word_count": 82 },
            …
        ]
    }

Confidence is expressed as a percentage (0 – 100), matching the example
in the project spec.  The underlying OCR engines return a 0–1 fraction;
`services/ocr_service.py` converts before populating these schemas.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


# ─── Shared config ────────────────────────────────────────────────────────────

class _Base(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# PER-PAGE MODEL
# ═══════════════════════════════════════════════════════════════════════════════

class OcrPage(_Base):
    """
    OCR result for a single page of the uploaded document.

    Attributes
    ----------
    page        1-based page number.
    text        Full extracted text — lines joined with \\n in reading order.
    confidence  Average OCR confidence expressed as a *percentage* (0 – 100).
                100 means every recognised character had perfect confidence.
    word_count  Approximate number of whitespace-separated words on this page.
                Useful for a quick sanity check without re-parsing `text`.
    """

    page: Annotated[
        int,
        Field(ge=1, description="1-based page number."),
    ]

    text: Annotated[
        str,
        Field(description="Full extracted text for this page."),
    ]

    confidence: Annotated[
        float,
        Field(
            ge=0.0,
            le=100.0,
            description="Average OCR confidence for this page (0 – 100 %).",
            examples=[97.4],
        ),
    ]

    word_count: Annotated[
        int,
        Field(
            ge=0,
            description="Approximate number of words extracted from this page.",
            examples=[82],
        ),
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# TOP-LEVEL RESPONSE
# ═══════════════════════════════════════════════════════════════════════════════

class OcrResponse(_Base):
    """
    Complete OCR extraction result returned by POST /ocr/extract-text.

    Example
    -------
    {
        "status": "success",
        "file_name": "answer_sheet.pdf",
        "file_type": "pdf",
        "total_pages": 2,
        "processing_time_ms": 1340.2,
        "pages": [
            {
                "page": 1,
                "text": "Q1. Photosynthesis is the process ...",
                "confidence": 96.8,
                "word_count": 74
            },
            {
                "page": 2,
                "text": "Q3. The mitochondria is ...",
                "confidence": 94.1,
                "word_count": 61
            }
        ]
    }
    """

    status: Annotated[
        str,
        Field(
            description="Always 'success' in a 200 response.",
            examples=["success"],
        ),
    ] = "success"

    file_name: Annotated[
        str,
        Field(description="Original filename as uploaded by the client."),
    ]

    file_type: Annotated[
        str,
        Field(
            description="Lowercased extension without the leading dot.",
            examples=["pdf", "png", "jpg", "jpeg"],
        ),
    ]

    total_pages: Annotated[
        int,
        Field(ge=1, description="Number of pages extracted."),
    ]

    processing_time_ms: Annotated[
        float,
        Field(
            ge=0.0,
            description="Wall-clock time taken to complete OCR, in milliseconds.",
            examples=[1340.2],
        ),
    ]

    pages: Annotated[
        list[OcrPage],
        Field(description="Per-page OCR results ordered by page number."),
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# ERROR DETAIL (used inside HTTPException detail payloads)
# ═══════════════════════════════════════════════════════════════════════════════

class OcrErrorDetail(_Base):
    """Structured body returned when OCR processing fails (4xx / 5xx)."""

    status: str = "error"
    detail: str
    file_name: str | None = None
