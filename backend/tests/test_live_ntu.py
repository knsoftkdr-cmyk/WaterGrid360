import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.api.deps import active_user, get_telemetry_repo
from app.main import create_app
from app.services.auth import User
from app.services.telemetry_repo import clean_ntu_rows

T0 = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)


def row(minute, value):
    return {"ts": T0 + timedelta(minutes=minute), "value": value}


def test_new_valid_samples_are_kept_in_order_with_ids():
    out, skipped = clean_ntu_rows([row(0, 1.2), row(1, 0), row(2, 4)])
    assert [s["v"] for s in out] == [1.2, 0.0, 4.0] and skipped == 0
    assert out[0]["id"] == out[0]["t"] == "2026-12-15T10:00:00+00:00"


def test_duplicate_samples_are_ignored():
    out, skipped = clean_ntu_rows([row(0, 1.2), row(0, 1.2), row(1, 1.3)])
    assert [s["id"][11:16] for s in out] == ["10:00", "10:01"] and skipped == 1


def test_invalid_samples_are_ignored():
    bad = [row(0, None), row(1, float("nan")), row(2, float("inf")), row(3, -0.5), row(4, 99999), row(5, "abc"),
           row(6, True), {"ts": None, "value": 1.0}, {"ts": "2026-12-15", "value": 1.0}, {}]
    assert clean_ntu_rows(bad) == ([], len(bad))
    assert [s["v"] for s in clean_ntu_rows(bad + [row(7, 2.5)])[0]] == [2.5]


class FakeRepo:
    def __init__(self, quantity="turbidity"):
        self.quantity, self.calls = quantity, []

    def ntu_samples(self, device, tag, after, limit):
        self.calls.append((after, limit))
        if device == "NOPE":
            return None
        return {"tag": {"code": tag, "quantity": self.quantity}, "samples": [], "skipped": 0, "cursor": None}


def client(repo):
    app = create_app()
    app.dependency_overrides[active_user] = lambda: User("u", "v", "V", "viewer", "Viewer")
    app.dependency_overrides[get_telemetry_repo] = lambda: repo
    return TestClient(app)


def test_endpoint_passes_cursor_and_rejects_non_ntu_or_unknown_tags():
    repo = FakeRepo()
    c = client(repo)
    url = "/api/v1/devices/D1/tags/TURBIDITY/samples"
    assert c.get(url, params={"after": "2026-12-15T10:00:00.123456+00:00", "limit": 50}).status_code == 200
    assert repo.calls[0][0].microsecond == 123456 and repo.calls[0][1] == 50
    assert c.get(url, params={"after": "garbage"}).status_code == 422
    assert c.get(url, params={"limit": 5000}).status_code == 422
    assert c.get("/api/v1/devices/NOPE/tags/TURBIDITY/samples").status_code == 404
    assert client(FakeRepo("ph")).get("/api/v1/devices/D1/tags/PH/samples").status_code == 422
    assert TestClient(create_app()).get(url).status_code == 401


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
def test_incremental_reads_on_postgres():
    import psycopg
    from psycopg.rows import dict_row

    from app.migrate import apply_migrations
    from app.services.telemetry_repo import TelemetryRepo

    url = os.environ["TEST_DATABASE_URL"]
    apply_migrations(url)
    with psycopg.connect(url, row_factory=dict_row) as conn:
        q = conn.execute
        t = q("insert into wg.tenant(code,name) values ('t070','t') returning id").fetchone()["id"]
        sc = q("insert into wg.scheme(tenant_id,code,name) values (%s,'s','s') returning id", (t,)).fetchone()["id"]
        si = q("insert into wg.site(scheme_id,code,name,site_type) values (%s,'s','s','wtp') returning id", (sc,)).fetchone()["id"]
        d = q("insert into wg.device(site_id,code,name) values (%s,'D070','d') returning id", (si,)).fetchone()["id"]
        num = q("insert into wg.tag(device_id,code,name,quantity,unit,kind) values (%s,'TURBIDITY','Turbidity','turbidity','NTU','instant') returning num",
                (d,)).fetchone()["num"]
        for m, v in [(0, 1.0), (1, None), (2, -3.0), (3, 2.0)]:
            q("insert into wg.observation(tag_num, ts, value) values (%s,%s,%s)", (num, T0 + timedelta(minutes=m), v))
        repo = TelemetryRepo(conn)
        first = repo.ntu_samples("D070", "TURBIDITY", None, 200)
        assert [s["v"] for s in first["samples"]] == [1.0, 2.0] and first["skipped"] == 2
        assert repo.ntu_samples("D070", "TURBIDITY", datetime.fromisoformat(first["cursor"]), 200)["samples"] == []
        q("insert into wg.observation(tag_num, ts, value) values (%s,%s,%s)", (num, T0 + timedelta(minutes=4), 2.5))
        nxt = repo.ntu_samples("D070", "TURBIDITY", datetime.fromisoformat(first["cursor"]), 200)
        assert [s["v"] for s in nxt["samples"]] == [2.5]
        assert repo.ntu_samples("D070", "NOPE", None, 5) is None
        conn.rollback()
