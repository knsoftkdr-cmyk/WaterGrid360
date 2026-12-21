"""Task 86: data requests run under the restricted role with the signed-in user's tenant."""

from pathlib import Path

from app.api import deps
from app.db import reset_session
from app.services.auth import token_hash

MIGRATION = Path(__file__).resolve().parents[2] / "db" / "migrations" / "0023_tenant_isolation.sql"


class FakeConn:
    def __init__(self):
        self.calls, self.commits = [], 0

    def execute(self, sql, args=None):
        self.calls.append((sql, args))

    def commit(self):
        self.commits += 1


class FakeRequest:
    def __init__(self, auth=""):
        self.headers = {"authorization": auth} if auth else {}


def _run(monkeypatch, request, enabled=True):
    conn = FakeConn()

    class Ctx:
        def __enter__(self):
            return conn

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(deps, "_conn", lambda: Ctx())
    monkeypatch.setattr(deps, "get_settings", lambda: type("S", (), {"tenant_isolation": enabled})())
    with deps.tenant_conn(request) as got:
        assert got is conn
    return conn


def test_scope_uses_hashed_token_and_commits(monkeypatch):
    conn = _run(monkeypatch, FakeRequest("Bearer abc"))
    sql, args = conn.calls[0]
    assert "wg_tenant_app" in sql and "'none'" in sql
    assert args == (token_hash("abc"),)  # never the raw token
    assert conn.commits == 1  # a later rollback cannot undo the role switch


def test_no_token_still_switches_role(monkeypatch):
    conn = _run(monkeypatch, FakeRequest())
    assert conn.calls[0][1] == ("",)  # matches no session, so the scope is 'none' and nothing is visible


def test_switch_can_be_turned_off(monkeypatch):
    assert _run(monkeypatch, FakeRequest("Bearer abc"), enabled=False).calls == []


def test_reset_session_clears_role_and_tenant():
    conn = FakeConn()
    reset_session(conn)
    sqls = " ".join(c[0] for c in conn.calls)
    assert "reset role" in sqls and "set_config('wg.tenant_id', ''" in sqls and conn.commits == 1


def test_migration_covers_the_hierarchy_and_fails_closed():
    sql = MIGRATION.read_text(encoding="utf-8")
    for table in ["tenant", "scheme", "site", "device", "tag", "tag_latest", "observation", "alert", "incident"]:
        assert f"alter table wg.{table} enable row level security" in sql
    assert "when ''  then false" in sql and "when 'none' then false" in sql
