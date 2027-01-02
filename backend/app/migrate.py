"""Apply SQL migrations from db/migrations in filename order, once each."""

from pathlib import Path

import psycopg

from .config import PROJECT_ROOT

MIGRATIONS_DIR = PROJECT_ROOT / "db" / "migrations"


def migration_files(directory: Path = MIGRATIONS_DIR) -> list[Path]:
    files = sorted(p for p in directory.glob("*.sql") if p.name[:4].isdigit())
    prefixes = [p.name[:4] for p in files]
    if len(prefixes) != len(set(prefixes)):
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
