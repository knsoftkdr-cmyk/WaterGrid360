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

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def database_configured(self) -> bool:
        return bool(self.database_url.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
