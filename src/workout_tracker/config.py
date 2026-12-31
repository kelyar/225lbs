from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    aws_region: str = "us-east-1"
    aws_profile: str = ""
    extraction_provider: Literal["ocr", "bedrock", "mock"] = "ocr"
    tesseract_cmd: str = "tesseract"
    ocr_lang: str = "eng"
    vision_model_id: str = "amazon.nova-lite-v1:0"
    chat_model_id: str = ""
    chat_guard_model_id: str = ""
    chat_topic_guard_enabled: bool = True
    embed_model_id: str = "amazon.titan-embed-text-v2:0"
    database_url: str = "sqlite:///./workouts.db"
    s3_bucket: str = ""
    mock_bedrock: bool = False
    max_upload_bytes: int = 10 * 1024 * 1024
    chat_max_history_messages: int = 20
    csrf_secret_key: str = ""
    cors_origins: list[str] = []


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()


settings = get_settings()
