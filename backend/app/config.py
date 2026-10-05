from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    supabase_url: str = "https://mbwpxfkptabaclirgesh.supabase.co"
    supabase_anon_key: str = "sb_publishable_zg62DK-mzzb4l3BqHNJlDQ_VNsqucXu"
    frontend_origin: str = "http://localhost:5173"
    market_data_max_age_minutes: int = 20
    paper_capital_inr: float = 100_000
    paper_risk_percent: float = 0.5

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
