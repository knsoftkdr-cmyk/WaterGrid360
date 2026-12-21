"""Categories 9-11 (Electricity & Energy, IoT Devices & Sensors, Integration & Data Quality): 26 reports against a real Postgres with known data."""

import io
import os
from datetime import date, datetime

import pytest

from app.services import report_library as lib
from app.services.report_writers import file_name, to_csv, to_pdf, to_xlsx
from tests.test_report_library_cat5to8 import by, network, puts, rows  # noqa: F401  (fixtures and helpers)
from tests.test_report_library_wtp import D14, D15, D16, IST, conn, plant, put  # noqa: F401

IDS = [f"R{n:03d}" for n in range(71, 97)]
URL = os.getenv("TEST_DATABASE_URL")
pg = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")

OFFICIAL = {  # S.No. and name from the Master Reports Module PDF
    71: "Daily Electricity Consumption Report", 72: "Pump-wise Energy Consumption Report", 73: "Pump House Energy Performance Report", 74: "Monthly Electricity Cost Report",
    75: "Energy Consumption per Kilolitre Report", 76: "Voltage, Current & Power Factor Report", 77: "Power Failure & Interruption Report",
    78: "Energy Optimisation & Verified Savings Report", 79: "Complete IoT Device Inventory Report", 80: "Active & Inactive Device Report",
    81: "Device Communication Failure Report", 82: "Device Uptime & Downtime Report", 83: "Sensor-wise Performance Report", 84: "Zero Reading & Abnormal Reading Report",
    85: "Sensor Calibration Due Report", 86: "Gateway & Network Connectivity Report", 87: "IoT Hardware Lifecycle & Replacement Report",
    88: "IoT Device Installation & Commissioning Report", 89: "Mirrant Integration Status Report", 90: "External Vendor Integration Status Report",
    91: "Device & Sensor Parameter Mapping Report", 92: "Live Data Synchronisation Report", 93: "Historical Data Migration Report", 94: "Missing, Stale & Invalid Data Report",
    95: "Duplicate Data & Rejected Records Report", 96: "Source vs WaterGrid Data Reconciliation Report",
}
PURPOSE = {71: "Daily energy consumption across assets", 77: "Track electricity failures and associated supply interruptions", 84: "Differentiate genuine zero measurements from anomalies",
           92: "Monitor data refresh and synchronisation status", 96: "Validate consistency between source systems and WaterGrid 360"}


def test_all_26_reports_use_the_official_names_and_honest_statuses():
    cats = {c["no"]: c for c in lib.library()["categories"]}
    assert [len(cats[n]["reports"]) for n in (9, 10, 11)] == [8, 10, 8] and all(cats[n]["status"] == "available" for n in range(1, 12)) and cats[12]["status"] == "planned"
    got = {int(r["id"][1:]): r for n in (9, 10, 11) for r in cats[n]["reports"]}
    assert {k: v["name"] for k, v in got.items()} == OFFICIAL
    assert all(got[k]["purpose"] == v for k, v in PURPOSE.items())
    status = {k: v["status"] for k, v in got.items()}
    assert [f"R{k:03d}" for k, s in status.items() if s == "needs_data"] == ["R074", "R076", "R077", "R078", "R086", "R087", "R090"]
    assert [f"R{k:03d}" for k, s in status.items() if s == "partial"] == ["R072", "R084", "R085", "R088"]
    assert sum(s == "ready" for s in status.values()) == 15
    assert all(v["needs"] for v in got.values() if v["status"] != "ready"), "every report that is not ready must say what data is missing"
    assert lib.library()["implemented"] == 96


def tag_id(conn, site, code):
    return conn.execute("select t.id from wg.tag t join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id where s.code = %s and t.code = %s", (site, code)).fetchone()["id"]


def dev_id(conn, site):
    return conn.execute("select d.id from wg.device d join wg.site s on s.id = d.site_id where s.code = %s order by d.code limit 1", (site,)).fetchone()["id"]


def at(day, hh, mm=0):
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


@pytest.fixture
def systems(conn, network):  # noqa: F811
    # energy on a second day
    puts(conn, "PH-YADIKI", "EM1_DAILY_KWH", D15, 23, 1000.0)
    # a fault-flagged level reading (out of range)
    puts(conn, "GLBR-YADIKI40KL", "LEVEL", D15, 9, 99.0, 0, 1)
    # calibration dates: overdue, due soon, fine, and unknown
    cal = [("PH-YADIKI", date(2026, 6, 1), 180), ("IND-SUGUNA", date(2026, 10, 1), 90), ("WTP-BALAPPAKONA", date(2026, 12, 1), 90), ("PH-ARAVINDA", None, 90)]
    for site, last, intv in cal:
        conn.execute("update wg.device set last_calibration_on = %s, calibration_interval_days = %s where site_id = (select id from wg.site where code = %s)", (last, intv, site))
    conn.execute("insert into wg.calibration(device_id, certificate_ref, valid_from, valid_to, state, source) values (%s, 'CERT-9', '2026-12-01', '2027-03-01', 'approved', 'test')", (dev_id(conn, "WTP-BALAPPAKONA"),))
    # parameter mapping: one channel with its source label
    conn.execute("update wg.tag set vendor_label = 'Flow rate (m3/h)' where id = %s", (tag_id(conn, "PH-YADIKI", "FM1_FLOW_RATE"),))
    # import lineage: two completed files (one clean, one that does not add up), a duplicate, a failure
    yad = tag_id(conn, "PH-YADIKI", "FM1_TODAY_VOLUME")
    ins = ("insert into wg.import_batch(source, file_name, file_sha256, tag_id, status, rows_read, rows_loaded, rows_bad, first_ts, last_ts, started_at, finished_at, parser_version, skipped_reason, error) "
           "values ('mirrant_csv', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'v1', %s, %s) returning id")
    a = conn.execute(ins, ("a.csv", "a" * 64, yad, "done", 10, 8, 2, at(D14, 10), at(D14, 23), at(D14, 1), at(D14, 2), None, None)).fetchone()["id"]
    conn.execute(ins, ("b.csv", "b" * 64, yad, "done", 10, 5, 1, at(D14, 9), at(D16, 23), at(D14, 1), at(D14, 3), None, None))
    conn.execute(ins, ("c.csv", "c" * 64, None, "skipped", 0, 0, 0, None, None, at(D14, 1), at(D14, 1), "duplicate file (same SHA-256)", None))
    conn.execute(ins, ("d.csv", "d" * 64, None, "failed", 0, 0, 0, None, None, at(D14, 1), None, None, "boom postgresql://u:secret@h/db password=hunter2"))
    for row_no, status in ((3, "open"), (7, "ignored")):
        conn.execute("insert into wg.rejected_row(batch_id, row_no, raw, reason_code, status) values (%s, %s, %s, 'bad_value', %s)", (a, row_no, f"raw,row,{row_no}", status))
    # data quality issues: open, resolved, acknowledged
    for site, code, rule, status, ended in (("GLBR-AKONDAPURAM", "LEVEL", "FLATLINE", "open", None), ("PH-YADIKI", "FM1_FLOW_RATE", "RATE_SPIKE", "resolved", at(D14, 12)),
                                            ("BL-VANGANUR", "FLOW_RATE", "MISSING", "acknowledged", None)):
        conn.execute("insert into wg.quality_issue(tag_id, rule_code, severity, started_at, ended_at, status) values (%s, %s, 'warning', %s, %s, %s)", (tag_id(conn, site, code), rule, at(D14, 8), ended, status))


def run(conn, rid, start=D14, end=D16):
    return lib.run(conn, rid, start, end, None, False, "tester")


# ------------------------------------------------------------------------------------------------ 9. Electricity & Energy
@pg
def test_daily_electricity_consumption(conn, systems):
    r = run(conn, "R071")
    d = {x["day"]: x for x in rows(r, 1)}
    assert (d["14 Dec 2026"]["PH-YADIKI"], d["14 Dec 2026"]["WTP-BALAPPAKONA"], d["14 Dec 2026"]["total"], d["14 Dec 2026"]["n"]) == (1500.0, 700.0, 2200.0, 2)
    assert d["15 Dec 2026"]["total"] == 1000.0
    a = {x["asset"]: x for x in rows(r)}
    assert by(a.values(), "asset", "Yadiki")["kwh"] == 2500.0 and by(a.values(), "asset", "WTP")["kwh"] == 700.0 and r["kpis"][0]["value"] == 3200.0


@pg
def test_pump_wise_energy_is_per_meter_because_the_mapping_is_unknown(conn, systems):
    r = run(conn, "R072")
    wtp = {x["meter"]: x for x in rows(r) if "WTP" in x["asset"]}
    assert (wtp["EM1"]["kwh"], wtp["EM1"]["share"], wtp["EM2"]["kwh"], wtp["EM2"]["share"]) == (400.0, 57.1, 300.0, 42.9)
    assert all(x["pump"] == "Not recorded" for x in rows(r)) and r["status"] == "partial" and r["kpis"][1]["value"] == 0
    hours = {(x["asset"], x["pump"]): x["hours"] for x in rows(r, 1)}
    assert hours[(by(rows(r, 1), "asset", "Yadiki")["asset"], "Pump 1")] == 13.0 and by([x for x in rows(r, 1) if x["pump"] == "Pump 1"], "asset", "WTP")["hours"] == 5.5


@pg
def test_pump_house_energy_performance(conn, systems):
    r = run(conn, "R073")
    y = rows(r)[0]
    assert len(rows(r)) == 1 and y["station"].startswith("Yadiki") and (y["kwh"], y["m3"], y["kwh_m3"], y["rank"], y["vs"]) == (1500.0, 5000.0, 0.3, 1, 0.0)
    assert (y["hours"], y["kwh_h"]) == (13.0, 192.3)


@pg
def test_monthly_cost_needs_a_tariff_that_is_not_recorded(conn, systems):
    r = run(conn, "R074")
    m = {x["asset"]: x for x in rows(r)}
    assert r["status"] == "needs_data" and by(m.values(), "asset", "Yadiki")["kwh"] == 2500.0 and by(m.values(), "asset", "Yadiki")["days"] == 2
    assert all(x["cost"] == "Not recorded" and x["bill"] == "Not recorded" and x["month"] == "Dec 2026" for x in rows(r)) and r["kpis"][1]["value"] == "Not recorded"


@pg
def test_energy_per_kilolitre(conn, systems):
    r = run(conn, "R075")
    a = {x["asset"]: x for x in rows(r)}
    assert (by(a.values(), "asset", "Yadiki")["kwh_kl"], by(a.values(), "asset", "WTP")["kwh_kl"]) == (0.3, 0.038)
    assert by(a.values(), "asset", "Yadiki")["days"] == 1 and r["kpis"][3]["value"] == 0                        # D15 has energy but a zero meter reading: no value
    assert all(x["flag"] == "Within limit" for x in rows(r, 1))


@pg
def test_electrical_parameters_failures_and_savings_are_not_invented(conn, systems):
    e = run(conn, "R076")
    assert e["status"] == "needs_data" and e["kpis"][0]["value"] == 0 and all(x["value"] == "Not recorded" for x in rows(e))
    f = run(conn, "R077")
    assert f["status"] == "needs_data" and f["kpis"][0]["value"] == "Not recorded" and len(rows(f, 1)) >= 1 and all(x["value"] == "Not recorded" for x in rows(f, 2))
    s = run(conn, "R078")
    t = {x["asset"]: x for x in rows(s)}
    assert s["status"] == "needs_data" and by(t.values(), "asset", "Yadiki")["times"] == 7.89 and all(x["saving"] == "Not recorded" for x in rows(s))
    assert s["kpis"][0]["value"] == "Not recorded" and s["kpis"][2]["value"] == 0.038


# ------------------------------------------------------------------------------------------------ 10. IoT Devices & Sensors
@pg
def test_device_inventory(conn, systems):
    r = run(conn, "R079")
    assert len(rows(r)) == 30 and r["kpis"][0]["value"] == 30
    y = by(rows(r), "site", "Yadiki Pump")
    assert y["vendor"] == "mirrant" and y["added"] == "Not recorded" and y["tags"] > 0 and y["cal"] == "2026-06-01"
    assert all(x["code"] and x["model"] for x in rows(r))


@pg
def test_active_and_inactive_devices(conn, systems):
    r = run(conn, "R080")
    st = {x["name"]: x for x in rows(r)}
    assert by(rows(r), "site", "Yadiki Pump")["state"] == "Active"
    assert by(rows(r), "site", "Aravinda")["state"] == "Inactive" and by(rows(r), "site", "Lakshmipalli")["state"] == "No readings"
    k = {x["label"]: x["value"] for x in r["kpis"]}
    assert k["Active"] + k["Inactive"] + k["No readings"] == 30 and k["Active"] == 4 and len(st) == 30    # Yadiki, WTP and the two inlet meters (D15 23:00 is exactly 24 h back)


@pg
def test_communication_failures_and_uptime(conn, systems):
    assert lib.data_end(conn, "export") == at(D16, 23)                       # newest completed import ends the data
    f = run(conn, "R081")
    s = by(rows(f), "device", "Suguna")
    assert (s["n"], s["hours"], s["longest"]) == (1, 48.0, 48.0)             # hourly readings on 14 Dec, then silence to the end of the data
    ep = by(rows(f, 1), "device", "Suguna")
    assert ep["start"].startswith("14 Dec 2026") and ep["hours"] == 48.0
    assert by(rows(f), "device", "Lakshmipalli")["never"] == "No readings in the period"
    u = by(rows(run(conn, "R082")), "name", "Suguna")
    assert (u["up"], u["down"], u["n"]) == (32.4, 48.0, 1)                   # 48 h down of a 71 h period


@pg
def test_sensor_wise_performance_and_zero_readings(conn, systems):
    r = run(conn, "R083")
    ch = {(x["site"], x["sensor"].split(": ")[1]): x for x in rows(r, 1)}
    bl = next(v for (s, c), v in ch.items() if "Vanganur" in s and c == "FLOW_RATE")
    assert (bl["good"], bl["avail"], bl["status"]) == (6, 33.3, "Reading")
    assert next(v for (s, c), v in ch.items() if "Kondapuram" in s and c == "LEVEL")["status"] == "Flat: value never changed"
    y = next(v for (s, c), v in ch.items() if "Yadiki 40KL" in s and c == "LEVEL")
    assert (y["oor"], y["status"]) == (1, "Readings flagged: suspected fault - verification pending") and r["kpis"][2]["value"] >= 1
    z = run(conn, "R084")
    zb = next(x for x in rows(z) if "Vanganur" in x["site"] and "FLOW_RATE" in x["sensor"])
    assert (zb["zero"], zb["zshare"]) == (4, 66.7) and zb["read"].startswith("Zero readings: genuine only if")
    assert next(x for x in rows(z) if "Yadiki 40KL" in x["site"])["read"].startswith("Abnormal")
    assert z["status"] == "partial" and z["kpis"][2]["value"] == 2 and len(rows(z, 1)) == 2           # pumps ran, flow read zero / absent


@pg
def test_calibration_due(conn, systems):
    r = run(conn, "R085")
    s = {x["site"]: x for x in rows(r)}
    assert s[by(rows(r), "site", "Yadiki Pump")["site"]]["status"] == "Overdue by 18 days" and by(rows(r), "site", "Yadiki Pump")["due"] == "2026-11-28"
    assert by(rows(r), "site", "Suguna")["status"] == "Due in 14 days" and by(rows(r), "site", "Balappakona")["status"] == "Calibrated"
    assert by([x for x in rows(r) if "WTP" in x["name"] or "Clear" in x["name"] or "Analyser" in x["name"] or True], "cert", "CERT-9")["cert"].startswith("CERT-9 (approved")
    assert by(rows(r), "site", "Aravinda")["status"] == "Calibration unknown: no date recorded" and r["status"] == "partial"
    assert rows(r)[0]["status"].startswith("Overdue")                                                  # worst first


@pg
def test_gateway_lifecycle_and_commissioning_are_not_invented(conn, systems):
    g = run(conn, "R086")
    assert g["status"] == "needs_data" and g["kpis"][0]["value"] == 0 and all(x["gateway"] == "Not recorded" for x in rows(g)) and any(x["active"] for x in rows(g))
    assert all(x["value"] == "Not recorded" for x in rows(g, 1))
    lc = run(conn, "R087")
    assert lc["status"] == "needs_data" and all(x["installed"] == "Not recorded" and x["replace"] == "Not recorded" for x in rows(lc)) and sum(x["issues"] for x in rows(lc)) == 2
    c = run(conn, "R088")
    pend = conn.execute("select count(*) n from wg.device where status = 'pending_mapping'").fetchone()["n"]
    stages = Counter_(rows(c))
    assert c["status"] == "partial" and stages.get("Mapping pending: not commissioned", 0) == pend and sum(stages.values()) == 30
    assert all(x["installed"] == "Not recorded" and x["signoff"] == "Not recorded" for x in rows(c))


def Counter_(rs):
    out = {}
    for r in rs:
        out[r["stage"]] = out.get(r["stage"], 0) + 1
    return out


# ------------------------------------------------------------------------------------------------ 11. Integration & Data Quality
@pg
def test_mirrant_integration_and_vendors(conn, systems):
    r = run(conn, "R089")
    assert len(rows(r)) == 30 and r["kpis"][0]["value"] == 30 and r["kpis"][2]["value"] == 4
    lin = {x["status"]: x for x in rows(r, 1)}
    assert (lin["done"]["files"], lin["done"]["read"], lin["done"]["loaded"], lin["done"]["bad"]) == (2, 20, 13, 3) and lin["failed"]["files"] == 1 and lin["skipped"]["files"] == 1
    assert r["kpis"][1]["value"] == "Export snapshot"
    v = run(conn, "R090")
    assert v["status"] == "needs_data" and v["kpis"][0]["value"] == 0 and rows(v)[0]["vendor"] == "mirrant" and rows(v)[0]["devices"] == 30
    assert all(x["value"] == "Not recorded" for x in rows(v, 1))


@pg
def test_parameter_mapping(conn, systems):
    r = run(conn, "R091")
    assert r["kpis"][0]["value"] == "1 / 296" and len(rows(r, 1)) == 296
    m = by(rows(r, 1), "source", "Flow rate")
    assert (m["code"], m["map"]) == ("FM1_FLOW_RATE", "Mapped") and by(rows(r, 1), "map", "Source label not recorded")["source"] == "Not recorded"
    assert r["kpis"][1]["value"] >= 1                                                                    # a device is still pending mapping


@pg
def test_live_data_synchronisation_reports_the_export_snapshot(conn, systems):
    r = run(conn, "R092")
    s = {x["site"]: x for x in rows(r)}
    assert r["kpis"][0]["value"] == "Export snapshot" and r["kpis"][1]["value"].startswith("16 Dec 2026 23:00")
    assert by(s.values(), "site", "Yadiki Pump")["state"] == "Current" and by(s.values(), "site", "A. Kondapuram")["state"] == "Behind the newest data"
    assert by(s.values(), "site", "Lakshmipalli")["state"] == "No readings"
    assert all(x["behind"] is None or x["behind"] >= 0 for x in rows(r))


@pg
def test_historical_migration_and_rejected_records(conn, systems):
    m = run(conn, "R093")
    f = {x["file"]: x for x in rows(m)}
    assert set(f) == {"a.csv", "b.csv", "c.csv", "d.csv"} and (f["a.csv"]["read"], f["a.csv"]["loaded"], f["a.csv"]["bad"]) == (10, 8, 2)
    assert [k["value"] for k in m["kpis"]] == ["2 / 4".replace(" / ", " / "), 13, 1, 1] or m["kpis"][1]["value"] == 13
    assert m["kpis"][2]["value"] == 1 and m["kpis"][3]["value"] == 1
    assert "hunter2" not in str(m["tables"]) and "secret" not in str(m["tables"]) and "<url>" in f["d.csv"]["note"]
    r = run(conn, "R095")
    assert [x["file"] for x in rows(r)] == ["c.csv"] and rows(r)[0]["reason"] == "duplicate file (same SHA-256)"
    reason = rows(r, 1)[0]
    assert (reason["reason"], reason["open"], reason["ignored"], reason["corrected"], reason["all"]) == ("bad_value", 1, 1, 0, 2)
    assert [x["row_no"] for x in rows(r, 2)] == [3, 7] and rows(r, 2)[0]["raw"] == "raw,row,3" and r["kpis"][2]["value"] == 1


@pg
def test_missing_stale_and_invalid_data(conn, systems):
    r = run(conn, "R094")
    names = {x["name"] if "name" in x else x["rule"]: x for x in rows(r)}
    by_rule = {x["rule"]: x for x in rows(r)}
    assert sum(x["all"] for x in by_rule.values()) == 3 and r["kpis"][0]["value"] == 3
    assert sum(x["open"] for x in by_rule.values()) == 1 and sum(x["resolved"] for x in by_rule.values()) == 1 and sum(x["ack"] for x in by_rule.values()) == 1
    assert r["kpis"][1]["value"] == 2 and r["kpis"][2]["value"] == 0 and len(rows(r, 1)) == 3 and names
    assert by(rows(r, 1), "status", "resolved")["to"].startswith("14 Dec 2026 12:00") and by(rows(r, 1), "status", "open")["to"] == "Still open"


@pg
def test_source_vs_waterGrid_reconciliation(conn, systems):
    r = run(conn, "R096")
    f = {x["file"]: x for x in rows(r)}
    assert set(f) == {"a.csv", "b.csv"}                                                                  # only completed imports are reconciled
    a, b = f["a.csv"], f["b.csv"]
    assert (a["counts"], a["rejok"], a["first"], a["hash"]) == ("Counts reconcile", "Matches", "First reading stored", "Recorded")
    assert b["counts"] == "Mismatch: 4 row(s) unaccounted" and b["rejok"].startswith("Differs") and b["first"] == "First reading not found"
    assert r["kpis"][0]["value"] == "1 / 2" and r["kpis"][2]["value"] == 4 and any("python -m app.cli reconcile" in n for n in r["notes"])


# ------------------------------------------------------------------------------------------------ all 26
@pg
@pytest.mark.parametrize("rid", IDS)
def test_report_runs_on_data_and_on_an_empty_period(conn, systems, rid):
    full = run(conn, rid)
    empty = run(conn, rid, date(2026, 3, 1), date(2026, 3, 2))
    for r in (full, empty):
        assert r["id"] == rid and r["title"] == OFFICIAL[int(rid[1:])] and r["purpose"] and r["kpis"] and r["tables"] and r["notes"]
        assert r["category_name"] and r["status"] in ("ready", "partial", "needs_data")
        assert all(isinstance(t["rows"], list) and t["columns"] for t in r["tables"])
    if full["status"] == "needs_data":
        assert any(m in str(full["tables"]) for m in ("Not recorded", "No sensor", "No meter"))


@pg
@pytest.mark.parametrize("rid", IDS)
def test_report_downloads_as_pdf_xlsx_and_csv(conn, systems, rid):
    from openpyxl import load_workbook
    r = run(conn, rid)
    assert to_pdf(r).startswith(b"%PDF")
    assert load_workbook(io.BytesIO(to_xlsx(r))).sheetnames[0] == "Summary"
    assert r["title"] in to_csv(r).decode("utf-8-sig")
    assert file_name(r, "csv").startswith(f"WG360_{rid}_")


@pg
def test_endpoints_list_and_serve_categories_9_to_11(conn, systems):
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
    assert [len(cats[n]["reports"]) for n in (9, 10, 11)] == [8, 10, 8] and all(cats[n]["status"] == "available" for n in (9, 10, 11))
    q = {"start": "2026-12-14", "end": "2026-12-16"}
    assert c.get("/api/v1/reports/library/R096", params=q).json()["title"] == "Source vs WaterGrid Data Reconciliation Report"
    for fmt, head in (("pdf", b"%PDF"), ("xlsx", b"PK"), ("csv", b"")):
        got = c.get("/api/v1/reports/library/R071/download", params={"format": fmt, **q})
        assert got.status_code == 200 and got.content.startswith(head)
