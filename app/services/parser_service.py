"""
services/parser_service.py - Text extraction from PDF and images.

Vercel-safe: all system-level dependencies (tesseract, poppler) are
imported lazily and fail gracefully. PDF text extraction (PyPDF2) works
everywhere. OCR is available only when tesseract is installed (Docker/local).
"""
import io
import re
import structlog
from typing import Optional

logger = structlog.get_logger()


def extract_text_from_pdf(file_bytes: bytes) -> str:
    """
    Extract text from a PDF using PyPDF2 (pure Python, works on Vercel).
    Falls back to OCR per-page only if tesseract is available.
    """
    try:
        import PyPDF2
    except ImportError:
        raise ValueError("PyPDF2 not installed. Add it to requirements.txt.")

    reader = PyPDF2.PdfReader(io.BytesIO(file_bytes))

    if len(reader.pages) == 0:
        raise ValueError("PDF has no pages.")

    text_parts = []
    for page_num, page in enumerate(reader.pages):
        try:
            page_text = page.extract_text() or ""
        except Exception:
            page_text = ""

        if page_text.strip():
            text_parts.append(page_text)
        else:
            # Try OCR only if tesseract is available (Docker / local)
            ocr_text = _try_ocr_page(file_bytes, page_num)
            if ocr_text:
                text_parts.append(ocr_text)
            else:
                logger.warning(f"Page {page_num + 1}: no text extracted (OCR unavailable)")

    full_text = "\n".join(text_parts)
    if not full_text.strip():
        raise ValueError(
            "No text could be extracted from this PDF. "
            "If it's a scanned document, OCR is only available when running locally with Docker."
        )
    return clean_text(full_text)


def extract_text_from_image(file_bytes: bytes) -> str:
    """
    Extract text from an image using Tesseract OCR.
    Raises a clear error if tesseract is not installed.
    """
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        raise ValueError(
            "OCR is not available in this deployment environment. "
            "Please upload a text-based PDF instead of an image."
        )

    try:
        image = Image.open(io.BytesIO(file_bytes)).convert("L")
        text = pytesseract.image_to_string(image, config="--psm 6")
        return clean_text(text)
    except pytesseract.TesseractNotFoundError:
        raise ValueError(
            "Tesseract OCR is not installed on this server. "
            "Please upload a text-based PDF instead."
        )
    except Exception as e:
        raise ValueError(f"Image processing failed: {str(e)}")


def _try_ocr_page(file_bytes: bytes, page_num: int) -> Optional[str]:
    """
    Attempt OCR on a single PDF page. Returns None if any dependency is missing.
    This is intentionally silent — callers log warnings themselves.
    """
    try:
        from pdf2image import convert_from_bytes
        import pytesseract
        images = convert_from_bytes(
            file_bytes,
            first_page=page_num + 1,
            last_page=page_num + 1,
            dpi=200
        )
        if images:
            return pytesseract.image_to_string(images[0])
    except Exception:
        pass
    return None


def parse_resume_file(file_bytes: bytes, filename: str) -> str:
    """
    Main entry point: parse a resume based on file extension.
    Returns clean extracted text.
    """
    if not file_bytes:
        raise ValueError("File is empty.")

    name = (filename or "").lower().strip()

    if name.endswith(".pdf"):
        return extract_text_from_pdf(file_bytes)

    elif name.endswith((".png", ".jpg", ".jpeg", ".tiff", ".bmp", ".webp")):
        return extract_text_from_image(file_bytes)

    elif name.endswith(".txt"):
        try:
            return clean_text(file_bytes.decode("utf-8", errors="replace"))
        except Exception as e:
            raise ValueError(f"Could not read text file: {e}")

    else:
        ext = name.rsplit(".", 1)[-1] if "." in name else "unknown"
        raise ValueError(
            f"Unsupported file type '.{ext}'. "
            "Please upload a PDF, PNG, JPG, or TXT file."
        )


def clean_text(text: str) -> str:
    """Normalize whitespace and remove non-printable characters."""
    if not text:
        return ""
    # Remove non-printable chars (keep newlines, tabs, standard unicode)
    text = re.sub(r"[^\x09\x0A\x0D\x20-\x7E\u00A0-\uFFFF]", " ", text)
    # Collapse multiple spaces/tabs to single space
    text = re.sub(r"[ \t]+", " ", text)
    # Collapse 3+ newlines to 2
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Strip each line
    lines = [line.strip() for line in text.split("\n")]
    return "\n".join(lines).strip()
