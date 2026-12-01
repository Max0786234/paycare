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

    # LLM provider: any OpenAI-compatible chat-completions API (Groq, Hugging Face router, …)
    llm_provider: str = "groq"
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_api_key: str = ""
    # legacy Hugging Face settings (used when LLM_API_KEY is empty)
    hf_token: str = ""
    hf_base_url: str = "https://router.huggingface.co/v1"
    extract_text_model: str = ""
    extract_vision_model: str = ""

    @property
    def llm_key(self) -> str:
        return self.llm_api_key or self.hf_token

    @property
    def llm_url(self) -> str:
        return self.llm_base_url if self.llm_api_key else self.hf_base_url

    @property
    def llm_provider_name(self) -> str:
        return self.llm_provider if self.llm_api_key else "huggingface"

    # Worker (used from Phase 5)
    worker_enabled: bool = True
    job_lease_seconds: int = 60
    job_heartbeat_seconds: int = 10
    job_reaper_interval_seconds: int = 30
    job_max_attempts: int = 3


@lru_cache
def get_settings() -> Settings:
    return Settings()
