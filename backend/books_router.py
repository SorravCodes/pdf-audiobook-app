from fastapi import APIRouter, Depends, File, Form, UploadFile
from backend.models import User
from backend.pdf_service import extract_pdf_content
from backend.schemas import BookExtractionResponse
from backend.security import get_current_user

router = APIRouter(prefix="/books", tags=["Books & PDF Extraction"])


@router.post("/extract-preview", response_model=BookExtractionResponse)
async def extract_book_preview(
    file: UploadFile = File(...),
    language: str = Form(default="auto"),
    current_user: User = Depends(get_current_user),
):
    file_bytes = await file.read()
    extracted = extract_pdf_content(
        file_bytes=file_bytes,
        filename=file.filename or "untitled.pdf",
        preferred_language=language.lower().strip(),
    )
    return BookExtractionResponse(
        title=extracted.title,
        page_count=extracted.page_count,
        language=extracted.detected_language,
        character_count=extracted.character_count,
        total_chunks=len(extracted.chunks),
        preview_text=extracted.full_text[:500],
    )