"""Category 4 (Water Treatment Plant) reports, run against a real Postgres with known readings."""

import io
import os
from datetime import date, datetime, timedelta

import pytest

from app.services import report_library as lib
from app.services.report_writers import file_name, to_csv, to_pdf, to_xlsx

IST = lib.IST
WTP_IDS = [f"R{n:03d}" for n in range(25, 33)]
D14, D15, D16 = date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 16)


def test_catalogue_lists_eight_wtp_reports_with_honest_status():
    wtp = [r for c in lib.library()["categories"] if c["no"] == 4 for r in c["reports"]]
    assert [r["id"] for r in wtp] == WTP_IDS and all(r["category"] == 4 for r in wtp)
    status = {r["id"]: (r["status"], r["needs"]) for r in wtp}
    assert status["R031"][0] == "partial" and status["R032"][0] == "needs_data" and status["R032"][1]
    assert all(status[i] == ("ready", None) for i in WTP_IDS[:6])


URL = os.getenv("TEST_DATABASE_URL")
pg = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")


@pytest.fixture
def conn():
    import psycopg
    from psycopg.rows import dict_row
    from app.migrate import apply_migrations
    from app.services.registry_seed import seed_registry
    apply_migrations(URL)
    with psycopg.connect(URL, row_factory=dict_row) as c:
        seed_registry(c)
        yield c
        c.rollback()  # leave the database as it was


def put(conn, device, tag, day, hh, value, quality=0, mm=0):
    num = conn.execute("select t.num from wg.tag t join wg.device d on d.id = t.device_id where d.code = %s and t.code = %s",
                       (device, tag)).fetchone()["num"]
    conn.execute("insert into wg.observation(tag_num, ts, value, quality) values (%s, %s, %s, %s)",
                 (num, datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST), value, quality))


@pytest.fixture
def plant(conn):
    C2, AM1, AM2, AM3, D1 = "DEV-MA263FM_C2", "DEV-MA262FM_AM1", "DEV-MA262FM_AM2", "DEV-MA262FM_AM3", "DEV-MA262FM_D1"
    for dev, v in ((AM2, 12000.0), (AM3, 8000.0)):
        put(conn, dev, "DAILY_VOLUME", D14, 23, v)
    for dev in (AM2, AM3):
        put(conn, dev, "DAILY_VOLUME", D15, 23, 0.0)                 # inlet meters read zero while the plant ran
    for day, v in ((D14, 18500.0), (D15, 15000.0), (D16, 37000.0)):  # clear water counter climbs through the day
        put(conn, C2, "FM1_TODAY_VOLUME", day, 10, v / 2)
        put(conn, C2, "FM1_TODAY_VOLUME", day, 23, v)
    for h, v in ((8, 10.0), (9, 20.0)):
        put(conn, AM1, "TURBIDITY", D14, h, v)
    for h, v in ((8, 0.3), (9, 0.5)):
        put(conn, D1, "TURBIDITY", D14, h, v)
    put(conn, AM1, "TURBIDITY", D15, 8, 0.5)
    put(conn, D1, "TURBIDITY", D15, 8, 0.4)
    put(conn, D1, "PH", D14, 8, 7.2)
    put(conn, D1, "PH", D14, 9, 9.0)                                  # outside 6.5 to 8.5
    for h, v in ((8, 0.6), (9, 0.8)):
        put(conn, D1, "CHLORINE", D14, h, v)
    put(conn, D1, "CHLORINE", D15, 8, 0.1)
    put(conn, D1, "CHLORINE", D15, 9, 9.0)                            # instrument fault
    put(conn, C2, "P1_TODAY_RUN_HOURS", D14, 12, 2.0)
    put(conn, C2, "P1_TODAY_RUN_HOURS", D14, 23, 5.5)
    put(conn, C2, "P1_STATUS", D14, 8, 1.0)
    put(conn, C2, "P1_STATUS", D14, 12, 0.0)
    put(conn, C2, "P1_TRIP", D14, 10, 1.0)
    put(conn, C2, "P1_TRIP", D14, 10, 0.0, mm=5)
    put(conn, C2, "EM1_DAILY_KWH", D14, 12, 100.0)
    put(conn, C2, "EM1_DAILY_KWH", D14, 23, 400.0)
    put(conn, C2, "EM2_DAILY_KWH", D14, 23, 300.0)
    for h, v in ((8, 2.0), (12, 3.5)):
        put(conn, C2, "CWPH_SUMP_LEVEL", D14, h, v)
    put(conn, C2, "CWPH_PRESSURE", D14, 8, 4.0)
    put(conn, C2, "BACKWASH_LEVEL", D14, 8, 1.0)
    put(conn, C2, "BACKWASH_LEVEL", D14, 12, 3.0)
    put(conn, D1, "CHLORINE", D16, 8, 99.0, quality=1)                # out-of-range bit: must be ignored everywhere


def run(conn, rid, start=D14, end=D16):
    return lib.run(conn, rid, start, end, None, False, "tester")


def rows(res, i=0):
    return res["tables"][i]["rows"]


@pg
def test_production_and_loading(conn, plant):
    r = run(conn, "R025")
    day = {x["day"]: x for x in rows(r)}
    a, b, c = day["14 Dec 2026"], day["15 Dec 2026"], day["16 Dec 2026"]
    assert (a["raw"], a["treated"], a["util"], a["diff"]) == (20000.0, 18500.0, 50.0, 1500.0) and a["status"].startswith("Process loss")
    assert b["status"] == "Suspected meter or data anomaly - verification pending" and b["diff"] is None
    assert c["status"] == "Raw water reading missing" and c["util"] == 100.0
    assert a["data"] == "Real" and r["kpis"][0]["value"] == 70500.0 and r["category_name"] == "Water Treatment Plant Reports"


@pg
def test_quality_removal_and_compliance(conn, plant):
    r = run(conn, "R026")
    d14, d15 = rows(r)[0], rows(r)[1]
    assert d14["raw_ntu"] == 15.0 and d14["treated_ntu"] == 0.4 and d14["removal"] == 97.3 and d14["turb_ok"] == "Yes"
    assert d14["ph_ok"] == "No (1 readings)"
    assert d15["removal"] is None and "not meaningful" in d15["note"]   # raw water was already clear


@pg
def test_chlorine_leaves_out_faults_and_bad_readings(conn, plant):
    r = run(conn, "R027")
    d14, d15 = rows(r)[0], rows(r)[1]
    assert (d14["min"], d14["max"], d14["verdict"]) == (0.6, 0.8, "Meets 0.2 mg/L minimum")
    assert d15["implausible"] == 1 and d15["low"] == 1 and d15["verdict"] == "Verification pending: 1 implausible reading(s) excluded; 1 of 1 other readings below 0.2 mg/L"
    d16 = rows(r)[2]                                                    # a flagged 99 mg/L is counted as a fault, never averaged
    assert d16["implausible"] == 1 and d16["avg"] is None and d16["verdict"] == "Suspected sensor fault - verification pending"
    assert r["kpis"][2]["value"] == 2


@pg
def test_pumps_hours_starts_trips(conn, plant):
    r = run(conn, "R028")
    p1 = next(x for x in rows(r) if x["pump"] == "Pump 1")
    assert (p1["hours"], p1["starts"], p1["trips"]) == (5.5, 1, 1)
    assert len(rows(r, 1)) == 1                                         # pumps with no readings get no daily row, not zeros
    assert r["kpis"][0]["value"] == "1 / 5" and r["kpis"][3]["value"] == 1


@pg
def test_energy_and_specific_energy(conn, plant):
    r = run(conn, "R029")
    d14 = rows(r)[0]
    assert (d14["em1"], d14["em2"], d14["kwh"], d14["meters"]) == (400.0, 300.0, 700.0, 2) and d14["kwh_m3"] == 0.038
    assert r["kpis"][0]["value"] == 700.0


@pg
def test_sump_and_backwash_levels(conn, plant):
    s = rows(run(conn, "R030"))[0]
    assert (s["lo"], s["avg"], s["hi"], s["p_avg"]) == (2.0, 2.75, 3.5, 4.0)
    b = run(conn, "R031")
    assert rows(b)[0]["swing"] == 2.0 and b["status"] == "partial"
    assert all(x["value"] == "Not recorded" for x in rows(b, 1)) and "Not yet recorded" in b["notes"][-1]


@pg
def test_chemicals_are_never_invented(conn, plant):
    r = run(conn, "R032")
    assert r["status"] == "needs_data" and all(v == "Not recorded" for x in rows(r) for k, v in x.items() if k != "chemical")
    assert rows(r, 1)[0]["m3"] == 18500.0 and r["kpis"][0]["tone"] == "warn"


@pg
def test_empty_period_gives_empty_reports_not_errors(conn):
    for rid in WTP_IDS:
        r = run(conn, rid, date(2026, 3, 1), date(2026, 3, 2))   # no readings were inserted for these days
        assert r["title"] and r["tables"] and all(isinstance(t["rows"], list) for t in r["tables"])
    assert rows(run(conn, "R025", date(2026, 3, 1), date(2026, 3, 2))) == []


@pg
def test_every_wtp_report_downloads_as_pdf_xlsx_and_csv(conn, plant):
    from openpyxl import load_workbook
    for rid in WTP_IDS:
        r = run(conn, rid)
        assert to_pdf(r).startswith(b"%PDF")
        assert load_workbook(io.BytesIO(to_xlsx(r))).sheetnames[0] == "Summary"
        assert r["title"] in to_csv(r).decode("utf-8-sig")
        assert file_name(r, "pdf").startswith(f"WG360_{rid}_")


@pg
def test_report_endpoints_serve_category_four(conn, plant, monkeypatch):
    from fastapi.testclient import TestClient
    from app.api import reports as api
    from app.api.deps import active_user
    from app.main import create_app
    from app.services.auth import User
    app = create_app()
    app.dependency_overrides[active_user] = lambda: User("u", "n", "N", "viewer", "Viewer", False, set())
    app.dependency_overrides[api.get_repo] = lambda: type("R", (), {"conn": conn, "mode": "export", "data_range": lambda s: {}})()
    c = TestClient(app)
    cats = {x["no"]: x for x in c.get("/api/v1/reports/library").json()["categories"]}
    assert cats[4]["status"] == "available" and len(cats[4]["reports"]) == 8
    got = c.get("/api/v1/reports/library/R025", params={"start": "2026-12-14", "end": "2026-12-16"})
    assert got.status_code == 200 and got.json()["kpis"][0]["value"] == 70500.0
    assert c.get("/api/v1/reports/library/R026/download", params={"format": "pdf", "start": "2026-12-14", "end": "2026-12-16"}).content.startswith(b"%PDF")
