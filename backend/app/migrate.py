"""Apply SQL migrations from db/migrations in filename order, once each."""

from pathlib import Path

import psycopg

from .config import PROJECT_ROOT

MIGRATIONS_DIR = PROJECT_ROOT / "db" / "migrations"

# Parallel branches reused these numbers, and the files have already run under these names, so they cannot be
# renamed. Any other shared number is still refused.
SHARED_NUMBERS = {
    "0096_sop_purpose.sql",
    "0096_spare_parts.sql",
    "0047_shared_crew.sql", "0047_source_risk.sql", "0048_main_corridor.sql", "0048_seasonal_assessment.sql",
    "0049_rising_main.sql", "0049_source_automation.sql", "0050_distribution_corridor.sql",
    "0050_location_verification.sql", "0051_asset_share.sql", "0051_pipeline_network.sql",
    "0100_evidence_security.sql", "0100_rsfp_inspections.sql", "0101_quality_continuous.sql", "0101_network_inspections.sql",
}


def migration_files(directory: Path = MIGRATIONS_DIR) -> list[Path]:
    files = sorted(p for p in directory.glob("*.sql") if p.name[:4].isdigit())
    prefixes = [p.name[:4] for p in files]
    if any(prefixes.count(p.name[:4]) > 1 and p.name not in SHARED_NUMBERS for p in files):
        raise ValueError(f"Duplicate migration number in {directory}")
    return files


def apply_migrations(database_url: str, directory: Path = MIGRATIONS_DIR) -> list[str]:
    applied: list[str] = []
    with psycopg.connect(database_url, prepare_threshold=None) as conn:
        conn.execute("create schema if not exists wg")
        conn.execute(
            "create table if not exists wg.schema_migrations ("
            " name text primary key, applied_at timestamptz not null default now())"
        )
        conn.commit()
        done = {r[0] for r in conn.execute("select name from wg.schema_migrations")}
        for path in migration_files(directory):
            if path.name in done:
                continue
            with conn.transaction():
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute("insert into wg.schema_migrations(name) values (%s) on conflict do nothing", (path.name,))
            applied.append(path.name)
    return applied
