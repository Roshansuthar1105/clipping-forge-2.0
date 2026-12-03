from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _recommended_workers() -> int:
    """Cap worker count based on CPU cores to prevent FFmpeg thread contention."""
    cores = os.cpu_count() or 4
    if cores <= 4:
        return 2
    if cores <= 8:
        return 3
    return 4


class Settings(BaseSettings):
    """Application settings loaded from environment and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_host: str = "127.0.0.1"
    app_port: int = 8000
    redis_url: str = "redis://127.0.0.1:6379/0"
    sqlite_path: Path = Path("./data/clipforge.db")
    sources_dir: Path = Path("./sources")
    outputs_dir: Path = Path("./outputs")
    cookies_path: Path = Path("./cookies.txt")
    rq_worker_count: int = Field(default_factory=_recommended_workers, ge=1, le=8)
    ffmpeg_max_workers: int = Field(default_factory=_recommended_workers, ge=1, le=8)

    groq_api_key: str = ""
    groq_whisper_model: str = "whisper-large-v3-turbo"
    groq_llm_model: str = "openai/gpt-oss-120b"

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/accounts/youtube/callback"
    youtube_refresh_token: str = ""

    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_api_version: str = "v22.0"
    meta_page_access_token: str = ""
    facebook_page_id: str = ""
    instagram_account_id: str = ""

    @property
    def effective_ffmpeg_workers(self) -> int:
        return min(self.ffmpeg_max_workers, _recommended_workers())

    def ensure_directories(self) -> None:
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        self.sources_dir.mkdir(parents=True, exist_ok=True)
        self.outputs_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def load_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
