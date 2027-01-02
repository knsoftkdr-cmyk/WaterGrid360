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
    sla_interval_minutes: int = 5            # SLA warnings and escalations; 0 = off
    maintenance_interval_minutes: int = 15   # due work orders and notifications; 0 = off
    source_interval_minutes: int = 60       # seasonal scheduling, sensor readings, risk results; 0 = off
    quality_interval_minutes: int = 30       # data quality checks, run only when new data has arrived; 0 = off
    # Antivirus for uploaded files: address of a ClamAV server (clamd). Empty = only the built-in file checks run.
    clamav_host: str = ""
    clamav_port: int = 3310
    # Hour (IST, 0-23) to save the daily Operations report in the report history; -1 turns it off.
    daily_report_hour: int = -1
    # AI agents (Gemini). The key stays in .env / the server environment and is never sent to the browser.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    # Task 50: a second model checks Ask WaterGrid answers. Empty = off. Uses one extra call per question.
    gemini_verify_model: str = ""
    # E-mail for password reset links (SMTP; e.g. smtp.gmail.com, 587, a Gmail app password)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""            # e.g. "WaterGrid 360 <alerts@example.com>"
    app_url: str = "http://localhost:5173"   # where the reset link points
    # Connections each API process keeps to Postgres. The Supabase session pooler allows 15 in total.
    db_pool_max: int = 6
    # WTP report R025: a raw-vs-treated difference up to this share of the raw volume is treated as meter tolerance.
    # Engineering must approve the value for this plant; 5 is a provisional default.
    wtp_meter_tolerance_pct: float = 5.0
    # ---- citizen complaint portal (WG-033)
    # Fernet key(s) that encrypt citizens' names and mobile numbers. Generate one with
    # `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. To rotate, put the new key
    # first and keep the old ones after it. Without a key the public portal is switched off.
    complaint_data_key: str = ""
    public_tenant: str = ""                   # tenant code that receives complaints; blank = the only tenant
    complaint_retention_days: int = 365       # personal data is removed this long after a complaint is closed; 0 = keep
    trusted_proxy_hops: int = 1               # proxies in front of the API that add X-Forwarded-For (Render = 1)
    sms_provider: str = ""                    # "" = off, "twilio", or "log" (development only: codes go to the server log)
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from: str = ""                     # your Twilio number or sender id
    # Each signed-in request sees only its user's tenant (row-level security, migration 0023). Off only for local test databases.
    tenant_isolation: bool = True

    # ---- monitoring and recovery (item 186). Every threshold can be changed in .env.
    backup_dir: str = "../backups"                # where `app.cli backup` writes dumps and manifests
    # Backups (`pg_dump`) should use Supabase's DIRECT connection (db.<ref>.supabase.co:5432) so they do not take one of the
    # shared pooler's 15 session slots. Needs IPv6 or the IPv4 add-on; otherwise leave empty to use DATABASE_URL.
    # Never use the transaction pooler (port 6543): pg_dump needs a real session.
    backup_database_url: str = ""
    backup_connect_retries: int = 5               # wait and retry when the server reports "max clients reached"
    backup_retry_wait_seconds: int = 20
    backup_max_age_hours: int = 26                # a daily backup older than this is "outdated"
    restore_verify_max_age_days: int = 30
    restore_test_database_url: str = ""           # a SEPARATE staging database; never the production URL
    db_storage_limit_mb: int = 0                  # your Supabase plan's database quota; 0 = not configured
    storage_warn_pct: int = 80
    storage_crit_pct: int = 90
    partition_limit_mb: int = 1024                # warn when one monthly partition nears this size
    queue_lag_warn_minutes: int = 15
    queue_lag_crit_minutes: int = 60

    @property
    def backup_url(self) -> str:
        return self.backup_database_url.strip() or self.database_url

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def database_configured(self) -> bool:
        return bool(self.database_url.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()