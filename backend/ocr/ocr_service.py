"""
backend/ocr/ocr_service.py

OCR engine for TopperGrade answer-sheet processing.

Public interface
---------------
    OcrResult                  — dataclass returned per extracted Q&A block
    OcrService().extract_text(file_path) -> list[OcrResult]
    OcrService().get_raw_lines(file_path) -> list[_RawLine]  (debug / preview)

Engines
-------
    Primary  : PaddleOCR  — better accuracy on handwritten / low-quality scans,
                             built-in angle classifier for rotated images,
                             supports English and Hindi.
    Fallback : Tesseract  — used when PaddleOCR is unavailable or produces
                             results below OCR_MIN_CONFIDENCE.

Processing pipeline (per call to extract_text)
----------------------------------------------
    1. Detect file type (pdf / png / jpg / jpeg)
    2. Load pages → list[(numpy_image, page_number)]
       • PDF  : pdf2image (poppler backend), configurable DPI
       • Image: PIL.Image → numpy array
    3. Preprocess each page (OpenCV)
       a. Upscale images narrower than 1 000 px (improves OCR on phone photos)
       b. Grayscale conversion
       c. CLAHE — adaptive contrast equalisation (fixes dark / over-exposed scans)
       d. Fast non-local-means denoising (smooths paper grain / copy artefacts)
       e. Adaptive binarisation (handles uneven lighting across the page)
       f. Back-convert to RGB (both engines expect 3-channel input)
       NOTE: PaddleOCR's use_angle_cls=True corrects text rotation internally —
       explicit deskewing is not needed.
    4. OCR each page
       a. PaddleOCR  → list[_RawLine]  (average confidence checked)
       b. Tesseract  → list[_RawLine]  (fallback if PaddleOCR unavailable / low conf)
    5. Parse Q&A blocks from raw lines (_parse_qa_blocks)
       • Regex detects question-number markers (Q1, Q.1, 1., 1), (1), Question 1 …)
       • Accumulates answer text between markers
       • Computes per-block average confidence
    6. Return list[OcrResult] sorted by (page, question_number)

Environment variables (all optional — safe defaults provided)
-------------------------------------------------------------
    OCR_USE_GPU             false     — set true for CUDA-enabled PaddleOCR
    PADDLE_LANG             en        — 'en', 'hi', or 'en' (multi-lang via Tesseract)
    TESSERACT_LANG          eng+hin   — Tesseract language pack(s)
    OCR_MIN_CONFIDENCE      0.40      — below this, PaddleOCR result is discarded
    OCR_FALLBACK_TESSERACT  true      — enable Tesseract fallback
    PDF_DPI                 200       — DPI used when rasterising PDF pages

System requirements (must be installed separately)
--------------------------------------------------
    poppler-utils  — required by pdf2image for PDF rasterisation
    tesseract-ocr  — required by pytesseract (+ tesseract-ocr-hin for Hindi)
    (see requirements.txt for version-pinned Python package list)
"""

import asyncio
import logging
import re
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# ─── Logger ───────────────────────────────────────────────────────────────────

logger = logging.getLogger(__name__)


# ─── Settings ─────────────────────────────────────────────────────────────────


class OcrSettings(BaseSettings):
    """
    OCR-specific configuration loaded from the environment / .env file.

    All fields are optional — the defaults are suitable for development.
    Override in production via environment variables or .env.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    ocr_use_gpu: bool = Field(
        default=False,
        alias="OCR_USE_GPU",
        description="Enable GPU acceleration for PaddleOCR (requires CUDA).",
    )
    paddle_lang: str = Field(
        default="en",
        alias="PADDLE_LANG",
        description="PaddleOCR language code: 'en' for English, 'hi' for Hindi.",
    )
    tesseract_lang: str = Field(
        default="eng+hin",
        alias="TESSERACT_LANG",
        description="Tesseract language pack(s) — '+' separated (e.g. 'eng+hin').",
    )
    ocr_min_confidence: float = Field(
        default=0.40,
        alias="OCR_MIN_CONFIDENCE",
        ge=0.0,
        le=1.0,
        description="Minimum average confidence to accept PaddleOCR output.",
    )
    ocr_fallback_tesseract: bool = Field(
        default=True,
        alias="OCR_FALLBACK_TESSERACT",
        description="Fall back to Tesseract when PaddleOCR confidence is too low.",
    )
    pdf_dpi: int = Field(
        default=200,
        alias="PDF_DPI",
        ge=72,
        le=600,
        description="DPI used when rasterising PDF pages. Higher = more detail, slower.",
    )


_settings = OcrSettings()


# ─── Data structures ──────────────────────────────────────────────────────────


@dataclass
class OcrResult:
    """
    A single extracted question-answer block.

    Attributes:
        question_number  Detected question number as a string (e.g. '1', '2a').
                         '0' means the text precedes the first detected question.
        answer           Cleaned, concatenated answer text for this question.
        confidence       Average OCR confidence across all lines in the block (0–1).
        page             1-based page number where this block begins.
    """

    question_number: str
    answer: str
    confidence: float
    page: int

    def to_dict(self) -> dict[str, Any]:
        """Serialise to the documented API output format."""
        return {
            "question_number": self.question_number,
            "answer": self.answer,
            "confidence": round(self.confidence, 4),
            "page": self.page,
        }


class _RawLine(NamedTuple):
    """
    A single recognised text line from either OCR engine.

    y_pos and x_pos are normalised (0–1) bounding-box coordinates used to
    sort lines in reading order (top-to-bottom, left-to-right) before parsing.
    """

    text: str
    confidence: float
    page: int
    y_pos: float   # normalised top edge of the bounding box
    x_pos: float   # normalised left edge of the bounding box


# ─── Question-number regex ────────────────────────────────────────────────────
#
# Matches the most common handwritten and printed question markers used in
# Indian school / college answer sheets, in both English and Roman numerals.
#
# Capture groups are named q1–q4 for clarity; exactly one will be non-None
# on any successful match.
#
# Examples matched:
#   Q1   Q.1   Q 1   Q-1
#   Question 1   Ques 1   Ques.1
#   1.   1)   1:   1 .   1 )
#   (1)  (1).

_QN_PATTERN = re.compile(
    r"""
    ^[\s]*                              # optional leading whitespace
    (?:
        Q[\.\- ]?\s*(?P<q1>\d+)         # Q1  Q.1  Q-1  Q 1
      | (?:Question|Ques)[\.\- ]?\s*(?P<q2>\d+)   # Question 1  Ques.2
      | (?P<q3>\d+)\s*[.):\-]\s+        # 1.  1)  1:  1-  followed by space
      | \(\s*(?P<q4>\d+)\s*\)           # (1)
    )
    """,
    re.VERBOSE | re.IGNORECASE,
)

# Minimum printable characters for a line to be stored as answer content
_MIN_ANSWER_CHARS: int = 2


# ─── PaddleOCR — lazy singleton ───────────────────────────────────────────────
#
# PaddleOCR takes several seconds to initialise (model download + compile).
# We initialise it once per process using double-checked locking and cache
# the instance.  A None result means the library is not installed.

_paddle_lock = threading.Lock()
_paddle_instance: Optional[Any] = None
_paddle_available: Optional[bool] = None  # None = not yet checked


def _get_paddle_ocr() -> Optional[Any]:
    """
    Return the module-level PaddleOCR singleton, initialising on first call.

    Thread-safe via double-checked locking.
    Returns None if paddleocr is not installed so callers can fall through
    to Tesseract without raising an ImportError at startup.

    Model downloads can fail transiently on first run (common on Windows dev).
    We retry with and without the angle-classifier model before giving up.
    """
    global _paddle_instance, _paddle_available

    # Fast path: already determined (no lock needed)
    if _paddle_available is False:
        return None
    if _paddle_instance is not None:
        return _paddle_instance

    with _paddle_lock:
        # Re-check under lock (another thread may have initialised first)
        if _paddle_instance is not None:
            return _paddle_instance

        try:
            from paddleocr import PaddleOCR  # type: ignore[import-untyped]
        except ImportError:
            logger.warning(
                "paddleocr / paddlepaddle not installed — "
                "PaddleOCR will be skipped. "
                "Install with: pip install paddlepaddle paddleocr"
            )
            _paddle_available = False
            return None

        init_attempts = (
            (True,  "angle_cls=True"),
            (False, "angle_cls=False (smaller model set)"),
        )
        last_exc: Optional[Exception] = None

        for use_angle_cls, label in init_attempts:
            try:
                logger.info(
                    "Initialising PaddleOCR (%s lang=%s gpu=%s) — first call only …",
                    label,
                    _settings.paddle_lang,
                    _settings.ocr_use_gpu,
                )
                _paddle_instance = PaddleOCR(
                    use_angle_cls=use_angle_cls,
                    lang=_settings.paddle_lang,
                    use_gpu=_settings.ocr_use_gpu,
                    show_log=False,
                    enable_mkldnn=False,
                )
                _paddle_available = True
                logger.info("PaddleOCR ready (%s).", label)
                break
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "PaddleOCR init failed (%s): %s — retrying …",
                    label, exc,
                )
                _paddle_instance = None

        if _paddle_instance is None:
            logger.error(
                "PaddleOCR initialisation failed after all attempts: %s",
                last_exc,
                exc_info=last_exc,
            )
            _paddle_available = False

    return _paddle_instance


# ─── OCR Service ──────────────────────────────────────────────────────────────


class OcrService:
    """
    Async OCR service for TopperGrade answer sheets.

    All CPU-bound operations (PDF conversion, image preprocessing, OCR inference)
    run inside asyncio.to_thread() so the FastAPI event loop is never blocked.

    Usage
    -----
    service = OcrService()
    results = await service.extract_text("/srv/uploads/abc.pdf")
    # → [OcrResult(question_number='1', answer='…', confidence=0.92, page=1), …]
    """

    # ── Public API ────────────────────────────────────────────────────────────

    async def extract_text(self, file_path: str) -> list[OcrResult]:
        """
        Full pipeline: load → preprocess → OCR → parse Q&A blocks.

        Args:
            file_path: Absolute or relative path to a PDF, PNG, JPG, or JPEG file.

        Returns:
            List of OcrResult objects sorted by (page, question_number).
            An empty list means the file was loaded but contained no readable text.

        Raises:
            ValueError   — file not found or unsupported extension.
            RuntimeError — both engines failed or returned zero lines.
        """
        path = self._validate_path(file_path)
        ext  = path.suffix.lower().lstrip(".")

        logger.info("extract_text: START path=%r ext=%s", file_path, ext)

        # Load file as a list of (numpy_image, 1-based page number) pairs
        pages: list[tuple[Any, int]] = await asyncio.to_thread(
            self._load_pages, path, ext
        )

        if not pages:
            raise RuntimeError(
                f"No pages could be loaded from '{file_path}'.  "
                "The file may be blank or unreadable by the PDF/image library."
            )

        # OCR each page (preprocessing + engine selection)
        all_lines: list[_RawLine] = []
        for image_array, page_num in pages:
            page_lines = await self._ocr_page(image_array, page_num)
            all_lines.extend(page_lines)

        if not all_lines:
            raise RuntimeError(
                "OCR produced no readable text.  "
                "Possible causes: blank file, severe corruption, "
                "or image quality too low for both engines."
            )

        # Group raw lines into Q&A blocks
        results = self._parse_qa_blocks(all_lines)

        logger.info(
            "extract_text: DONE path=%r pages=%d lines=%d blocks=%d",
            file_path, len(pages), len(all_lines), len(results),
        )
        return results

    async def get_raw_lines(self, file_path: str) -> list[dict[str, Any]]:
        """
        Return raw OCR lines without Q&A parsing — useful for debugging and
        previewing OCR quality before tuning the question-number regex.

        Returns:
            [{"text": "…", "confidence": 0.95, "page": 1}, …]
        """
        path = self._validate_path(file_path)
        ext  = path.suffix.lower().lstrip(".")

        pages = await asyncio.to_thread(self._load_pages, path, ext)
        all_lines: list[_RawLine] = []
        for image_array, page_num in pages:
            page_lines = await self._ocr_page(image_array, page_num)
            all_lines.extend(page_lines)

        return [
            {
                "text": line.text,
                "confidence": round(line.confidence, 4),
                "page": line.page,
                "y_pos": round(line.y_pos, 4),
                "x_pos": round(line.x_pos, 4),
            }
            for line in all_lines
        ]

    async def get_first_page_raw_lines(self, file_path: str) -> list[dict[str, Any]]:
        """
        OCR only the first page of a PDF (or the full image for image files).
        Used for student header extraction without processing the whole sheet.
        """
        path = self._validate_path(file_path)
        ext  = path.suffix.lower().lstrip(".")

        if ext == "pdf":
            pages = await asyncio.to_thread(self._load_first_pdf_page, path)
        else:
            pages = await asyncio.to_thread(self._image_to_pages, path)

        all_lines: list[_RawLine] = []
        for image_array, page_num in pages:
            page_lines = await self._ocr_page(image_array, page_num)
            all_lines.extend(page_lines)

        return [
            {
                "text": line.text,
                "confidence": round(line.confidence, 4),
                "page": line.page,
                "y_pos": round(line.y_pos, 4),
                "x_pos": round(line.x_pos, 4),
            }
            for line in all_lines
        ]

    @staticmethod
    def _load_first_pdf_page(path: Path) -> list[tuple[Any, int]]:
        """Load only page 1 of a PDF."""
        try:
            return OcrService._pdf_first_page_poppler(path)
        except Exception as poppler_exc:
            logger.warning(
                "first_page poppler failed for %s (%s) — trying PyMuPDF",
                path.name, poppler_exc,
            )
            return OcrService._pdf_first_page_pymupdf(path)

    @staticmethod
    def _pdf_first_page_poppler(path: Path) -> list[tuple[Any, int]]:
        try:
            from pdf2image import convert_from_path  # type: ignore[import-untyped]
        except ImportError as exc:
            raise RuntimeError("pdf2image is not installed.") from exc

        import numpy as np

        with tempfile.TemporaryDirectory() as tmp:
            pil_pages = convert_from_path(
                str(path),
                dpi=_settings.pdf_dpi,
                first_page=1,
                last_page=1,
                output_folder=tmp,
                fmt="png",
                thread_count=1,
                use_pdftocairo=True,
            )
            if not pil_pages:
                raise RuntimeError(f"No pages rendered from {path.name}")
            return [(np.array(pil_pages[0].convert("RGB"), dtype=np.uint8), 1)]

    @staticmethod
    def _pdf_first_page_pymupdf(path: Path) -> list[tuple[Any, int]]:
        import fitz  # type: ignore[import-untyped]
        import numpy as np

        dpi = _settings.pdf_dpi
        zoom = dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)
        with fitz.open(path) as doc:
            if doc.page_count < 1:
                raise RuntimeError(f"PDF has no pages: {path.name}")
            page = doc.load_page(0)
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            if pix.n == 4:
                img = img[:, :, :3]
            return [(img, 1)]

    # ── Path validation ───────────────────────────────────────────────────────

    @staticmethod
    def _validate_path(file_path: str) -> Path:
        """
        Check the file exists and has a supported extension.

        Raises:
            ValueError on missing file or unsupported extension.
        """
        path = Path(file_path)

        if not path.exists():
            raise ValueError(f"File not found: '{file_path}'")

        ext = path.suffix.lower().lstrip(".")
        if ext not in {"pdf", "png", "jpg", "jpeg"}:
            raise ValueError(
                f"Unsupported file type '.{ext}'.  "
                f"Allowed: PDF, PNG, JPG, JPEG."
            )
        return path

    # ── Page loading ──────────────────────────────────────────────────────────

    def _load_pages(self, path: Path, ext: str) -> list[tuple[Any, int]]:
        """
        Synchronous helper — always called inside asyncio.to_thread().
        Routes to the correct loader based on file type.
        """
        if ext == "pdf":
            return self._pdf_to_images(path)
        return self._image_to_pages(path)

    @staticmethod
    def _pdf_to_images(path: Path) -> list[tuple[Any, int]]:
        """
        Convert every page of a PDF to a numpy RGB image.

        Primary: pdf2image + poppler (pdftocairo).
        Fallback: PyMuPDF (fitz) when poppler is not installed — common on Windows dev.
        """
        try:
            return OcrService._pdf_to_images_poppler(path)
        except Exception as poppler_exc:
            logger.warning(
                "pdf2image/poppler failed for %s (%s) — trying PyMuPDF fallback",
                path.name, poppler_exc,
            )
            return OcrService._pdf_to_images_pymupdf(path)

    @staticmethod
    def _pdf_to_images_poppler(path: Path) -> list[tuple[Any, int]]:
        """
        Convert every page of a PDF to a numpy RGB image using pdf2image.

        pdf2image wraps poppler's pdftoppm / pdftocairo — poppler-utils must
        be installed on the system (see requirements.txt for instructions).

        Returns list of (numpy_array, 1-based-page) tuples.
        """
        try:
            from pdf2image import convert_from_path  # type: ignore[import-untyped]
        except ImportError as exc:
            raise RuntimeError(
                "pdf2image is not installed.  "
                "Install it: pip install pdf2image  "
                "Also install poppler-utils on your system."
            ) from exc

        import numpy as np

        logger.debug("pdf_to_images: %s dpi=%d", path.name, _settings.pdf_dpi)

        # Use a temporary directory — pdf2image writes intermediate page files
        # there and cleans them up when the context manager exits.
        with tempfile.TemporaryDirectory() as tmp:
            pil_pages = convert_from_path(
                str(path),
                dpi=_settings.pdf_dpi,
                output_folder=tmp,
                fmt="png",
                thread_count=2,
                use_pdftocairo=True,   # Higher quality than pdftoppm for text PDFs
            )
            # Convert immediately while tmp is still alive
            return [
                (np.array(img.convert("RGB"), dtype=np.uint8), idx + 1)
                for idx, img in enumerate(pil_pages)
            ]

    @staticmethod
    def _pdf_to_images_pymupdf(path: Path) -> list[tuple[Any, int]]:
        """
        Rasterise PDF pages with PyMuPDF when poppler/pdf2image is unavailable.

        Uses the configured PDF_DPI setting for resolution.
        """
        try:
            import fitz  # PyMuPDF  # noqa: PLC0415
        except ImportError as exc:
            raise RuntimeError(
                "Neither poppler (pdf2image) nor PyMuPDF is available for PDF rasterisation. "
                "Install poppler-utils or: pip install pymupdf"
            ) from exc

        import numpy as np

        dpi = _settings.pdf_dpi
        zoom = dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)

        logger.info("pdf_to_images_pymupdf: %s dpi=%d", path.name, dpi)

        doc = fitz.open(str(path))
        pages: list[tuple[Any, int]] = []
        try:
            for idx in range(len(doc)):
                pix = doc[idx].get_pixmap(matrix=matrix, alpha=False)
                channels = pix.n
                img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                    pix.height, pix.width, channels
                )
                if channels == 4:
                    img = img[:, :, :3]
                pages.append((img, idx + 1))
        finally:
            doc.close()

        if not pages:
            raise RuntimeError(f"PyMuPDF loaded zero pages from '{path.name}'")

        logger.info("pdf_to_images_pymupdf: rendered %d page(s) from %s", len(pages), path.name)
        return pages

    @staticmethod
    def _image_to_pages(path: Path) -> list[tuple[Any, int]]:
        """Load a single image file (PNG / JPG / JPEG) as a numpy RGB array."""
        try:
            from PIL import Image  # type: ignore[import-untyped]
        except ImportError as exc:
            raise RuntimeError(
                "Pillow is not installed.  Install: pip install Pillow"
            ) from exc

        import numpy as np

        img = Image.open(path).convert("RGB")
        return [(np.array(img, dtype=np.uint8), 1)]

    # ── Image preprocessing ───────────────────────────────────────────────────

    @staticmethod
    def _preprocess(image: Any) -> Any:
        """
        Apply image-quality improvements before OCR inference.

        This improves accuracy on:
          • Dark or over-exposed scans
          • Photocopied / faxed sheets with paper grain
          • Phone photos with uneven ambient lighting
          • Very small / low-resolution images

        Falls back to the original image without error when OpenCV (cv2)
        is not installed, so the service degrades gracefully.
        """
        try:
            import cv2  # type: ignore[import-untyped]
        except ImportError:
            logger.debug("preprocess: cv2 not available — skipping preprocessing")
            return image

        h, w = image.shape[:2]

        # ── 1. Upscale narrow images ──────────────────────────────────────────
        # Minimum 1 000 px wide ensures enough resolution for small fonts.
        if w < 1_000:
            scale = 1_000 / w
            image = cv2.resize(
                image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC
            )
            logger.debug("preprocess: upscaled %dx%d → %dx%d", w, h, image.shape[1], image.shape[0])

        # ── 2. Grayscale ──────────────────────────────────────────────────────
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)

        # ── 3. CLAHE — adaptive contrast ──────────────────────────────────────
        # Normalises brightness locally so dark corners don't lose text detail.
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        gray  = clahe.apply(gray)

        # ── 4. Denoise ────────────────────────────────────────────────────────
        # fastNlMeansDenoising is effective on paper grain without blurring edges.
        gray = cv2.fastNlMeansDenoising(
            gray, h=10, templateWindowSize=7, searchWindowSize=21
        )

        # ── 5. Adaptive threshold — binarise ─────────────────────────────────
        # Handles gradients across the page; GAUSSIAN_C reduces noise near edges.
        binary = cv2.adaptiveThreshold(
            gray,
            maxValue=255,
            adaptiveMethod=cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            thresholdType=cv2.THRESH_BINARY,
            blockSize=11,
            C=2,
        )

        # ── 6. Back to RGB ────────────────────────────────────────────────────
        return cv2.cvtColor(binary, cv2.COLOR_GRAY2RGB)

    # ── Page OCR orchestration ────────────────────────────────────────────────

    @staticmethod
    def _pick_best_lines(*candidates: list[_RawLine]) -> list[_RawLine]:
        """
        Choose the OCR candidate with the most usable text.

        Adaptive binarisation helps printed sheets but often destroys
        handwritten answer sheets — run both paths and keep the winner.
        """
        best: list[_RawLine] = []
        best_score = -1.0

        for lines in candidates:
            if not lines:
                continue
            char_count = sum(len(ln.text) for ln in lines)
            avg_conf = sum(ln.confidence for ln in lines) / len(lines)
            score = char_count * 10.0 + len(lines) * 5.0 + avg_conf
            if score > best_score:
                best_score = score
                best = lines

        return best

    async def _ocr_page(self, image: Any, page: int) -> list[_RawLine]:
        """
        OCR a single page.

        Strategy:
          1. Run PaddleOCR on preprocessed AND original image; keep the richer result.
          2. Accept if average confidence ≥ OCR_MIN_CONFIDENCE.
          3. Fallback to Tesseract on both variants if PaddleOCR is absent or low conf.
          4. Return best available result; log a warning if nothing was extracted.
        """
        preprocessed = await asyncio.to_thread(self._preprocess, image)

        # ── Attempt 1: PaddleOCR (preprocessed + original) ────────────────────
        # Run sequentially — parallel Paddle inference can crash on some Windows builds.
        paddle_pre = await asyncio.to_thread(self._run_paddleocr, preprocessed, page)
        paddle_raw = await asyncio.to_thread(self._run_paddleocr, image, page)
        paddle_lines = self._pick_best_lines(paddle_pre, paddle_raw)

        if paddle_lines:
            avg_conf = sum(l.confidence for l in paddle_lines) / len(paddle_lines)
            if avg_conf >= _settings.ocr_min_confidence:
                logger.debug(
                    "_ocr_page: page=%d PaddleOCR accepted avg_conf=%.3f lines=%d",
                    page, avg_conf, len(paddle_lines),
                )
                return paddle_lines
            logger.debug(
                "_ocr_page: page=%d PaddleOCR avg_conf=%.3f < threshold=%.3f — trying fallback",
                page, avg_conf, _settings.ocr_min_confidence,
            )

        # ── Attempt 2: Tesseract ──────────────────────────────────────────────
        if _settings.ocr_fallback_tesseract:
            tess_pre = await asyncio.to_thread(self._run_tesseract, preprocessed, page)
            tess_raw = await asyncio.to_thread(self._run_tesseract, image, page)
            tess_lines = self._pick_best_lines(tess_pre, tess_raw)
            if tess_lines:
                logger.debug(
                    "_ocr_page: page=%d Tesseract fallback lines=%d",
                    page, len(tess_lines),
                )
                return tess_lines

        # Last resort — return low-confidence PaddleOCR lines rather than nothing
        if paddle_lines:
            logger.warning(
                "_ocr_page: page=%d returning low-confidence PaddleOCR output "
                "(Tesseract also unavailable / empty)",
                page,
            )
            return paddle_lines

        logger.warning("_ocr_page: page=%d — both engines returned no text", page)
        return []

    # ── PaddleOCR engine ─────────────────────────────────────────────────────

    @staticmethod
    def _run_paddleocr(image: Any, page: int) -> list[_RawLine]:
        """
        Run PaddleOCR on a preprocessed numpy image (synchronous).

        PaddleOCR result layout per page:
            [
              [  [[x1,y1],[x2,y2],[x3,y3],[x4,y4]],  [text, confidence]  ],
              …
            ]

        Bounding-box corners are normalised by image dimensions to give
        portable y_pos / x_pos values for cross-page line sorting.
        """
        ocr_engine = _get_paddle_ocr()
        if ocr_engine is None:
            return []

        try:
            raw = ocr_engine.ocr(image, cls=True)
        except Exception as exc:
            logger.error("_run_paddleocr: inference failed page=%d — %s", page, exc)
            return []

        # raw is a list-of-pages; each page is a list of detections (or None)
        if not raw or not raw[0]:
            return []

        h, w = image.shape[:2]
        lines: list[_RawLine] = []

        for detection in raw[0]:
            if not detection:
                continue
            bbox, (text, conf) = detection
            text = (text or "").strip()
            if not text or conf < 0.05:   # discard near-zero confidence noise
                continue

            # Top-left corner of the quadrilateral bounding box
            y_pos = min(pt[1] for pt in bbox) / max(h, 1)
            x_pos = min(pt[0] for pt in bbox) / max(w, 1)

            lines.append(_RawLine(
                text=text,
                confidence=float(conf),
                page=page,
                y_pos=y_pos,
                x_pos=x_pos,
            ))

        # Reading order: top-to-bottom first, then left-to-right within a row
        lines.sort(key=lambda ln: (round(ln.y_pos, 2), ln.x_pos))
        return lines

    # ── Tesseract engine ──────────────────────────────────────────────────────

    @staticmethod
    def _run_tesseract(image: Any, page: int) -> list[_RawLine]:
        """
        Run Tesseract OCR via pytesseract (synchronous).

        Uses image_to_data() for per-word bounding boxes and confidence scores.
        Words are grouped into logical lines by their (block_num, par_num,
        line_num) coordinates from Tesseract's internal layout analysis.

        --psm 6 (uniform block of text) works well for answer sheets laid
        out as continuous paragraphs; adjust to --psm 3 for mixed layouts.
        """
        try:
            import pytesseract  # type: ignore[import-untyped]
            from pytesseract import Output  # type: ignore[import-untyped]
        except ImportError:
            logger.warning("_run_tesseract: pytesseract not installed — skipping")
            return []

        try:
            data = pytesseract.image_to_data(
                image,
                output_type=Output.DICT,
                lang=_settings.tesseract_lang,
                config="--psm 6 --oem 3",  # LSTM engine, uniform text block
            )
        except Exception as exc:
            logger.error("_run_tesseract: failed page=%d — %s", page, exc)
            return []

        h, w = image.shape[:2]
        n    = len(data["text"])

        # Group words into logical lines by Tesseract's layout coordinates
        line_map: dict[tuple[int, int, int], list[dict[str, Any]]] = {}
        for i in range(n):
            raw_text = data["text"][i]
            conf_int = int(data["conf"][i])
            if not raw_text or not raw_text.strip() or conf_int < 0:
                continue
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            line_map.setdefault(key, []).append({
                "text": raw_text.strip(),
                "conf": conf_int / 100.0,
                "top":  data["top"][i],
                "left": data["left"][i],
            })

        lines: list[_RawLine] = []
        for words in line_map.values():
            if not words:
                continue
            words.sort(key=lambda wd: wd["left"])
            line_text = " ".join(wd["text"] for wd in words)
            avg_conf  = sum(wd["conf"] for wd in words) / len(words)
            y_pos     = words[0]["top"]  / max(h, 1)
            x_pos     = words[0]["left"] / max(w, 1)
            lines.append(_RawLine(
                text=line_text,
                confidence=avg_conf,
                page=page,
                y_pos=y_pos,
                x_pos=x_pos,
            ))

        lines.sort(key=lambda ln: (round(ln.y_pos, 2), ln.x_pos))
        return lines

    # ── Q&A parser ────────────────────────────────────────────────────────────

    @staticmethod
    def _parse_qa_blocks(lines: list[_RawLine]) -> list[OcrResult]:
        """
        Group raw OCR lines into question-answer blocks.

        Algorithm
        ---------
        Scan lines sequentially.  When a line matches _QN_PATTERN:
          • Flush the current buffer as an OcrResult (if non-empty).
          • Start a new buffer for the detected question number.
          • If text follows the question-number marker on the same line,
            treat it as the start of the answer (inline answer).
        Lines that do not match are appended to the current answer buffer.

        Text that appears before the first detected question marker is
        grouped under question_number='0' (preamble / student info header).

        The final buffer is flushed after the last line is processed.

        Sorting
        -------
        Results are sorted by (page, int(question_number)) for numeric order.
        Non-numeric question numbers (e.g. '2a') sort after numeric ones.
        """
        results: list[OcrResult] = []

        current_qn:   str        = "0"
        current_page: int        = lines[0].page if lines else 1
        answer_parts: list[str]  = []
        conf_values:  list[float] = []

        def _flush() -> None:
            """Commit the accumulated answer buffer as an OcrResult."""
            if not answer_parts:
                return
            text = " ".join(answer_parts).strip()
            # Skip blocks that are just whitespace / single characters
            if len(text.replace(" ", "")) < _MIN_ANSWER_CHARS:
                return
            avg_conf = sum(conf_values) / len(conf_values) if conf_values else 0.0
            results.append(OcrResult(
                question_number=current_qn,
                answer=text,
                confidence=round(avg_conf, 4),
                page=current_page,
            ))

        for line in lines:
            text = line.text.strip()
            if not text:
                continue

            match = _QN_PATTERN.match(text)
            if match:
                _flush()

                # Extract the matched question number (first non-None group)
                qn = (
                    match.group("q1")
                    or match.group("q2")
                    or match.group("q3")
                    or match.group("q4")
                    or "?"
                )
                current_qn   = qn
                current_page = line.page
                answer_parts = []
                conf_values  = []

                # Inline answer — text after the Q-number marker on the same line
                inline = text[match.end():].strip()
                if inline:
                    answer_parts.append(inline)
                    conf_values.append(line.confidence)
            else:
                answer_parts.append(text)
                conf_values.append(line.confidence)

        _flush()   # commit the last block

        # Numeric sort by (page, question_number)
        def _sort_key(r: OcrResult) -> tuple[int, int, str]:
            try:
                return (r.page, int(r.question_number), "")
            except ValueError:
                return (r.page, 9_999, r.question_number)

        results.sort(key=_sort_key)
        return results
