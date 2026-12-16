from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Runtime configuration, read from the environment or the project-root .env file."""

    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    database_url: str = ""
    app_env: str = "local"
    cors_origins: str = "http://localhost:5173"
    mirrant_export_dir: str = "../mirrant_exports"
    # "export": the imported Mirrant export files are the dataset, so "now" is the last reading in them.
    # "live": an IOsense API feed keeps the data current, so "now" is the wall clock.
    data_mode: str = "export"
    # Alert rules are checked this often in the background; 0 turns the background check off.
    alert_interval_minutes: int = 5
    # Hour (IST, 0-23) to save the daily Operations report in the report history; -1 turns it off.
    daily_report_hour: int = -1
    # AI agents (Gemini). The key stays in .env / the server environment and is never sent to the browser.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    # E-mail for password reset links (SMTP; e.g. smtp.gmail.com, 587, a Gmail app password)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""            # e.g. "WaterGrid 360 <alerts@example.com>"
    app_url: str = "http://localhost:5173"   # where the reset link points
    # Connections each API process keeps to Postgres. The Supabase session pooler allows 15 in total.
    db_pool_max: int = 6

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def database_configured(self) -> bool:
        return bool(self.database_url.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()