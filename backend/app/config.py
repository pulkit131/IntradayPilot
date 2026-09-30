import os
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def default_database_path() -> str:
    if os.getenv("VERCEL") == "1":
        return "/tmp/intradaypilot/trading.db"
    return "./data/trading.db"


class Settings(BaseSettings):
    database_path: str = Field(default_factory=default_database_path)
    frontend_origin: str = "http://localhost:5173"
    market_data_max_age_minutes: int = 20
    paper_capital_inr: float = 100_000
    paper_risk_percent: float = 0.5

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
