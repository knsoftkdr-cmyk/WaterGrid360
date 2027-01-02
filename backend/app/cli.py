"""Command line: python -m app.cli [migrate|seed|setup|import [DIR]|import-live DIR [--dry-run]|quality|retention|reconcile|sample [--clear]|alerts
                                  |adduser USERNAME --name "Full Name" --role admin|passwd USERNAME]"""

import argparse
import getpass
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from .config import PROJECT_ROOT, get_settings
from .migrate import apply_migrations
from .services.importer import import_directory
from .services.quality import QualityEngine
from .services.reconcile import reconcile
from .services.registry_seed import seed_registry
from .services.sample_data import clear_sample, load_sample


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    parser.add_argument("command", choices=["migrate", "seed", "setup", "import", "import-live", "quality", "retention", "reconcile", "sample", "adduser", "passwd", "alerts", "backup", "verify-restore", "monitor", "connections", "maintenance", "sla", "complaints"])
    parser.add_argument("path", nargs="?", help="export folder for 'import' (default: MIRRANT_EXPORT_DIR)")
    parser.add_argument("--replace-staging", action="store_true", help="verify-restore: overwrite the STAGING database")
    parser.add_argument("--dry-run", action="store_true", help="import-live: check every file, change nothing")
    parser.add_argument("--clear", action="store_true", help="sample: remove all sample data")
    parser.add_argument("--name", help="adduser: full name")
    parser.add_argument("--role", default="admin", help="adduser: viewer, operator, engineer, supervisor, ops_manager, dtu_officer or admin")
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
    if args.command == "import":
        root = Path(args.path or settings.mirrant_export_dir)
        if not root.is_absolute():
            root = (PROJECT_ROOT / "backend" / root).resolve()
        with psycopg.connect(
            settings.database_url, row_factory=dict_row, prepare_threshold=None, autocommit=True
        ) as conn:
            results = import_directory(
                conn, root, log=lambda r: print(f"{r['status'][:60]:60} {r['rows_loaded']:>8} {r['file']}", flush=True)
            )
        done = [r for r in results if r["status"] == "done"]
        print(
            f"\nFiles: {len(results)}  imported: {len(done)}  "
            f"skipped: {sum(r['status'].startswith('skipped') for r in results)}  "
            f"rows read: {sum(r['rows_read'] for r in done):,}  rows stored: {sum(r['rows_loaded'] for r in done):,}"
        )
    if args.command == "import-live":
        from .services.live_import import import_manifest

        if not args.path:
            print("Give the export folder that holds manifest.json")
            return 2
        with psycopg.connect(settings.database_url, row_factory=dict_row, prepare_threshold=None, autocommit=True) as conn:
            res = import_manifest(conn, Path(args.path), args.dry_run, log=lambda r: print(
                f"{r['status']:18} {r['device']:14} {r['tag']:22} read {r['read']:>6} stored {r['stored']:>6} "
                f"flagged {r['flagged']:>6}{'  REPLACES OLD READINGS' if r['replaced_all'] else ''}", flush=True))
        failed = [r for r in res if r["status"].startswith("failed")]
        print(f"\nFiles: {len(res)}  stored: {sum(r['stored'] for r in res):,}  flagged: {sum(r['flagged'] for r in res):,}  failed: {len(failed)}")
        return 1 if failed else 0
    if args.command == "quality":
        with psycopg.connect(
            settings.database_url, row_factory=dict_row, prepare_threshold=None, autocommit=True
        ) as conn:
            print(QualityEngine(conn).run())
    if args.command == "complaints":
        from .services.complaints import housekeeping

        with psycopg.connect(settings.database_url, row_factory=dict_row, prepare_threshold=None,
                             autocommit=True) as conn:
            print(housekeeping(conn))
    if args.command == "sla":
        from .services.sla import SlaRepo

        with psycopg.connect(settings.database_url, row_factory=dict_row, prepare_threshold=None,
                             autocommit=True) as conn:
            print(SlaRepo(conn).run())
    if args.command == "maintenance":
        from .services.maintenance import run_due, send_emails

        with psycopg.connect(settings.database_url, row_factory=dict_row, prepare_threshold=None,
                             autocommit=True) as conn:
            print({**run_due(conn), "emails": send_emails(conn)})
    if args.command == "alerts":
        from .services.alerts import AlertEngine

        with psycopg.connect(settings.database_url, row_factory=dict_row, prepare_threshold=None) as conn:
            print(AlertEngine(conn, settings.data_mode).run())
    if args.command == "reconcile":
        root = Path(args.path or settings.mirrant_export_dir)
        if not root.is_absolute():
            root = (PROJECT_ROOT / "backend" / root).resolve()
        with psycopg.connect(
            settings.database_url, row_factory=dict_row, prepare_threshold=None, autocommit=True
        ) as conn:
            report = reconcile(conn, root)
        print({k: report[k] for k in ("files", "rows_checked", "mismatches", "passed")})
        for p in report["problems"][:40]:
            print("  ", p)
    if args.command == "backup":
        from .services.recovery import create_backup

        m = create_backup(settings)
        print(f"Backup {m['status']}: {m['file']} ({m.get('size_bytes', 0):,} bytes)" + (f" - {m['error']}" if m["error"] else ""))
        return 0 if m["status"] == "ok" else 1
    if args.command == "verify-restore":
        from .services.recovery import verify_restore

        r = verify_restore(settings, Path(args.path) if args.path else None, args.replace_staging)
        for t in r["tables"]:
            print(f"{'match' if t['match'] else 'MISMATCH':9} {t['table']:14} source={t['source']:>10} restored={t['restored']}")
        print(f"Restore verification {r['status']}" + (f": {r['error']}" if r["error"] else ""))
        return 0 if r["status"] == "ok" else 1
    if args.command == "connections":  # read-only: who is holding database connections (uses the backup/direct URL)
        with psycopg.connect(settings.backup_url, row_factory=dict_row, prepare_threshold=None, application_name="watergrid-diagnostic") as conn:
            rows = conn.execute("select coalesce(nullif(application_name, ''), '(none)') as app, usename, state, count(*) as n "
                                "from pg_stat_activity where datname = current_database() and pid <> pg_backend_pid() "
                                "group by 1, 2, 3 order by n desc").fetchall()
            limit = conn.execute("select current_setting('max_connections') as m").fetchone()["m"]
        print(f"Sessions on this database (server max_connections={limit}):")
        for r in rows:
            print(f"{r['n']:>4}  {r['app'][:34]:34} {r['usename']:22} {r['state']}")
        return 0
    if args.command == "monitor":
        from .services.monitoring import collect

        with psycopg.connect(settings.database_url, row_factory=dict_row, prepare_threshold=None) as conn:
            report = collect(conn, settings)
        for f in report["findings"] or [{"severity": "ok", "area": "all", "message": "No warnings"}]:
            print(f"{f['severity'].upper():9} {f['area']:11} {f['message']}")
        return {"ok": 0, "warning": 1, "critical": 2}[report["overall"]]
    if args.command == "retention":
        with psycopg.connect(settings.database_url, row_factory=dict_row, prepare_threshold=None) as conn:
            rows = conn.execute("select * from wg.apply_retention(true) as p").fetchall()
        print(f"Partitions past retention (dry run): {[r['p'] for r in rows] or 'none'}")
    if args.command == "sample":
        with psycopg.connect(
            settings.database_url, row_factory=dict_row, prepare_threshold=None, autocommit=True
        ) as conn:
            print(clear_sample(conn) if args.clear else load_sample(conn))
    if args.command in ("adduser", "passwd"):
        return _user_command(settings.database_url, args)
    return 0


def _ask_password() -> str:
    """The person types the password; it is never passed on the command line or printed."""
    first = getpass.getpass("New password: ")
    if first != getpass.getpass("Repeat password: "):
        raise SystemExit("Passwords do not match")
    return first


def _user_command(url: str, args) -> int:
    from .services.auth import AuthError, AuthRepo, hash_password, password_problem

    if not args.path:
        print("Give the username, e.g. python -m app.cli adduser raja --name \"Raja Shekar\" --role admin")
        return 2
    password = _ask_password()
    if problem := password_problem(password):
        print(problem)
        return 2
    with psycopg.connect(url, row_factory=dict_row, prepare_threshold=None) as conn:
        repo = AuthRepo(conn)
        if args.command == "adduser":
            try:
                user = repo.create_user(username=args.path, full_name=args.name or args.path, role=args.role,
                                        password=password, actor="cli", must_change=False)
            except AuthError as exc:
                print(exc)
                return 2
            print(f"Created {user['username']} ({args.role})")
        else:
            with conn.transaction():
                row = conn.execute(
                    "update wg.app_user set password_hash = %s, must_change_password = false, failed_logins = 0, "
                    "locked_until = null, updated_at = now() where lower(username) = lower(%s) returning id::text",
                    (hash_password(password), args.path)).fetchone()
                if row is None:
                    print(f"No user '{args.path}'")
                    return 2
                conn.execute("update wg.app_session set revoked_at = now() where user_id = %s and revoked_at is null",
                             (row["id"],))
                repo.audit("cli", "password_reset", row["id"])
            print(f"Password changed for {args.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
