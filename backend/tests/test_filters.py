"""Rapid sand filters. The workflow test needs TEST_DATABASE_URL."""

from datetime import datetime, timedelta, timezone

from app.services.filters import due_at, state
from tests.test_location_verification import env  # noqa: F401

NOW = datetime(2026, 6, 15, 12, tzinfo=timezone.utc)


def head(value, age_hours=0):
    return {"value": value, "at": NOW - timedelta(hours=age_hours)}


def test_status_never_treats_missing_data_as_normal():
    assert state(None, 2.0, None, False, False, NOW) == "no_data"
    assert state(head(1, 30), 2.0, None, False, True, NOW) == "no_data"
    assert state(head(1), 2.0, None, False, True, NOW) == "normal"
    assert state(head(3), 2.0, None, False, True, NOW) == "review"
    assert state(head(1), 2.0, due_at(NOW - timedelta(hours=30), 24), False, True, NOW) == "overdue"
    assert state(head(3), 2.0, None, True, True, NOW) == "awaiting"
    assert due_at(None, 24) is None


def test_backwash_is_recorded_once_and_approved_by_someone_else(env):  # noqa: F811
    client, conn, _ = env
    admin, field = client("lv_admin"), client("lv_field")
    base = "/api/v1/maintenance/filters"
    site = conn.execute("select code from wg.site order by code limit 1").fetchone()["code"]
    scheme = conn.execute("select scheme_id from wg.site where code = %s", (site,)).fetchone()["scheme_id"]
    sop = conn.execute(
        "insert into wg.sop_file(filename, sha256, data, pages, uploaded_by) values ('lv.pdf', 'x', 'x', '[]', 'lv_admin')"
        " returning id").fetchone()["id"]
    doc = conn.execute(
        "insert into wg.sop_document(scheme_id, family, version, title, equipment, effective_date, file_id, created_by, status)"
        " values (%s, gen_random_uuid(), 1, 'LV SOP', 'Filter', current_date, %s, 'lv_admin', 'approved') returning id::text as id",
        (scheme, sop)).fetchone()["id"]
    try:
        body = {"site": site, "name": "LV Filter", "sop_id": doc, "limit_source": "Page 1", "backwash_hours": 24}
        assert field.post(base, json=body).status_code == 403
        fid = admin.post(base, json=body).json()["id"]
        row = next(f for f in admin.get(f"{base}?site={site}").json()["filters"] if f["id"] == fid)
        assert row["state"] == "no_data" and not any(row["mapped"].values())
        end = datetime.now(timezone.utc) - timedelta(minutes=1)
        wash = {"started_at": (end - timedelta(minutes=20)).isoformat(), "ended_at": end.isoformat(), "observations": "Done"}
        ref = field.post(f"{base}/{fid}/backwashes", json=wash).json()["ref"]
        assert field.post(f"{base}/{fid}/backwashes", json=wash).status_code == 409
        assert field.post(f"{base}/backwashes/{ref}/review", json={"approve": True}).status_code == 403
        assert admin.post(f"{base}/backwashes/{ref}/review", json={"approve": True}).status_code == 200
        row = next(f for f in admin.get(f"{base}?site={site}").json()["filters"] if f["id"] == fid)
        assert row["history"][0]["minutes"] == 20 and row["history"][0]["status"] == "approved"
    finally:
        conn.execute("delete from wg.filter_backwash where filter_id in (select id from wg.filter_unit where name = 'LV Filter')")
        conn.execute("delete from wg.filter_unit where name = 'LV Filter'")
        conn.execute("delete from wg.sop_document where title = 'LV SOP'")
        conn.execute("delete from wg.sop_file where id = %s", (sop,))
