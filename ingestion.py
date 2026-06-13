"""
ingestion.py — FR-1: Token-Aware Context Ingestion & Truncation Layer

Responsibilities:
- Accept base64-encoded document attachments
- Extract text from PDFs (pdfminer.six) and images (pytesseract)
- Clean whitespace
- Estimate token density (4 chars ≈ 1 token)
- Apply priority-based truncation when budget is exceeded
"""

import base64
import io
import re
import logging
from typing import Optional

from config import config

logger = logging.getLogger(__name__)

# Document priority order — LOWEST priority first (pruned first)
DOCUMENT_PRIORITY = [
    "alternative",       # Lowest — pruned first
    "nursing_notes",
    "progress_notes",
    "admission_notes",   # High priority
    "discharge_card",    # Highest — preserved last
]


def _chars_to_tokens(char_count: int) -> int:
    """Approximate token count using 4-char-per-token heuristic (PRD FR-1)."""
    return char_count // 4


def _clean_text(raw: str) -> str:
    """Normalize whitespace and remove junk characters."""
    text = re.sub(r"\r\n|\r", "\n", raw)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_pdf_text(data: bytes) -> str:
    """Extract text from PDF bytes using pdfminer.six."""
    try:
        from pdfminer.high_level import extract_text_to_fp
        from pdfminer.layout import LAParams
        output = io.StringIO()
        extract_text_to_fp(io.BytesIO(data), output, laparams=LAParams())
        return output.getvalue()
    except Exception as e:
        logger.warning(f"PDF extraction failed: {e}")
        return ""


def _extract_image_text(data: bytes) -> str:
    """Extract text from image bytes using pytesseract OCR."""
    try:
        import pytesseract
        import os
        from PIL import Image
        
        default_tesseract = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
        if os.name == 'nt' and os.path.exists(default_tesseract):
            pytesseract.pytesseract.tesseract_cmd = default_tesseract

        image = Image.open(io.BytesIO(data))
        return pytesseract.image_to_string(image)
    except Exception as e:
        logger.warning(f"OCR extraction failed: {e}")
        return ""


def _decode_pua_text(text: str) -> str:
    """Map characters in the Unicode Private Use Area (0xF000-0xF0FF) back to ASCII."""
    res = []
    for char in text:
        cp = ord(char)
        if 0xF000 <= cp <= 0xF0FF:
            res.append(chr(cp - 0xF000))
        else:
            res.append(char)
    return "".join(res)


def decode_and_extract(b64_content: str, mime_type: str = "application/pdf") -> str:
    """
    Decode a base64 document attachment and extract its text content.

    Args:
        b64_content: Base64-encoded file content
        mime_type: MIME type hint for routing extraction strategy

    Returns:
        Cleaned extracted text string
    """
    try:
        raw_bytes = base64.b64decode(b64_content)
    except Exception as e:
        logger.error(f"Base64 decode failed: {e}")
        return ""

    if "pdf" in mime_type.lower():
        text = _extract_pdf_text(raw_bytes)
    elif any(t in mime_type.lower() for t in ["image", "jpeg", "png", "tiff"]):
        text = _extract_image_text(raw_bytes)
    else:
        # Attempt UTF-8 plain text decode
        try:
            text = raw_bytes.decode("utf-8", errors="replace")
        except Exception:
            text = ""

    text = _decode_pua_text(text)
    return _clean_text(text)


def build_document_corpus(documents: dict[str, str]) -> str:
    """
    FR-1: Assemble and truncate documents into a token-safe corpus string.

    Args:
        documents: Dict mapping document type key → raw text content
                   e.g. {"discharge_card": "...", "nursing_notes": "..."}

    Returns:
        Assembled corpus string within token budget
    """
    max_chars = config.MAX_TOKENS_PER_REQUEST * 4  # Convert token budget → chars
    threshold_chars = int(max_chars * config.TOKEN_TRUNCATION_THRESHOLD)

    # Sort documents by priority (highest priority last so we build from top)
    sorted_docs = sorted(
        documents.items(),
        key=lambda kv: _priority_rank(kv[0])
    )

    assembled_parts: list[str] = []
    total_chars = 0

    for doc_type, content in sorted_docs:
        if not content or not content.strip():
            continue

        cleaned = _clean_text(content)
        segment = f"=== {doc_type.upper()} ===\n{cleaned}\n"

        if total_chars + len(segment) > threshold_chars:
            # Check if this doc type is low priority — trim it
            rank = _priority_rank(doc_type)
            if rank <= 2:  # alternative or nursing_notes
                logger.info(f"Truncating low-priority document: {doc_type} "
                            f"(total chars would be {total_chars + len(segment)}, threshold {threshold_chars})")
                # Try fitting a trimmed version
                available = threshold_chars - total_chars
                if available > 200:
                    trimmed = segment[:available] + "\n[...TRUNCATED — context budget exceeded...]"
                    assembled_parts.append(trimmed)
                    total_chars += len(trimmed)
                continue  # Skip or already added trimmed version
            else:
                # High priority — keep but warn
                logger.warning(f"Token budget tight — keeping high-priority doc: {doc_type}")

        assembled_parts.append(segment)
        total_chars += len(segment)

    corpus = "\n".join(assembled_parts)
    safe_max_chars = min(max_chars, 16000)
    if len(corpus) > safe_max_chars:
        logger.warning(f"Hard truncating final corpus from {len(corpus)} to {safe_max_chars} chars to prevent API rate limits.")
        corpus = corpus[:safe_max_chars] + "\n\n[...TRUNCATED — Hard token limit exceeded...]"

    estimated_tokens = _chars_to_tokens(len(corpus))
    logger.info(f"Corpus assembled: ~{estimated_tokens} tokens from {len(assembled_parts)} documents")

    return corpus


def _priority_rank(doc_type: str) -> int:
    """Return numeric rank for a document type (lower = lower priority = pruned first)."""
    doc_type_lower = doc_type.lower()
    for i, priority_key in enumerate(DOCUMENT_PRIORITY):
        if priority_key in doc_type_lower:
            return i
    return 1  # Unknown types treated as low priority
