from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    PROJECT_NAME: str = "MarketMind AI"
    VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"
    API_V1_PREFIX: str = "/api/v1"

    DATABASE_URL: str = "postgresql+psycopg://marketmind:marketmind@localhost:5432/marketmind"

    # Comma-separated list, e.g. "http://localhost:5173,https://app.marketmind.ai"
    BACKEND_CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174"

    # Module 3 optional LLM. Leave LLM_PROVIDER empty to answer from the rules engine only.
    # anthropic: needs LLM_API_KEY. openai: any OpenAI-compatible API or a local model server
    # (e.g. LLM_BASE_URL=http://localhost:11434/v1 for Ollama); needs LLM_MODEL.
    LLM_PROVIDER: str = ""
    LLM_API_KEY: str = ""
    LLM_MODEL: str = ""
    LLM_BASE_URL: str = ""
    LLM_TIMEOUT_SECONDS: float = 20.0

    # Dataset upload limits (30 GiB = 30720 MiB).
    # MAX_UPLOAD_RECORDS=0 disables the fixed row-count cap in favor of resource-aware safeguards.
    MAX_UPLOAD_MB: int = 30720
    UPLOAD_CHUNK_SIZE_MB: int = 16
    MAX_UPLOAD_RECORDS: int = 0
    MAX_INLINE_RESPONSE_RECORDS: int = 25_000

    # Persistent storage & disk-backed out-of-core processing settings.
    STORAGE_DIR: str = "./storage"
    TEMP_DIR: str = ""
    STORAGE_QUOTA_GB: float = 100.0
    MIN_FREE_DISK_MB: int = 1024
    UPLOAD_TTL_HOURS: int = 24

    # Concurrency, memory & timeout safeguards.
    MAX_CONCURRENT_JOBS: int = 2
    PROCESSING_MEMORY_LIMIT_MB: int = 2048
    PROCESSING_THREADS: int = 4
    REQUEST_TIMEOUT_SECONDS: int = 300
    DATASET_TOP_CAMPAIGNS_LIMIT: int = 500

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.BACKEND_CORS_ORIGINS.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() == "production"

    @property
    def max_upload_bytes(self) -> int:
        return max(1, int(self.MAX_UPLOAD_MB)) * 1024 * 1024

    @property
    def upload_chunk_bytes(self) -> int:
        mb = min(64, max(1, int(self.UPLOAD_CHUNK_SIZE_MB)))
        return mb * 1024 * 1024

    @property
    def storage_path(self) -> Path:
        return Path(self.STORAGE_DIR).resolve()

    @property
    def temp_path(self) -> Path:
        if self.TEMP_DIR and self.TEMP_DIR.strip():
            return Path(self.TEMP_DIR).resolve()
        return (self.storage_path / "tmp").resolve()

    @property
    def storage_quota_bytes(self) -> int:
        return int(max(1.0, float(self.STORAGE_QUOTA_GB)) * 1024 * 1024 * 1024)

    @property
    def min_free_disk_bytes(self) -> int:
        return max(0, int(self.MIN_FREE_DISK_MB)) * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
