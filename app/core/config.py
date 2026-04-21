from functools import lru_cache
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    APP_ENV: str = "development"
    SECRET_KEY: str = "change-me-in-production"
    DEBUG: bool = False
    ALLOWED_ORIGINS: List[str] = ["http://localhost:3000", "http://localhost:5500"]

    # PostgreSQL
    DATABASE_URL: str = "postgresql+asyncpg://vi:vi@localhost:5432/vi_db"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"

    # Elasticsearch
    ES_URL: str = "http://localhost:9200"
    ES_DEALS_INDEX: str = "vi_deals"

    # JWT
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    LEAD_ACCESS_TOKEN_EXPIRE_MINUTES: int = 60   # how long trial window lasts

    # LLM
    ANTHROPIC_API_KEY: str = ""
    OPENAI_API_KEY: str = ""
    LLM_PROVIDER: str = "anthropic"              # anthropic | openai

    # Rate limits (requests / minute)
    RATE_LIMIT_ANON: int = 30
    RATE_LIMIT_AUTH: int = 300

    # CRM
    HUBSPOT_API_KEY: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

# ── Tiered access ceiling ─────────────────────────────────────────────────────
# How many results each tier sees and what fields are visible.
# Driven by the lead score from the chatbot.
TIER_CONFIG = {
    "full":    {"max_results": 100, "show_name": True,  "show_amount": True},   # paid subscriber
    "trial":   {"max_results": 20,  "show_name": True,  "show_amount": True},   # high-score lead
    "preview": {"max_results": 10,  "show_name": True,  "show_amount": False},  # medium-score lead
    "blocked": {"max_results": 5,   "show_name": False, "show_amount": False},  # low-score / anon
}
