import json
import os
import subprocess
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import active_user
from app.main import create_app
from app.services import monitoring as mon
from app.services.auth import User
from app.services.recovery import RestoreRefused, create_backup, same_database, verify_restore

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
MB = mon.MB


def part(month, mb, rows=100, dead=0):
    return {"name": f"observation_2026_{month:02d}", "bound": "", "bytes": mb * MB, "live_rows": rows, "dead_rows": dead,
            "start": date(2026, month, 1), "rows": rows}


def msgs(found, sev=None):
    return [f["message"] for f in found if sev in (None, f["severity"])]


# ---------------------------------------------------------------- partitions
def test_partition_growth_and_limit_warnings():
    parts, found = mon.evaluate_partitions([part(10, 100), part(11, 850), part(12, 1100), part(1, 1)], date(2026, 12, 15), 1024, 80, 90, [])
    by = {p["name"]: p for p in parts}
    assert by["observation_2026_11"]["growth_pct"] == 750.0 and by["observation_2026_11"]["status"] == "warning"
    assert by["observation_2026_12"]["status"] == "critical"
    assert any("observation_2026_12" in m for m in msgs(found, "critical"))
    assert any("next month (2027-01)" in m for m in msgs(found))  # part(1) is January 2026, so 2027-01 is missing


def test_missing_current_and_next_partition_and_default_rows():
    default = {"name": "observation_default", "bound": "DEFAULT", "bytes": 8192, "live_rows": 0, "dead_rows": 0, "start": None, "rows": 42}
    _, found = mon.evaluate_partitions([part(10, 1), default], date(2026, 12, 15), 1024, 80, 90, ["observation_2023_01"])
    text = " | ".join(msgs(found))
    assert "this month (2026-12)" in text and "next month (2027-01)" in text and "42 rows landed in the default" in text
    assert "past the retention policy" in text


def test_healthy_partitions_raise_nothing():
    nxt = {**part(1, 0), "name": "observation_2027_01", "start": date(2027, 1, 1)}
    _, found = mon.evaluate_partitions([part(12, 10), nxt], date(2026, 12, 15), 1024, 80, 90, [])
    assert found == []


# ---------------------------------------------------------------- storage
def test_storage_thresholds():
    row, found = mon.usage(85, 100, 80, 90, "Database")
    assert row["available"] == 15 and row["status"] == "warning" and found
    assert mon.usage(95, 100, 80, 90, "Database")[0]["status"] == "critical"
    row, found = mon.usage(10, 100, 80, 90, "Database")
    assert row["status"] == "ok" and not found
    row, found = mon.usage(10, None, 80, 90, "Database")  # no quota configured: do not invent a total
    assert row["total"] is None and row["available"] is None and row["status"] == "unknown"


def test_disk_usage_is_real(tmp_path):
    row, _ = mon.disk("Backup volume", tmp_path / "not" / "yet", 80, 90)
    assert row["total"] > 0 and row["used"] + row["available"] <= row["total"] + 1


# ---------------------------------------------------------------- queue lag
def test_queue_lag_thresholds_and_failures():
    run = lambda mins: [{"started_at": NOW - timedelta(minutes=mins)}]
    q, found = mon.evaluate_queue(run(5), [], NOW, 15, 60, {}, 0)
    assert q["pending"] == 1 and q["status"] == "ok" and not found and q["alert_loop"]["status"] == "disabled"
    assert mon.evaluate_queue(run(30), [], NOW, 15, 60, {}, 0)[0]["status"] == "warning"
    q, found = mon.evaluate_queue(run(90), [], NOW, 15, 60, {}, 0)
    assert q["status"] == "critical" and "90 min" in found[0]["message"]
    failed = [{"file_name": "a.csv", "error": "boom postgresql://u:secret@host/db", "started_at": NOW}]
    q, found = mon.evaluate_queue([], failed, NOW, 15, 60, {}, 0)
    assert "secret" not in json.dumps(found) and "secret" not in json.dumps(q, default=str)


def test_alert_loop_lag_and_failure():
    beat = {"last_success": NOW - timedelta(minutes=30), "last_failure": None, "error": None}
    q, found = mon.evaluate_queue([], [], NOW, 15, 60, beat, 5)
    assert q["alert_loop"]["status"] == "warning" and "30 min behind" in found[0]["message"]
    beat = {"last_success": NOW - timedelta(minutes=2), "last_failure": NOW, "error": "OperationalError"}
    q, found = mon.evaluate_queue([], [], NOW, 15, 60, beat, 5)
    assert q["alert_loop"]["status"] == "ok" and "Last alert check failed" in found[0]["message"]


# ---------------------------------------------------------------- backups
def write(folder, name, data):
    (folder / name).write_text(json.dumps(data))


def backup(folder, hours_ago, status="ok", error=None, name=None):
    t = NOW - timedelta(hours=hours_ago)
    name = name or f"backup-{t:%Y%m%dT%H%M}.dump"
    if status == "ok":
        (folder / name).write_bytes(b"x" * 10)
    write(folder, name.replace(".dump", ".json"), {"kind": "backup", "status": status, "started_at": t.isoformat(),
                                                  "finished_at": t.isoformat(), "file": name, "size_bytes": 10, "error": error})


def check(folder, **kw):
    manifests, bad = mon.read_manifests(folder)
    return mon.evaluate_backups(manifests, folder, NOW, 26, bad), manifests


def test_backup_status_missing_ok_outdated_failed(tmp_path):
    (res, found), _ = check(tmp_path)
    assert res["status"] == "missing" and found[0]["severity"] == "critical"
    backup(tmp_path, 3)
    assert check(tmp_path)[0][0]["status"] == "ok"
    old = tmp_path / "old"
    old.mkdir()
    backup(old, 30)
    (res, found), _ = check(old)
    assert res["status"] == "outdated" and found[0]["severity"] == "warning"
    very = tmp_path / "very"
    very.mkdir()
    backup(very, 60)
    assert check(very)[0][1][0]["severity"] == "critical"
    backup(tmp_path, 1, "failed", "pg_dump: connection to postgresql://u:pw123@h/db failed")
    (res, found), _ = check(tmp_path)
    assert res["status"] == "failed" and "pw123" not in json.dumps(found) and len(res["history"]) == 2


def test_backup_with_missing_file_is_not_trusted(tmp_path):
    backup(tmp_path, 2)
    next(tmp_path.glob("*.dump")).unlink()
    (res, found), _ = check(tmp_path)
    assert res["status"] == "failed" and "missing" in found[0]["message"]


def test_unreadable_manifest_is_reported(tmp_path):
    backup(tmp_path, 2)
    (tmp_path / "junk.json").write_text("{not json")
    (res, found), _ = check(tmp_path)
    assert res["status"] == "ok" and "could not be read" in found[0]["message"]


# ---------------------------------------------------------------- restore verification status
def test_restore_status_levels():
    def run(status, age_days=1, tables=()):
        return [{"kind": "restore_verify", "status": status, "started_at": "", "finished_at": (NOW - timedelta(days=age_days)).isoformat(),
                 "tables": list(tables), "error": "pg_restore failed"}]
    assert mon.evaluate_restore([], True, NOW, 30, True)[0]["status"] == "never"
    assert mon.evaluate_restore([], False, NOW, 30, True)[1] == []
    assert mon.evaluate_restore(run("ok"), True, NOW, 30, True)[1] == []
    assert mon.evaluate_restore(run("ok", 40), True, NOW, 30, True)[0]["status"] == "outdated"
    res, found = mon.evaluate_restore(run("mismatch", tables=[{"table": "tag", "match": False}]), True, NOW, 30, True)
    assert found[0]["severity"] == "critical" and "tag" in found[0]["message"]
    assert mon.evaluate_restore(run("failed"), True, NOW, 30, True)[1][0]["severity"] == "critical"


# ---------------------------------------------------------------- restore safety (no database needed)
def settings(tmp_path, prod="postgresql://u:p@prodhost:5432/postgres", staging="postgresql://u:p@stagehost:5432/stage"):
    return SimpleNamespace(backup_dir=str(tmp_path), database_url=prod, restore_test_database_url=staging)


def never_run(*a, **k):
    raise AssertionError("pg_restore must not run")


def test_restore_refuses_production_missing_staging_and_corrupt_file(tmp_path):
    (tmp_path / "backup-1.dump").write_bytes(b"data")
    write(tmp_path, "backup-1.json", {"kind": "backup", "status": "ok", "file": "backup-1.dump", "sha256": "0" * 64, "counts": {"tag": 1}})
    prod = "postgresql://u:p@prodhost:5432/postgres"
    r = verify_restore(settings(tmp_path, staging=prod + "?sslmode=require"), runner=never_run)
    assert r["status"] == "failed" and "is the production database" in r["error"]
    assert "not set" in verify_restore(settings(tmp_path, staging=""), runner=never_run)["error"]
    assert "checksum" in verify_restore(settings(tmp_path), runner=never_run)["error"]
    assert "no successful backup" in verify_restore(settings(tmp_path / "empty"), runner=never_run)["error"]
    assert same_database("postgresql://a:b@Host/db", "postgresql://x:y@host:5432/db") and not same_database("postgresql://a@h/db", "postgresql://a@h/db2")
    assert len(list(tmp_path.glob("verify-*.json"))) == 3  # every attempt is recorded for the dashboard


# ---------------------------------------------------------------- API
def api(role_perms):
    app = create_app()
    app.dependency_overrides[active_user] = lambda: User("u", "n", "N", "r", "R", False, set(role_perms))
    return TestClient(app)


def test_api_is_admin_only(monkeypatch):
    monkeypatch.setattr("app.api.monitoring.monitoring.collect", lambda conn, s: {"overall": "ok"})
    monkeypatch.setattr("app.api.monitoring._conn", lambda: __import__("contextlib").nullcontext(None))
    assert api({"users.manage"}).get("/api/v1/monitoring").json() == {"overall": "ok"}
    assert api({"assets.manage"}).get("/api/v1/monitoring").status_code == 403
    assert TestClient(create_app()).get("/api/v1/monitoring").status_code == 401


# ---------------------------------------------------------------- real Postgres: metrics, backup, restore
URL = os.getenv("TEST_DATABASE_URL")
pg = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")


@pytest.fixture
def stage():
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo
    admin = psycopg.connect(URL, autocommit=True)
    admin.execute("drop database if exists wg_restore_test")
    admin.execute("create database wg_restore_test")
    yield make_conninfo(URL, dbname="wg_restore_test")
    admin.execute("drop database if exists wg_restore_test with (force)")
    admin.close()


def real_settings(tmp_path, staging):
    return SimpleNamespace(backup_dir=str(tmp_path), database_url=URL, restore_test_database_url=staging, mirrant_export_dir=str(tmp_path),
                           partition_limit_mb=1024, storage_warn_pct=80, storage_crit_pct=90, db_storage_limit_mb=500,
                           queue_lag_warn_minutes=15, queue_lag_crit_minutes=60, alert_interval_minutes=0, backup_max_age_hours=26,
                           restore_verify_max_age_days=30)


@pg
def test_collect_uses_real_database_metrics(tmp_path, stage):
    import psycopg
    from psycopg.rows import dict_row
    from app.migrate import apply_migrations
    apply_migrations(URL)
    with psycopg.connect(URL, row_factory=dict_row) as conn:
        report = mon.collect(conn, real_settings(tmp_path, stage))
    assert report["database"]["ok"] and report["database"]["connections"] >= 1
    assert len(report["partitions"]) >= 20 and report["storage"]["database"]["used"] > 0
    assert report["storage"]["database"]["total"] == 500 * MB and report["storage"]["volumes"][0]["total"] > 0
    assert report["backups"]["status"] == "missing" and report["restore"]["status"] == "never"
    assert report["overall"] == "critical" and any(f["area"] == "backups" for f in report["findings"])


@pg
def test_backup_then_restore_into_staging_matches(tmp_path, stage):
    import psycopg
    from app.migrate import apply_migrations
    apply_migrations(URL)
    s = real_settings(tmp_path, stage)
    b = create_backup(s)
    assert b["status"] == "ok" and b["counts"] and len(b["sha256"]) == 64 and "password" not in json.dumps(b).lower()
    r = verify_restore(s)
    assert r["status"] == "ok", r and r["error"]
    assert r["tables"] and all(t["match"] and t["source"] == t["restored"] for t in r["tables"])
    # a second restore into the now-populated staging database is refused unless explicitly replaced
    assert "already has WaterGrid tables" in verify_restore(s)["error"]
    assert verify_restore(s, replace_staging=True)["status"] == "ok"
    # production was only read: its counts are unchanged
    with psycopg.connect(URL) as c:
        assert c.execute("select count(*) from wg.site").fetchone()[0] == b["counts"].get("site", 0)


@pg
def test_restore_reports_count_mismatch_and_failed_backup(tmp_path, stage):
    from app.migrate import apply_migrations
    apply_migrations(URL)
    s = real_settings(tmp_path, stage)
    b = create_backup(s)
    mf = tmp_path / b["file"].replace(".dump", ".json")
    data = json.loads(mf.read_text())
    data["counts"]["tag"] = data["counts"].get("tag", 0) + 5  # pretend production had more rows than the restore
    mf.write_text(json.dumps(data))
    r = verify_restore(s, mf)
    assert r["status"] == "mismatch" and [t["table"] for t in r["tables"] if not t["match"]] == ["tag"]
    bad = create_backup(SimpleNamespace(**{**vars(s), "database_url": "postgresql://nobody:hunter2@127.0.0.1:1/none"}))
    assert bad["status"] == "failed" and "hunter2" not in json.dumps(bad) and not (tmp_path / bad["file"]).exists()
    manifests, _ = mon.read_manifests(tmp_path)
    assert mon.evaluate_backups(manifests, tmp_path, datetime.now(timezone.utc), 26)[0]["status"] == "failed"


def fingerprint(conn):
    """Row count and an md5 of every row's content for each important table: changes if any row is added, edited or deleted."""
    from app.services.recovery import IMPORTANT_TABLES
    out = {}
    for t in IMPORTANT_TABLES:
        if conn.execute("select to_regclass(%s) is not null", (f"wg.{t}",)).fetchone()[0]:
            out[t] = tuple(conn.execute(f"select count(*), coalesce(md5(string_agg(x::text, ',' order by x::text)), '') from wg.{t} x").fetchone())
    return out


@pg
def test_production_is_never_modified_or_connected_to_during_restore(tmp_path, stage, monkeypatch):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    from app.migrate import apply_migrations
    apply_migrations(URL)
    with psycopg.connect(URL, autocommit=True) as c:  # committed rows, so there is real data to protect
        t = c.execute("insert into wg.tenant(code,name) values ('t186','t') returning id").fetchone()[0]
        sc = c.execute("insert into wg.scheme(tenant_id,code,name) values (%s,'s186','s') returning id", (t,)).fetchone()[0]
        si = c.execute("insert into wg.site(scheme_id,code,name,site_type) values (%s,'s186','s','sump') returning id", (sc,)).fetchone()[0]
        d = c.execute("insert into wg.device(site_id,code,name) values (%s,'D186','d') returning id", (si,)).fetchone()[0]
        n = c.execute("insert into wg.tag(device_id,code,name,quantity,unit,kind) values (%s,'T186','t','turbidity','NTU','instant') returning num", (d,)).fetchone()[0]
        c.execute("insert into wg.observation(tag_num, ts, value) select %s, now() - make_interval(mins => g), g from generate_series(1, 50) g", (n,))
    try:
        s = real_settings(tmp_path, stage)
        with psycopg.connect(URL) as c:
            before = fingerprint(c)
        assert before["observation"][0] >= 50
        b = create_backup(s)
        assert b["status"] == "ok"
        with psycopg.connect(URL) as c:
            assert fingerprint(c) == before, "taking a backup must not change production"
        seen = []
        real_connect = psycopg.connect
        monkeypatch.setattr(psycopg, "connect", lambda conninfo="", *a, **k: (seen.append(conninfo_to_dict(conninfo)["dbname"]), real_connect(conninfo, *a, **k))[1])
        r = verify_restore(s)
        monkeypatch.undo()
        assert r["status"] == "ok" and seen and set(seen) == {"wg_restore_test"}, f"verify connected to: {set(seen)}"
        with psycopg.connect(URL) as c:
            assert fingerprint(c) == before, "restore verification must not change production"
        with psycopg.connect(stage) as c:  # the restored copy really holds the same rows
            assert fingerprint(c) == before
    finally:
        with psycopg.connect(URL, autocommit=True) as c:
            c.execute("delete from wg.observation where tag_num = (select num from wg.tag where code = 'T186')")
            for table, col in (("tag", "T186"), ("device", "D186"), ("site", "s186"), ("scheme", "s186"), ("tenant", "t186")):
                c.execute(f"delete from wg.{table} where code = %s", (col,))


# ---------------------------------------------------------------- connection use during backup
POOL_FULL = "EMAXCONNSESSION: max clients reached in session mode (pool_size: 15)"


def retry_settings(tmp_path, retries=3):
    return SimpleNamespace(backup_dir=str(tmp_path), database_url="postgresql://u:p@h/db", backup_connect_retries=retries, backup_retry_wait_seconds=7)


def fake_dump(fail_times, error):
    calls = []

    def _dump(url, dump, m, runner):
        calls.append(url)
        if len(calls) <= fail_times:
            raise error
        dump.write_bytes(b"dump")
        m.update(counts={"tag": 1}, extensions=[])
    return calls, _dump


def test_backup_waits_and_retries_when_the_pool_is_full(tmp_path, monkeypatch):
    import psycopg
    calls, fake = fake_dump(2, psycopg.OperationalError(POOL_FULL))
    monkeypatch.setattr("app.services.recovery._dump", fake)
    sleeps = []
    m = create_backup(retry_settings(tmp_path), sleep=sleeps.append)
    assert m["status"] == "ok" and len(calls) == 3 and sleeps == [7, 7]


def test_backup_gives_up_with_a_useful_message_and_no_partial_file(tmp_path, monkeypatch):
    import psycopg
    calls, fake = fake_dump(99, psycopg.OperationalError(POOL_FULL))
    monkeypatch.setattr("app.services.recovery._dump", fake)
    m = create_backup(retry_settings(tmp_path), sleep=lambda s: None)
    assert m["status"] == "failed" and len(calls) == 3 and "BACKUP_DATABASE_URL" in m["error"] and "DB_POOL_MAX" in m["error"]
    assert list(tmp_path.glob("*.dump")) == []


def test_other_errors_are_not_retried(tmp_path, monkeypatch):
    calls, fake = fake_dump(99, RuntimeError("pg_dump: error: permission denied for table tag"))
    monkeypatch.setattr("app.services.recovery._dump", fake)
    m = create_backup(retry_settings(tmp_path, retries=5), sleep=lambda s: pytest.fail("must not wait"))
    assert m["status"] == "failed" and len(calls) == 1


def test_pg_dump_pool_errors_are_retried_too(tmp_path, monkeypatch):
    calls, fake = fake_dump(1, RuntimeError("pg_dump: error: connection failed: FATAL: " + POOL_FULL))
    monkeypatch.setattr("app.services.recovery._dump", fake)
    assert create_backup(retry_settings(tmp_path), sleep=lambda s: None)["status"] == "ok" and len(calls) == 2


def test_backup_url_prefers_the_direct_connection(tmp_path, monkeypatch):
    from app.config import Settings
    assert Settings(database_url="pooler", backup_database_url="direct").backup_url == "direct"
    assert Settings(database_url="pooler", backup_database_url=" ").backup_url == "pooler"
    calls, fake = fake_dump(0, None)
    monkeypatch.setattr("app.services.recovery._dump", fake)
    create_backup(SimpleNamespace(backup_dir=str(tmp_path), database_url="pooler", backup_url="direct"))
    assert calls == ["direct"]


@pg
def test_backup_uses_few_sessions_and_closes_them_all(tmp_path, stage):
    import psycopg
    from app.migrate import apply_migrations
    apply_migrations(URL)
    peak = []
    watcher = psycopg.connect(URL, autocommit=True, application_name="test-watcher")
    count = lambda: watcher.execute("select count(*) from pg_stat_activity where application_name = 'watergrid-backup'").fetchone()[0]

    def watching_runner(cmd, **kw):
        peak.append(count())  # the snapshot session is open while pg_dump starts
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=kw["env"])
        while proc.poll() is None:
            peak.append(count())
        out, err = proc.communicate()
        return subprocess.CompletedProcess(cmd, proc.returncode, out, err)

    s = real_settings(tmp_path, stage)
    s.backup_url = URL  # as when BACKUP_DATABASE_URL is set; DATABASE_URL could be anything
    s.database_url = "postgresql://nobody:x@127.0.0.1:1/none"
    assert create_backup(s, runner=watching_runner)["status"] == "ok"
    assert 1 <= max(peak) <= 2, f"backup used {max(peak)} sessions at once"
    assert count() == 0, "backup left a database session open"
    s = real_settings(tmp_path, stage)
    assert verify_restore(s)["status"] == "ok"
    assert watcher.execute("select count(*) from pg_stat_activity where datname = 'wg_restore_test'").fetchone()[0] == 0
    watcher.close()
