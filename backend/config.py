import secrets
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Open-Source PDF Audiobook API"
    app_version: str = "0.3.0"
    environment: str = "development"
    allowed_origins: str = "http://localhost:3000,http://127.0.0.1:5500"

    # Database (defaults to local SQLite; overridden by PostgreSQL URL in production)
    database_url: str = "sqlite:///./audiobook.db"

    # Security & JWT configuration
    jwt_secret_key: str = secrets.token_urlsafe(32)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    cookie_secure: bool = False  # Set to True in production over HTTPS

    # PDF Processing Limits (protects free-tier container memory)
    max_pdf_size_mb: int = 10
    max_pdf_pages: int = 50
    tts_chunk_char_limit: int = 600

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()