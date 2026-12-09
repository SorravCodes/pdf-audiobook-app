import fitz  # PyMuPDF
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from backend.database import Base, get_db
from backend.main import app
from backend.pdf_service import detect_language_en_hi, split_into_tts_chunks

TEST_ENGINE = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=TEST_ENGINE)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def setup_test_db():
    Base.metadata.create_all(bind=TEST_ENGINE)
    app.dependency_overrides[get_db] = override_get_db
    yield
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=TEST_ENGINE)


client = TestClient(app)


def _create_sample_pdf(text: str, pages: int = 1) -> bytes:
    doc = fitz.open()
    for _ in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), text)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def _get_auth_headers() -> dict[str, str]:
    res = client.post(
        "/auth/register",
        json={"email": "bookuser@example.com", "full_name": "Kavita Rao", "password": "Password123"},
    )
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_extract_english_pdf():
    headers = _get_auth_headers()
    pdf_bytes = _create_sample_pdf("Chapter One. Welcome to the open source audiobook generator.")

    res = client.post(
        "/books/extract-preview",
        headers=headers,
        files={"file": ("story.pdf", pdf_bytes, "application/pdf")},
        data={"language": "auto"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["language"] == "en"
    assert body["page_count"] == 1
    assert body["total_chunks"] >= 1
    assert "Welcome to the open source" in body["preview_text"]


def test_hindi_language_detection_and_sentence_chunking():
    hindi_sample = "नमस्ते भारत। यह एक हिंदी ऑडियोबुक परीक्षण है। किताब पढ़ना बहुत अच्छा है।"
    assert detect_language_en_hi(hindi_sample) == "hi"

    chunks = split_into_tts_chunks(hindi_sample, max_chars=45)
    assert len(chunks) >= 2
    assert all(len(c) <= 45 for c in chunks)


def test_reject_non_pdf_magic_bytes():
    headers = _get_auth_headers()
    fake_pdf = b"MZ_THIS_IS_NOT_A_REAL_PDF_FILE"

    res = client.post(
        "/books/extract-preview",
        headers=headers,
        files={"file": ("malware.pdf", fake_pdf, "application/pdf")},
    )
    assert res.status_code == 400
    assert "genuine PDF" in res.json()["detail"]


def test_reject_unauthenticated_upload():
    pdf_bytes = _create_sample_pdf("Secret book text.")
    res = client.post(
        "/books/extract-preview",
        files={"file": ("secret.pdf", pdf_bytes, "application/pdf")},
    )
    assert res.status_code == 401