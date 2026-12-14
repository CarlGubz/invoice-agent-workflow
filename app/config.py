"""Settings from environment variables or .env."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # "azure" = Azure OpenAI / Microsoft Foundry, "openai", or "fake" (rule-based, offline)
    llm_provider: Literal["azure", "openai", "fake"] = "fake"
    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = ""
    azure_openai_api_version: str = "2024-10-21"
    openai_api_key: str = ""
    chat_model: str = "gpt-4o-mini"

    # Storage
    erp_db_path: str = "data/erp.db"  # demo ERP (SQLite)
    checkpoint_db_path: str = "data/checkpoints.db"  # LangGraph state, survives restarts

    # Business rules
    auto_approve_limit_php: float = 50_000.0
    vat_rate: float = 0.12
    amount_tolerance: float = 1.0  # PHP rounding tolerance


@lru_cache
def get_settings() -> Settings:
    return Settings()
