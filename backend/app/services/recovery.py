"""Backups and restore verification (item 186).

`create_backup` only READS production (a snapshot-consistent pg_dump plus row counts). `verify_restore` never connects to
production: it restores the dump into the separate RESTORE_TEST_DATABASE_URL database and compares row counts with the
counts recorded when the dump was taken. Both write a JSON manifest that the monitoring dashboard reads.
"""

import hashlib
import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from .monitoring import _resolve, redact

IMPORTANT_TABLES = ["site", "device", "tag", "observation", "import_batch", "evidence", "alert", "incident", "app_user"]
PG_ENV = {"host": "PGHOST", "port": "PGPORT", "user": "PGUSER", "password": "PGPASSWORD", "dbname": "PGDATABASE", "sslmode": "PGSSLMODE"}


APP_NAME = "watergrid-backup"  # shows in pg_stat_activity, so backup sessions can be told apart from the API's
BUSY = ("emaxconn", "max clients reached", "too many clients", "too many connections", "remaining connection slots")
HINT = (" The connection limit was reached: stop the API or lower DB_POOL_MAX while the backup runs, "
        "or set BACKUP_DATABASE_URL to the direct connection (db.<ref>.supabase.co:5432).")


def _busy(text: str) -> bool:
    return any(b in text.lower() for b in BUSY)


class RestoreRefused(Exception):
    """A safety check stopped the restore before anything was changed."""


def _env(url: str) -> dict:
    """Pass credentials to pg_dump / pg_restore by environment, so they never appear in the process list."""
    env = dict(os.environ)
    env.update({PG_ENV[k]: str(v) for k, v in conninfo_to_dict(url).items() if k in PG_ENV})
    env.update(PGAPPNAME=APP_NAME, PGCONNECT_TIMEOUT="15")
    return env


def same_database(a: str, b: str) -> bool:
    def key(url):
        d = conninfo_to_dict(url)
        return ((d.get("host") or "localhost").lower(), str(d.get("port") or 5432), d.get("dbname") or d.get("user") or "")
    return key(a) == key(b)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _write(folder: Path, name: str, data: dict) -> None:
    tmp = folder / f".{name}.tmp"
    tmp.write_text(json.dumps(data, indent=2, default=str))
    tmp.replace(folder / name)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def count_tables(conn, tables=IMPORTANT_TABLES) -> dict[str, int]:
    out = {}
    for t in tables:
        if conn.execute("select to_regclass(%s) is not null as e", (f"wg.{t}",)).fetchone()["e"]:
            out[t] = conn.execute(sql.SQL("select count(*) as n from wg.{}").format(sql.Identifier(t))).fetchone()["n"]
    return out


def create_backup(settings, runner=subprocess.run, sleep=time.sleep) -> dict:
    folder = _resolve(settings.backup_dir, Path(__file__).resolve().parents[2])
    folder.mkdir(parents=True, exist_ok=True)
    start = _now()
    stamp = start.strftime("%Y%m%dT%H%M%S%fZ")
    dump = folder / f"backup-{stamp}.dump"
    m = {"kind": "backup", "status": "failed", "started_at": start.isoformat(), "file": dump.name, "error": None}
    url = getattr(settings, "backup_url", None) or settings.database_url
    tries = max(1, getattr(settings, "backup_connect_retries", 1))
    try:
        for attempt in range(1, tries + 1):
            try:
                _dump(url, dump, m, runner)
                break
            except Exception as exc:
                dump.unlink(missing_ok=True)
                if attempt < tries and _busy(str(exc)):  # every connection from this attempt is already closed
                    sleep(getattr(settings, "backup_retry_wait_seconds", 0))
                    continue
                if _busy(str(exc)):
                    exc = RuntimeError(f"{exc}{HINT}")
                raise exc
        m.update(status="ok", size_bytes=dump.stat().st_size, sha256=_sha256(dump))
    except Exception as exc:  # recorded in the manifest so the dashboard shows it
        m["error"] = redact(f"{type(exc).__name__}: {exc}", 600) or type(exc).__name__
        dump.unlink(missing_ok=True)
    m["finished_at"] = _now().isoformat()
    _write(folder, f"backup-{stamp}.json", m)
    return m


def _dump(url: str, dump: Path, m: dict, runner) -> None:
    """One backup attempt. At most two sessions are open: the snapshot holder and pg_dump. Both are closed on return."""
    with psycopg.connect(url, row_factory=dict_row, prepare_threshold=None, application_name=APP_NAME, connect_timeout=15) as snap:
        snap.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        snap.read_only = True
        snapshot = snap.execute("select pg_export_snapshot() as s").fetchone()["s"]
        m["counts"] = count_tables(snap)
        m["extensions"] = snap.execute(
            "select e.extname as name, n.nspname as schema from pg_extension e join pg_namespace n on n.oid = e.extnamespace "
            "where e.extname <> 'plpgsql'").fetchall()
        done = runner(["pg_dump", "-Fc", "--no-owner", "--no-privileges", "--schema=wg", f"--snapshot={snapshot}", "-f", str(dump)],
                      env=_env(url), capture_output=True, text=True, timeout=3600)
    if done.returncode != 0:
        raise RuntimeError(done.stderr or "pg_dump failed")


def _latest_ok_manifest(folder: Path) -> Path | None:
    for f in sorted(folder.glob("backup-*.json"), reverse=True):
        try:
            if json.loads(f.read_text()).get("status") == "ok":
                return f
        except (OSError, ValueError):
            continue
    return None


def verify_restore(settings, manifest_path: Path | None = None, replace_staging: bool = False, runner=subprocess.run) -> dict:
    folder = _resolve(settings.backup_dir, Path(__file__).resolve().parents[2])
    folder.mkdir(parents=True, exist_ok=True)
    start = _now()
    stamp = start.strftime("%Y%m%dT%H%M%S%fZ")
    r = {"kind": "restore_verify", "status": "failed", "started_at": start.isoformat(), "backup_file": None, "tables": [], "error": None}
    try:
        manifest_path = manifest_path or _latest_ok_manifest(folder)
        if manifest_path is None:
            raise RestoreRefused("There is no successful backup to verify")
        backup = json.loads(manifest_path.read_text())
        r["backup_file"] = backup.get("file")
        staging = settings.restore_test_database_url.strip()
        if not staging:
            raise RestoreRefused("RESTORE_TEST_DATABASE_URL is not set; point it at a separate staging database")
        if settings.database_url and same_database(staging, settings.database_url):
            raise RestoreRefused("The staging database is the production database. Nothing was restored")
        dump = manifest_path.parent / backup["file"]
        if backup.get("status") != "ok" or not dump.is_file():
            raise RestoreRefused("The backup file is missing or the backup did not succeed")
        if _sha256(dump) != backup.get("sha256"):
            raise RestoreRefused("The backup file does not match its recorded checksum; it may be corrupted")
        with psycopg.connect(staging, row_factory=dict_row, autocommit=True, prepare_threshold=None) as conn:
            if not replace_staging and conn.execute("select count(*) as n from pg_tables where schemaname = 'wg'").fetchone()["n"]:
                raise RestoreRefused("The staging database already has WaterGrid tables. Use --replace-staging to overwrite staging")
            if replace_staging:  # staging only: the production check above has already passed
                conn.execute("drop schema if exists wg cascade")
            for ext in backup.get("extensions", []):
                conn.execute(sql.SQL("create schema if not exists {}").format(sql.Identifier(ext["schema"])))
                conn.execute(sql.SQL("create extension if not exists {} schema {}").format(sql.Identifier(ext["name"]), sql.Identifier(ext["schema"])))
        cmd = ["pg_restore", "--no-owner", "--no-privileges", "--exit-on-error", "-d", conninfo_to_dict(staging)["dbname"]]
        done = runner([*cmd, str(dump)], env=_env(staging), capture_output=True, text=True, timeout=3600)
        if done.returncode != 0:
            raise RuntimeError(done.stderr or "pg_restore failed")
        with psycopg.connect(staging, row_factory=dict_row, prepare_threshold=None) as conn:
            restored = count_tables(conn)
        for table, source in backup.get("counts", {}).items():
            got = restored.get(table)
            r["tables"].append({"table": table, "source": source, "restored": got, "match": got == source})
        r["status"] = "ok" if r["tables"] and all(t["match"] for t in r["tables"]) else "mismatch"
    except Exception as exc:
        r["error"] = redact(str(exc) if isinstance(exc, RestoreRefused) else f"{type(exc).__name__}: {exc}")
    r["finished_at"] = _now().isoformat()
    _write(folder, f"verify-{stamp}.json", r)
    return r
