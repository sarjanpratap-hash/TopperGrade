"""Shared path helpers for uploaded files."""

from pathlib import Path

# backend/ directory (parent of core/)
BACKEND_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_UPLOAD_DIR = BACKEND_ROOT / "uploads"


def get_upload_root() -> Path:
    """Return the uploads root directory, creating it if needed."""
    import os

    configured = os.getenv("UPLOAD_DIR", "uploads")
    root = Path(configured)
    if not root.is_absolute():
        root = BACKEND_ROOT / root
    root.mkdir(parents=True, exist_ok=True)
    return root


def resolve_stored_file_path(stored_path: str) -> Path:
    """
    Resolve a path stored in the database to an absolute filesystem path.

    Handles relative paths saved as ``uploads/answer_sheets/...`` regardless
    of whether uvicorn was started from ``backend/`` or the repo root.
    """
    path = Path(stored_path.replace("\\", "/"))
    if path.is_absolute():
        return path

    # Primary: relative to backend root (matches upload_service writes)
    candidate = BACKEND_ROOT / path
    if candidate.is_file():
        return candidate

    # Fallback: relative to current working directory
    cwd_candidate = Path.cwd() / path
    if cwd_candidate.is_file():
        return cwd_candidate

    return candidate
