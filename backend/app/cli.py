"""Command line: python -m app.cli [migrate|seed|setup]"""

import argparse
import sys

import psycopg
from psycopg.rows import dict_row

from .config import get_settings
from .migrate import apply_migrations
from .services.registry_seed import seed_registry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    parser.add_argument("command", choices=["migrate", "seed", "setup"])
    args = parser.parse_args(argv)

    settings = get_settings()
    if not settings.database_configured:
        print("DATABASE_URL is not set. Copy .env.example to .env and add the Supabase connection string.")
        return 2

    if args.command in ("migrate", "setup"):
        applied = apply_migrations(settings.database_url)
        print(f"Migrations applied: {applied or 'none (already up to date)'}")
    if args.command in ("seed", "setup"):
        with psycopg.connect(settings.database_url, row_factory=dict_row, prepare_threshold=None) as conn:
            counts = seed_registry(conn)
        print(f"Registry seeded: {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
