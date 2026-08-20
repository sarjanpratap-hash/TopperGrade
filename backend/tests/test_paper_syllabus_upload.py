"""Tests for AI Paper Generator syllabus upload (Step 2)."""

from __future__ import annotations

import io
import json
import zipfile
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from models.generated_paper import GeneratedPaper, PaperSyllabus


def _minimal_pdf() -> bytes:
    return b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


def _minimal_png() -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
        b"\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\x00\x01"
        b"\x00\x00\x05\x00\x01\r\n-\xdb\x00\x00\x00\x00IEND\xaeB`\x82"
    )


def _minimal_docx(text: str = "Unit 1: Algebra\nChapter 1: Polynomials") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body>
</w:document>""",
        )
    return buf.getvalue()


async def _create_paper(client) -> str:
    res = await client.post(
        "/api/v1/papers",
        json={
            "board": "CBSE",
            "class_name": "10",
            "subject": "Math",
            "exam_name": "Unit Test",
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


@pytest.mark.asyncio
@patch(
    "api.paper_generator.extract_text_from_file",
    new_callable=AsyncMock,
    return_value=("Unit 1: Number Systems\nChapter 1: Real Numbers", 2),
)
async def test_syllabus_pdf_upload(mock_extract, client):
    paper_id = await _create_paper(client)
    res = await client.post(
        f"/api/v1/papers/{paper_id}/syllabus",
        files={"file": ("syllabus.pdf", _minimal_pdf(), "application/pdf")},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["file_type"] == "pdf"
    assert body["status"] == "completed"
    mock_extract.assert_awaited_once()


@pytest.mark.asyncio
@patch(
    "api.paper_generator.extract_text_from_file",
    new_callable=AsyncMock,
    return_value=("Unit 1: Science Fundamentals", 1),
)
async def test_syllabus_docx_upload(mock_extract, client):
    paper_id = await _create_paper(client)
    res = await client.post(
        f"/api/v1/papers/{paper_id}/syllabus",
        files={
            "file": (
                "syllabus.docx",
                _minimal_docx(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["file_type"] == "docx"


@pytest.mark.asyncio
@patch(
    "api.paper_generator.extract_text_from_file",
    new_callable=AsyncMock,
    return_value=("Topic: Photosynthesis", 1),
)
async def test_syllabus_image_upload(mock_extract, client):
    paper_id = await _create_paper(client)
    res = await client.post(
        f"/api/v1/papers/{paper_id}/syllabus",
        files={"file": ("syllabus.png", _minimal_png(), "image/png")},
    )
    assert res.status_code == 200, res.text
    assert res.json()["file_type"] == "png"


@pytest.mark.asyncio
async def test_syllabus_manual_only(client, db_session):
    paper_id = await _create_paper(client)
    manual = "Unit 1: Motion\nChapter 1: Velocity and Acceleration\n- Speed and displacement"
    res = await client.post(
        f"/api/v1/papers/{paper_id}/syllabus",
        data={"manual_text": manual},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["file_type"] == "txt"
    assert body["status"] == "completed"

    paper = (
        await db_session.execute(select(GeneratedPaper).where(GeneratedPaper.id == paper_id))
    ).scalar_one()
    assert paper.syllabus_ready is True

    syllabus = (
        await db_session.execute(select(PaperSyllabus).where(PaperSyllabus.paper_id == paper_id))
    ).scalar_one()
    assert manual in syllabus.ocr_text


@pytest.mark.asyncio
@patch(
    "api.paper_generator.extract_text_from_file",
    new_callable=AsyncMock,
    return_value=("Unit 1: Chemistry", 1),
)
async def test_syllabus_upload_plus_manual_text(mock_extract, client, db_session):
    paper_id = await _create_paper(client)
    extra = "Additional topic: Organic compounds and nomenclature rules"
    res = await client.post(
        f"/api/v1/papers/{paper_id}/syllabus",
        files={"file": ("syllabus.pdf", _minimal_pdf(), "application/pdf")},
        data={"manual_text": extra},
    )
    assert res.status_code == 200, res.text

    syllabus = (
        await db_session.execute(select(PaperSyllabus).where(PaperSyllabus.paper_id == paper_id))
    ).scalar_one()
    assert "Unit 1: Chemistry" in syllabus.ocr_text
    assert extra in syllabus.ocr_text
    assert "--- Additional syllabus context ---" in syllabus.ocr_text

    structure = json.loads(syllabus.extracted_structure)
    assert structure.get("units") or structure.get("raw_topic_list")


@pytest.mark.asyncio
async def test_syllabus_empty_submission(client):
    paper_id = await _create_paper(client)
    res = await client.post(f"/api/v1/papers/{paper_id}/syllabus", data={})
    assert res.status_code == 400, res.text
    assert "upload a syllabus or paste" in res.json()["detail"].lower()


@pytest.mark.asyncio
async def test_syllabus_unsupported_file_type(client):
    paper_id = await _create_paper(client)
    res = await client.post(
        f"/api/v1/papers/{paper_id}/syllabus",
        files={"file": ("notes.exe", b"MZ", "application/octet-stream")},
    )
    assert res.status_code == 400, res.text
    assert "unsupported" in res.json()["detail"].lower()
