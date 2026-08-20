"""
core/urls.py

URL builder helpers shared between api/ and services/.

Never import from api/ or services/ here — this is a leaf module.
"""

import os


def _api_base() -> str:
    return os.getenv("API_PUBLIC_BASE", "http://localhost:8000").rstrip("/")


def build_file_api_url(file_id: str) -> str:
    """Authenticated download URL: GET /api/v1/files/{file_id}"""
    return f"{_api_base()}/api/v1/files/{file_id}"


def build_static_file_url(stored_path: str) -> str:
    """
    Direct static URL: GET /uploads/...

    Works only when FastAPI StaticFiles is mounted at /uploads (main.py).
    Relative stored_path like ``uploads/answer_sheets/uid/file.pdf``
    is converted to ``/uploads/answer_sheets/uid/file.pdf``.
    """
    normalized = stored_path.replace("\\", "/").lstrip("/")
    if normalized.startswith("uploads/"):
        rel = normalized[len("uploads/"):]
    else:
        rel = normalized
    return f"{_api_base()}/uploads/{rel}"
