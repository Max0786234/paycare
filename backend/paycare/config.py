from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = "postgresql+psycopg://paycare:paycare@localhost:5433/paycare"
    test_database_url: str = "postgresql+psycopg://paycare:paycare@localhost:5433/paycare_test"

    # Hugging Face Inference Providers (used from Phase 4)
    hf_token: str = ""
    hf_base_url: str = "https://router.huggingface.co/v1"
    extract_text_model: str = ""
    extract_vision_model: str = ""

    # Worker (used from Phase 5)
    worker_enabled: bool = True
    job_lease_seconds: int = 60
    job_heartbeat_seconds: int = 10
    job_reaper_interval_seconds: int = 30
    job_max_attempts: int = 3


@lru_cache
def get_settings() -> Settings:
    return Settings()
