import re
from dataclasses import dataclass
import fitz  # PyMuPDF
from fastapi import HTTPException, status
from backend.config import settings

PDF_MAGIC_HEADER = b"%PDF-"


@dataclass
class ExtractedBook:
    title: str
    page_count: int
    detected_language: str
    full_text: str
    chunks: list[str]
    character_count: int


def detect_language_en_hi(text: str) -> str:
    """Detect whether text is predominantly Hindi (Devanagari) or English (Latin)."""
    devanagari_chars = len(re.findall(r"[\u0900-\u097F]", text))
    latin_chars = len(re.findall(r"[A-Za-z]", text))

    if devanagari_chars == 0 and latin_chars == 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No readable English or Hindi text found in this PDF. Scanned image-only PDFs are not supported.",
        )

    return "hi" if devanagari_chars > latin_chars else "en"


def clean_extracted_text(raw_text: str) -> str:
    """Normalize whitespace, fix hyphenated line breaks, and strip control characters."""
    # Rejoin words split across lines with a hyphen (e.g., "infor-\nmation" -> "information")
    text = re.sub(r"-\s*\n\s*", "", raw_text)
    # Replace single newlines inside paragraphs with spaces while preserving paragraph breaks
    text = re.sub(r"(?<!\n)\n(?!\n)", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Collapse repeated spaces/tabs
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def split_into_tts_chunks(text: str, max_chars: int = settings.tts_chunk_char_limit) -> list[str]:
    """Split text along English (., !, ?) and Hindi (।) sentence boundaries."""
    sentences = re.split(r"(?<=[.!?।])\s+", text)
    chunks: list[str] = []
    current_chunk = ""

    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue

        # Hard-wrap single overly long sentences that exceed max_chars
        while len(sentence) > max_chars:
            split_at = sentence.rfind(" ", 0, max_chars)
            if split_at == -1:
                split_at = max_chars
            if current_chunk:
                chunks.append(current_chunk.strip())
                current_chunk = ""
            chunks.append(sentence[:split_at].strip())
            sentence = sentence[split_at:].strip()

        if len(current_chunk) + len(sentence) + 1 <= max_chars:
            current_chunk = f"{current_chunk} {sentence}".strip()
        else:
            if current_chunk:
                chunks.append(current_chunk.strip())
            current_chunk = sentence

    if current_chunk:
        chunks.append(current_chunk.strip())

    return chunks


def extract_pdf_content(
    file_bytes: bytes,
    filename: str,
    preferred_language: str | None = None,
) -> ExtractedBook:
    max_bytes = settings.max_pdf_size_mb * 1024 * 1024
    if not file_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")

    if len(file_bytes) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"PDF exceeds the {settings.max_pdf_size_mb} MB size limit.",
        )

    if not file_bytes.lstrip().startswith(PDF_MAGIC_HEADER):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file format. Only genuine PDF documents are accepted.",
        )

    try:
        doc = fitz.open(stream=file_bytes, filetype="pdf")
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not read PDF file. It may be corrupted.",
        )

    try:
        if doc.is_encrypted:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Password-protected PDFs are not supported. Please unlock the PDF first.",
            )

        page_count = len(doc)
        if page_count == 0:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="PDF contains zero pages.")

        if page_count > settings.max_pdf_pages:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"PDF has {page_count} pages, exceeding the {settings.max_pdf_pages}-page limit.",
            )

        page_texts = [page.get_text("text") for page in doc]
        metadata_title = (doc.metadata or {}).get("title") or ""
    finally:
        doc.close()

    cleaned_text = clean_extracted_text("\n\n".join(page_texts))
    detected_lang = detect_language_en_hi(cleaned_text)

    if preferred_language and preferred_language in {"en", "hi"}:
        final_language = preferred_language
    elif preferred_language and preferred_language != "auto":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Language must be 'auto', 'en' (English), or 'hi' (Hindi).",
        )
    else:
        final_language = detected_lang

    chunks = split_into_tts_chunks(cleaned_text)
    clean_title = metadata_title.strip() or filename.rsplit(".", 1)[0][:120]

    return ExtractedBook(
        title=clean_title,
        page_count=page_count,
        detected_language=final_language,
        full_text=cleaned_text,
        chunks=chunks,
        character_count=len(cleaned_text),
    )