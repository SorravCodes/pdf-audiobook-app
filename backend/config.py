from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Open-Source PDF Audiobook API"
    app_version: str = "0.1.0"
    environment: str = "development"
    allowed_origins: str = "http://localhost:3000,http://127.0.0.1:5500"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()