from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="INSIGHTAGENT_")

    db_path: Path = Field(default=Path("data/insightagent.duckdb"))
    semantic_path: Path = Field(default=Path("semantic_layer/semantic.yml"))
    row_limit: int = 200
    max_repair_attempts: int = 2
    llm_model: str = "MiniMax-M2.7"
    minimax_api_key: str | None = None
    minimax_base_url: str = "https://api.minimaxi.com/v1"
    minimax_timeout_seconds: int = 60
    use_llm_planner: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
