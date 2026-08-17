from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class ModelProviderConfig(BaseModel):
    provider_name: str = Field(..., min_length=1)
    note: str | None = None
    website_url: str | None = None
    api_key: str = Field(..., min_length=1, repr=False)
    base_url: str = Field(..., min_length=1)
    model_name: str = Field(..., min_length=1)
    timeout_seconds: int = 60

    @field_validator("base_url")
    @classmethod
    def normalize_base_url(cls, value: str) -> str:
        normalized = value.strip().rstrip("/")
        if normalized.lower().startswith("https://api.minimax.com"):
            return "https://api.minimaxi.com" + normalized[len("https://api.minimax.com") :]
        if normalized.lower().startswith("http://api.minimax.com"):
            return "https://api.minimaxi.com" + normalized[len("http://api.minimax.com") :]
        return normalized
