"""Service monitoring (item 186): database health, partitions, storage, queue lag, backups, restore checks.

Everything is measured from the live database, the disks and the backup manifests the backup command writes.
Nothing here modifies data. The evaluate_* functions are pure so thresholds can be tested without a database.
"""

import json
import re
import shutil
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

MB = 1024 * 1024
SEVERITY_RANK = {"ok": 0, "warning": 1, "critical": 2}
HEARTBEAT: dict[str, dict] = {}  # background loops record their runs here (per API process)


def redact(text: str | None, limit: int = 400) -> str | None:
    """Remove connection strings and passwords from text before it is stored or shown."""
    if not text:
        return text
    text = re.sub(r"\w+://\S+", "<url>", text)
    text = re.sub(r"(?i)(password|passwd|pwd|secret|token)\s*[=:]\s*\S+", r"\1=<hidden>", text)
    return text[:limit]


def record_run(job: str, ok: bool, error: str | None = None, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    beat = HEARTBEAT.setdefault(job, {"last_success": None, "last_failure": None, "error": None})
    if ok:
        beat["last_success"], beat["error"] = now, None
    else:
        beat["last_failure"], beat["error"] = now, redact(error)


def finding(area: str, severity: str, message: str) -> dict:
    return {"area": area, "severity": severity, "message": message}


def level(pct: float, warn: int, crit: int) -> str:
    return "critical" if pct >= crit else "warning" if pct >= warn else "ok"


# ---------------------------------------------------------------- partitions
def _bound_start(bound: str) -> date | None:
    m = re.search(r"FROM \('(\d{4}-\d{2}-\d{2})", bound or "")
    return date.fromisoformat(m.group(1)) if m else None


def evaluate_partitions(parts: list[dict], today: date, limit_mb: int, warn_pct: int, crit_pct: int,
                        past_retention: list[str]) -> tuple[list[dict], list[dict]]:
    """Add growth and status to each monthly partition and return (partitions, findings)."""
    out, found = [], []
    monthly = sorted((p for p in parts if p["start"]), key=lambda p: p["start"])
    prev = None
    for p in monthly:
        p["growth_pct"] = round((p["bytes"] - prev) / prev * 100, 1) if prev else None
        prev = p["bytes"] or prev
        pct = p["bytes"] / (limit_mb * MB) * 100 if limit_mb else 0
        p["limit_pct"] = round(pct, 1)
        p["status"] = level(pct, warn_pct, crit_pct)
        if p["status"] != "ok":
            found.append(finding("partitions", p["status"], f"Partition {p['name']} is at {pct:.0f}% of its {limit_mb} MB limit"))
        dead, live = p.get("dead_rows") or 0, p.get("live_rows") or 0
        if dead > 10000 and dead > live * 0.2:
            found.append(finding("partitions", "warning", f"Partition {p['name']} has {dead:,} dead rows; vacuum is behind"))
        out.append(p)
    for p in parts:
        if not p["start"]:  # the default partition: rows here mean no monthly partition covered their timestamp
            p["status"] = "critical" if p["rows"] else "ok"
            if p["rows"]:
                found.append(finding("partitions", "critical", f"{p['rows']:,} rows landed in the default partition; create the missing monthly partitions"))
            out.append(p)
    have = {p["start"] for p in monthly}
    first = today.replace(day=1)
    for i, name in enumerate(("this month", "next month")):
        m = (first.replace(day=15) + timedelta(days=31 * i)).replace(day=1)
        if m not in have:
            found.append(finding("partitions", "critical" if i == 0 else "warning", f"No partition exists for {name} ({m:%Y-%m})"))
    if past_retention:
        found.append(finding("partitions", "warning", f"{len(past_retention)} partition(s) are past the retention policy: {', '.join(past_retention[:3])}"))
    return out, found


# ---------------------------------------------------------------- storage
def usage(used: int, total: int | None, warn: int, crit: int, label: str) -> tuple[dict, list[dict]]:
    pct = round(used / total * 100, 1) if total else None
    status = level(pct, warn, crit) if pct is not None else "unknown"
    row = {"label": label, "used": used, "total": total, "available": max(total - used, 0) if total else None,
           "used_pct": pct, "status": status}
    found = [finding("storage", status, f"{label} is {pct:.0f}% full")] if status in ("warning", "critical") else []
    return row, found


def disk(label: str, path: Path, warn: int, crit: int) -> tuple[dict | None, list[dict]]:
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        d = shutil.disk_usage(probe)
    except OSError:
        return None, []
    return usage(d.used, d.total, warn, crit, label)


# ---------------------------------------------------------------- queue lag
def evaluate_queue(running: list[dict], failed_24h: list[dict], now: datetime, warn_min: int, crit_min: int,
                   alert_loop: dict, alert_interval_min: int) -> tuple[dict, list[dict]]:
    found = []
    oldest = min((r["started_at"] for r in running), default=None)
    lag = (now - oldest).total_seconds() if oldest else 0
    status = level(lag / 60, warn_min, crit_min)
    if status != "ok":
        found.append(finding("queue", status, f"Oldest import has been running for {lag / 60:.0f} min ({len(running)} pending)"))
    if failed_24h:
        found.append(finding("queue", "warning", f"{len(failed_24h)} import(s) failed in the last 24 h: {redact(failed_24h[0].get('error') or 'no detail', 160)}"))
    loop = {"status": "disabled", "interval_minutes": alert_interval_min, "last_success": None, "lag_seconds": None, "error": None}
    if alert_interval_min > 0:
        last = alert_loop.get("last_success")
        loop.update(last_success=last, error=alert_loop.get("error"))
        if last:
            loop["lag_seconds"] = (now - last).total_seconds()
            late = loop["lag_seconds"] > alert_interval_min * 60 * 3
            loop["status"] = "warning" if late else "ok"
            if late:
                found.append(finding("queue", "warning", f"Alert checks are {loop['lag_seconds'] / 60:.0f} min behind (every {alert_interval_min} min)"))
        else:
            loop["status"] = "warning" if alert_loop.get("last_failure") else "starting"
        if alert_loop.get("error"):
            found.append(finding("queue", "warning", f"Last alert check failed: {alert_loop['error']}"))
    queue = {"pending": len(running), "oldest_started": oldest, "lag_seconds": lag, "status": status,
             "failed_24h": [{"file": r.get("file_name"), "error": redact(r.get("error"), 200), "started_at": r["started_at"]} for r in failed_24h[:5]],
             "alert_loop": loop}
    return queue, found


# ---------------------------------------------------------------- backups and restore checks
def read_manifests(folder: Path) -> tuple[list[dict], int]:
    """Read backup and restore-verification manifests. Returns (manifests, unreadable files)."""
    out, bad = [], 0
    for f in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            m = json.loads(f.read_text())
            m["manifest"] = f.name
            if m.get("kind") in ("backup", "restore_verify"):
                out.append(m)
        except (OSError, ValueError):
            bad += 1
    out.sort(key=lambda m: m.get("started_at", ""), reverse=True)
    return out, bad


def _ts(v: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(v) if v else None
    except ValueError:
        return None


def evaluate_backups(manifests: list[dict], folder: Path, now: datetime, max_age_h: int, unreadable: int = 0) -> tuple[dict, list[dict]]:
    backups = [m for m in manifests if m["kind"] == "backup"]
    for m in backups:  # a manifest is only trusted if its dump file is still there and the right size
        f = folder / m.get("file", "")
        m["file_ok"] = m["status"] != "ok" or (f.is_file() and f.stat().st_size == m.get("size_bytes"))
    found, latest = [], backups[0] if backups else None
    last_ok = next((m for m in backups if m["status"] == "ok" and m["file_ok"]), None)
    age_h = (now - _ts(last_ok["finished_at"])).total_seconds() / 3600 if last_ok and _ts(last_ok.get("finished_at")) else None
    if not backups:
        status = "missing"
        found.append(finding("backups", "critical", "No backup has been recorded. Run `python -m app.cli backup` and schedule it daily"))
    elif latest["status"] != "ok" or not latest["file_ok"]:
        status = "failed"
        why = latest.get("error") or "the backup file is missing or its size changed"
        found.append(finding("backups", "critical", f"Latest backup failed: {redact(why, 200)}"))
    elif age_h is not None and age_h > max_age_h:
        status = "outdated"
        found.append(finding("backups", "critical" if age_h > max_age_h * 2 else "warning", f"Latest good backup is {age_h:.0f} h old (limit {max_age_h} h)"))
    else:
        status = "ok"
    if unreadable:
        found.append(finding("backups", "warning", f"{unreadable} backup manifest(s) could not be read"))
    history = [{k: m.get(k) for k in ("started_at", "finished_at", "status", "size_bytes", "error", "file", "file_ok")} for m in backups[:15]]
    return {"status": status, "latest": history[0] if history else None, "age_hours": round(age_h, 1) if age_h is not None else None,
            "max_age_hours": max_age_h, "history": history}, found


def evaluate_restore(manifests: list[dict], have_backups: bool, now: datetime, max_age_days: int, staging_configured: bool) -> tuple[dict, list[dict]]:
    runs = [m for m in manifests if m["kind"] == "restore_verify"]
    latest, found = (runs[0] if runs else None), []
    if latest is None:
        status = "never"
        if have_backups:
            found.append(finding("restore", "warning", "No restore has been verified yet. Run `python -m app.cli verify-restore`"))
    elif latest["status"] != "ok":
        status = latest["status"]
        bad = [t["table"] for t in latest.get("tables", []) if not t.get("match")]
        detail = f"tables differ: {', '.join(bad[:5])}" if bad else redact(latest.get("error"), 200)
        found.append(finding("restore", "critical", f"Latest restore verification {status}: {detail}"))
    else:
        age = now - (_ts(latest.get("finished_at")) or now)
        status = "ok" if age <= timedelta(days=max_age_days) else "outdated"
        if status == "outdated":
            found.append(finding("restore", "warning", f"Last successful restore check was {age.days} days ago (limit {max_age_days})"))
    return {"status": status, "staging_configured": staging_configured, "latest": latest,
            "history": [{k: m.get(k) for k in ("started_at", "finished_at", "status", "backup_file", "error")} for m in runs[:10]]}, found


# ---------------------------------------------------------------- live database measurements
PARTITIONS_SQL = """
select c.relname as name, pg_get_expr(c.relpartbound, c.oid) as bound, pg_total_relation_size(c.oid) as bytes,
       coalesce(s.n_live_tup, 0) as live_rows, coalesce(s.n_dead_tup, 0) as dead_rows
from pg_inherits i join pg_class c on c.oid = i.inhrelid join pg_class p on p.oid = i.inhparent
join pg_namespace n on n.oid = p.relnamespace left join pg_stat_user_tables s on s.relid = c.oid
where n.nspname = 'wg' and p.relname = 'observation' order by c.relname"""


def database_health(conn) -> tuple[dict, list[dict]]:
    t0 = time.perf_counter()
    conn.execute("select 1")
    latency_ms = round((time.perf_counter() - t0) * 1000, 1)
    r = conn.execute("""
        select (select count(*) from pg_stat_activity where datname = current_database()) as connections,
               current_setting('max_connections')::int as max_connections,
               (select coalesce(extract(epoch from max(now() - xact_start)), 0) from pg_stat_activity
                 where datname = current_database() and xact_start is not null and pid <> pg_backend_pid()) as longest_txn_s,
               (select case when blks_hit + blks_read = 0 then null else blks_hit::float / (blks_hit + blks_read) * 100 end
                  from pg_stat_database where datname = current_database()) as cache_hit_pct,
               (select age(datfrozenxid)::float / 2000000000 * 100 from pg_database where datname = current_database()) as xid_pct
    """).fetchone()
    found = []
    pct = r["connections"] / r["max_connections"] * 100
    status = level(pct, 80, 95)
    if status != "ok":
        found.append(finding("database", status, f"{r['connections']} of {r['max_connections']} connections in use"))
    if latency_ms > 1000:
        found.append(finding("database", "warning", f"Database round trip is slow ({latency_ms:.0f} ms)"))
    if r["longest_txn_s"] > 900:
        found.append(finding("database", "warning", f"A transaction has been open for {r['longest_txn_s'] / 60:.0f} min"))
    if r["xid_pct"] >= 50:
        found.append(finding("database", level(r["xid_pct"], 50, 75), f"Transaction ID age is {r['xid_pct']:.0f}% of the wraparound limit; check autovacuum"))
    return {"ok": True, "latency_ms": latency_ms, "connections": r["connections"], "max_connections": r["max_connections"],
            "longest_transaction_s": round(float(r["longest_txn_s"]), 1), "cache_hit_pct": round(r["cache_hit_pct"], 2) if r["cache_hit_pct"] is not None else None,
            "xid_age_pct": round(r["xid_pct"], 2), "status": status}, found


def collect(conn, settings, now: datetime | None = None) -> dict:
    """Gather every metric and the combined list of warnings. `conn` must be a dict-row psycopg connection."""
    now = now or datetime.now(timezone.utc)
    findings: list[dict] = []
    db, f = database_health(conn)
    findings += f

    rows = conn.execute(PARTITIONS_SQL).fetchall()
    parts = [{**r, "start": _bound_start(r["bound"]), "rows": r["live_rows"]} for r in rows]
    for p in parts:
        if not p["start"]:  # the default partition is meant to stay empty: count it exactly
            p["rows"] = conn.execute("select count(*) as n from wg.observation_default").fetchone()["n"]
    retention = [r["p"] for r in conn.execute("select * from wg.apply_retention(true) as p").fetchall()]  # dry run only
    parts, f = evaluate_partitions(parts, now.date(), settings.partition_limit_mb, settings.storage_warn_pct, settings.storage_crit_pct, retention)
    findings += f
    for p in parts:
        p["start"] = p["start"].isoformat() if p["start"] else None

    used = conn.execute("select pg_database_size(current_database()) as n").fetchone()["n"]
    total = settings.db_storage_limit_mb * MB or None
    db_use, f = usage(used, total, settings.storage_warn_pct, settings.storage_crit_pct, "Database")
    findings += f
    if total is None:
        findings.append(finding("storage", "warning", "DB_STORAGE_LIMIT_MB is not set, so database free space cannot be calculated"))
    top = conn.execute("""select c.relname as name, pg_total_relation_size(c.oid) as bytes from pg_class c
                          join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'wg' and c.relkind = 'r'
                          and not c.relispartition order by bytes desc limit 6""").fetchall()
    obs = sum(p["bytes"] for p in parts)
    top = sorted([*top, {"name": "observation (all partitions)", "bytes": obs}], key=lambda t: -t["bytes"])[:6]
    root = Path(__file__).resolve().parents[2]
    volumes = []
    for label, path in (("Backup volume", _resolve(settings.backup_dir, root)), ("Application data volume", _resolve(settings.mirrant_export_dir, root))):
        row, f = disk(label, path, settings.storage_warn_pct, settings.storage_crit_pct)
        if row:
            volumes.append(row)
            findings += f

    running = conn.execute("select started_at from wg.import_batch where status = 'running'").fetchall()
    failed = conn.execute("select file_name, error, started_at from wg.import_batch where status = 'failed' and started_at > %s order by started_at desc",
                          (now - timedelta(hours=24),)).fetchall()
    queue, f = evaluate_queue(running, failed, now, settings.queue_lag_warn_minutes, settings.queue_lag_crit_minutes,
                              HEARTBEAT.get("alerts", {}), settings.alert_interval_minutes)
    findings += f

    folder = _resolve(settings.backup_dir, root)
    manifests, bad = read_manifests(folder)
    backups, f = evaluate_backups(manifests, folder, now, settings.backup_max_age_hours, bad)
    findings += f
    restore, f = evaluate_restore(manifests, bool(backups["history"]), now, settings.restore_verify_max_age_days,
                                  bool(settings.restore_test_database_url.strip()))
    findings += f
    findings.sort(key=lambda x: -SEVERITY_RANK[x["severity"]])
    worst = max((SEVERITY_RANK[x["severity"]] for x in findings), default=0)
    return {"generated_at": now, "overall": ["ok", "warning", "critical"][worst], "findings": findings, "database": db,
            "partitions": parts, "storage": {"database": db_use, "top_tables": top, "volumes": volumes},
            "queue": queue, "backups": backups, "restore": restore}


def _resolve(value: str, root: Path) -> Path:
    p = Path(value)
    return p if p.is_absolute() else (root / p).resolve()
