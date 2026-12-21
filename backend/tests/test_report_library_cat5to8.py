"""Categories 5-8 (Water Quality, Pump Houses, Reservoirs, Distribution): 38 reports against a real Postgres with known readings."""

import io
import os
from datetime import date, datetime

import pytest

from app.services import report_library as lib
from app.services.report_writers import file_name, to_csv, to_pdf, to_xlsx
from tests.test_report_library_wtp import D14, D15, D16, IST, conn, plant, put  # noqa: F401  (fixtures)

IDS = [f"R{n:03d}" for n in range(33, 71)]
URL = os.getenv("TEST_DATABASE_URL")
pg = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")


OFFICIAL = {  # S.No. and name from the Master Reports Module PDF
    33: "Raw Water Quality Report", 34: "Treated Water Quality Report", 35: "pH Monitoring Report", 36: "Turbidity Monitoring Report",
    37: "Residual Chlorine Monitoring Report", 38: "Water Quality Parameter Compliance Report", 39: "Laboratory Water Testing Report",
    40: "Water Contamination Risk & Incident Report", 41: "Water Quality Retesting & Restoration Report", 42: "Water Quality Sampling & Calibration Report",
    43: "Pump-wise Operating Status Report", 44: "Pump Running Hours Report", 45: "Pump Start & Stop Frequency Report", 46: "Pump Trip & Shutdown Report",
    47: "Pump Discharge Flow Report", 48: "Pump Suction & Discharge Pressure Report", 49: "Pump Hydraulic Efficiency Report",
    50: "Pump Vibration & Condition Monitoring Report", 51: "Motor & Bearing Temperature Report", 52: "Pump Operating Status vs Actual Delivery Report",
    53: "Reservoir Water Level Report", 54: "Reservoir Storage Volume Report", 55: "Reservoir Capacity Utilisation Report", 56: "Reservoir Inflow & Outflow Report",
    57: "Reservoir Overflow Report", 58: "Low Water Level & Dry Tank Report", 59: "Reservoir Filling & Depletion Report", 60: "Reservoir Water Balance Report",
    61: "Bulk Water Distribution Report", 62: "Branch Pipeline Flow Report", 63: "Pipeline Pressure Monitoring Report", 64: "Flow Meter Performance Report",
    65: "Transmission & Distribution Water Balance Report", 66: "Suspected Pipeline Leakage Report", 67: "Minimum Night Flow Analysis Report",
    68: "Valve Operation & Condition Report", 69: "Tail-End Water Supply Report", 70: "Leakage Repair & Water Recovery Report",
}
PURPOSE = {  # a sample of purposes, checked against the PDF wording
    33: "Monitor raw water quality parameters", 46: "Track pump trips and unexpected shutdowns", 58: "Identify critically low storage conditions",
    66: "Identify potential leakage locations", 70: "Measure improvements after confirmed leakage repairs",
}


def test_all_38_reports_use_the_official_names_and_honest_statuses():
    cats = {c["no"]: c for c in lib.library()["categories"]}
    assert [len(cats[n]["reports"]) for n in (5, 6, 7, 8)] == [10, 10, 8, 10]
    assert all(cats[n]["status"] == "available" for n in range(1, 12)) and cats[12]["status"] == "planned"
    got = {int(r["id"][1:]): r for n in (5, 6, 7, 8) for r in cats[n]["reports"]}
    assert {k: v["name"] for k, v in got.items()} == OFFICIAL
    assert all(got[k]["purpose"] == v for k, v in PURPOSE.items())
    status = {k: v["status"] for k, v in got.items()}
    assert [f"R{k:03d}" for k, s in status.items() if s == "needs_data"] == ["R039", "R041", "R049", "R050", "R051", "R054", "R055", "R056", "R060", "R063", "R068", "R069", "R070"]
    assert [f"R{k:03d}" for k, s in status.items() if s == "partial"] == ["R040", "R042", "R046", "R048", "R052", "R057", "R065", "R066", "R067"]
    assert sum(s == "ready" for s in status.values()) == 16
    assert all(v["needs"] for v in got.values() if v["status"] != "ready"), "every report that is not ready must say what data is missing"
    assert lib.library()["implemented"] == 96


def puts(conn, site, tag, day, hh, value, mm=0, q=0):
    num = conn.execute("select t.num from wg.tag t join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id where s.code = %s and t.code = %s",
                       (site, tag)).fetchone()["num"]
    conn.execute("insert into wg.observation(tag_num, ts, value, quality) values (%s, %s, %s, %s)",
                 (num, datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST), value, q))


@pytest.fixture
def network(conn, plant):  # noqa: F811
    # pump house with full signals
    for h, v in ((10, 2000.0), (23, 5000.0)):
        puts(conn, "PH-YADIKI", "FM1_TODAY_VOLUME", D14, h, v)
    puts(conn, "PH-YADIKI", "EM1_DAILY_KWH", D14, 23, 1500.0)
    puts(conn, "PH-YADIKI", "P1_TODAY_RUN_HOURS", D14, 23, 8.0)
    puts(conn, "PH-YADIKI", "P1_STATUS", D14, 6, 1.0)
    puts(conn, "PH-YADIKI", "P1_STATUS", D14, 14, 0.0)
    for h, v in ((8, 3.0), (9, 5.0), (10, 0.0)):
        puts(conn, "PH-YADIKI", "PT1", D14, h, v)
    for h, v in ((8, 200.0), (9, 100.0), (10, 0.0)):
        puts(conn, "PH-YADIKI", "FM1_FLOW_RATE", D14, h, v)
    puts(conn, "PH-YADIKI", "SUMP_LEVEL", D14, 8, 0.2)
    puts(conn, "PH-YADIKI", "SUMP_LEVEL", D14, 12, 1.0)
    puts(conn, "PH-YADIKI", "P1_TODAY_RUN_HOURS", D15, 23, 5.0)             # pumps ran but the meter read zero
    puts(conn, "PH-YADIKI", "FM1_TODAY_VOLUME", D15, 23, 0.0)
    puts(conn, "PH-YADIKI", "FM1_TODAY_VOLUME", D16, 23, 1000.0)            # flow but no pump hours
    puts(conn, "PH-YADIKI", "P1_TODAY_RUN_HOURS", D16, 23, 0.0)
    puts(conn, "PH-ARAVINDA", "DAILY_VOLUME", D14, 23, 700.0)               # flow-meter-only station
    # treated turbidity: one period above 1 NTU (the low chlorine and bad pH periods are already in the plant data)
    put(conn, "DEV-MA262FM_D1", "TURBIDITY", D14, 10, 2.0)
    put(conn, "DEV-MA262FM_D1", "TURBIDITY", D14, 10, 0.4, mm=5)
    # reservoirs
    for h, v in ((8, 1.0), (9, 1.3), (12, 2.0), (16, 1.5)):
        puts(conn, "GLBR-YADIKI40KL", "LEVEL", D14, h, v)
    for m in range(25):
        puts(conn, "GLBR-AKONDAPURAM", "LEVEL", D14, 1, 0.01, m)            # sensor stuck
    puts(conn, "GLBR-BALAPPAKONA", "LEVEL", D14, 8, 1.0)
    puts(conn, "GLBR-BALAPPAKONA", "LEVEL", D14, 10, 3.1)
    puts(conn, "GLBR-BALAPPAKONA", "LEVEL", D14, 10, 2.0, 5)
    puts(conn, "GLBR-TURKAPALLI", "LEVEL", D14, 8, 0.1)
    puts(conn, "GLBR-TURKAPALLI", "LEVEL", D14, 8, 1.0, 5)
    # distribution
    for site, v in (("IND-SUGUNA", 1000.0), ("IND-ARJAS", 2000.0), ("HSG-TIDCO", 500.0), ("MUN-NANDALAPADU", 600.0), ("OFF-GANNEVARIPALLI", 200.0),
                    ("BL-VANGANUR", 300.0), ("TM-SAJJALADINNE", 9000.0)):
        puts(conn, site, "DAILY_VOLUME", D14, 23, v)
    for h in range(24):                                                      # a full day of hourly volumes with a low night
        puts(conn, "IND-SUGUNA", "HOURLY_VOLUME", D14, h, 40.0 if h in (1, 2, 3) else 100.0)
    puts(conn, "IND-ARJAS", "HOURLY_VOLUME", D14, 10, 150.0)
    puts(conn, "HSG-TIDCO", "HOURLY_VOLUME", D14, 11, 50.0)
    for h, mm, v in ((8, 55, 100.0), (9, 0, 0.0), (9, 10, 0.0), (9, 20, 0.0), (9, 30, 0.0), (9, 40, 100.0)):      # 40 minutes of zero flow
        puts(conn, "BL-VANGANUR", "FLOW_RATE", D14, h, v, mm)
    puts(conn, "BL-VANGANUR", "TOTALIZER", D14, 8, 100.0)
    puts(conn, "BL-VANGANUR", "TOTALIZER", D14, 9, 50.0)                      # a totaliser must never fall
    # alerts and incidents
    wtp = conn.execute("select id from wg.site where code = 'WTP-BALAPPAKONA'").fetchone()["id"]
    res = conn.execute("select id from wg.site where code = 'GLBR-TURKAPALLI'").fetchone()["id"]
    at = datetime(2026, 12, 14, 9, tzinfo=IST)
    conn.execute("insert into wg.alert(rule_code, fingerprint, severity, message, started_at, raised_at, site_id, worst_value) values "
                 "('TURBIDITY_HIGH', 't186a', 'warning', 'Turbidity 6.2 NTU', %s, %s, %s, 6.2), ('RESERVOIR_LOW', 't186b', 'info', 'Level low', %s, %s, %s, 0.1)", (at, at, wtp, at, at, res))
    conn.execute("insert into wg.incident(title, severity, reported_by, site_id, category, created_at) values "
                 "('Muddy water at clear outlet', 'high', 'tester', %s, 'water_quality', %s), "
                 "('Pipeline leak at Vanganur', 'medium', 'tester', %s, 'supply', %s)", (wtp, at, res, at))


def run(conn, rid, start=D14, end=D16, sample=False):
    return lib.run(conn, rid, start, end, None, sample, "tester")


def rows(res, i=0):
    return res["tables"][i]["rows"]


def by(rs, key, text):
    return next(x for x in rs if text in x[key])


# ------------------------------------------------------------------------------------------------ 5. Water Quality & Safety
@pg
def test_raw_and_treated_water_quality(conn, network):
    raw = rows(run(conn, "R033"))[0]
    assert (raw["t_lo"], raw["t_avg"], raw["t_hi"]) == (10.0, 15.0, 20.0)
    t = rows(run(conn, "R034"))[0]
    assert (t["ph_lo"], t["ph_av"], t["ph_hi"]) == (7.2, 8.1, 9.0)
    assert (t["t_lo"], t["t_av"], t["t_hi"]) == (0.3, 0.8, 2.0)
    assert (t["c_lo"], t["c_av"], t["c_hi"]) == (0.6, 0.7, 0.8)


@pg
def test_ph_turbidity_and_chlorine_monitoring(conn, network):
    ph = rows(run(conn, "R035"))[0]
    assert (ph["lo"], ph["hi"], ph["out"], ph["pct"]) == (7.2, 9.0, 1, 50.0)
    r = run(conn, "R036")
    eps = rows(r, 1)
    assert len(eps) == 1 and eps[0]["peak"] == 2.0 and eps[0]["hours"] == 0.08 and eps[0]["level"].startswith("Above 1 NTU")
    assert by(rows(r), "day", "14 Dec")["max"] == 2.0 and r["kpis"][1]["value"] == 1
    c = run(conn, "R037")
    d14, d15, d16 = rows(c)[:3]
    assert (d14["min"], d14["max"], d14["verdict"]) == (0.6, 0.8, "Meets 0.2 mg/L minimum")
    assert d15["implausible"] == 1 and d15["verdict"] == "Verification pending: 1 implausible reading(s) excluded; 1 of 1 other readings below 0.2 mg/L"
    assert d16["avg"] is None and d16["verdict"] == "Suspected sensor fault - verification pending"      # a flagged 99 mg/L is never averaged


@pg
def test_parameter_compliance_with_exceedance_log(conn, network):
    r = run(conn, "R038")
    p = {x["param"]: x for x in rows(r)}
    assert (p["pH"]["n"], p["pH"]["out"], p["pH"]["pct"]) == (2, 1, 50.0)
    assert p["Turbidity"]["n"] == 5 and p["Turbidity"]["out"] == 1
    assert (p["Residual chlorine"]["n"], p["Residual chlorine"]["out"], p["Residual chlorine"]["pct"]) == (3, 1, 66.7)
    log = {x["param"]: x for x in rows(r, 2)}
    assert set(log) == {"pH", "Turbidity (NTU)", "Residual chlorine (mg/L)"}
    assert (log["pH"]["worst"], log["Turbidity (NTU)"]["worst"], log["Residual chlorine (mg/L)"]["worst"]) == (9.0, 2.0, 0.1)


@pg
def test_lab_testing_and_retesting_are_not_invented(conn, network):
    lab = run(conn, "R039")
    assert lab["status"] == "needs_data" and lab["kpis"][0]["value"] == 0
    assert all(x["lab"] == "Not recorded" and x["field"] == "Not recorded" for x in rows(lab) + rows(lab, 1))
    rt = run(conn, "R041")
    inc = rows(rt)
    assert rt["status"] == "needs_data" and [i["title"] for i in inc] == ["Muddy water at clear outlet"]
    assert inc[0]["approved"] == "Not approved" and inc[0]["retest"] == "Not recorded" and rt["kpis"][3]["value"] == 0
    assert all(x["value"] == "Not recorded" for x in rows(rt, 1))


@pg
def test_contamination_risk_separates_suspected_from_confirmed(conn, network):
    r = run(conn, "R040")
    assert r["status"] == "partial" and rows(r)[0]["worst"] == 6.2 and [i["title"] for i in rows(r, 1)] == ["Muddy water at clear outlet"]
    assert len(rows(r, 2)) == 3 and r["kpis"][3]["value"] == 3                                  # pH, turbidity and chlorine periods
    assert all(x["value"] == "Not recorded" for x in rows(r, 3))


@pg
def test_sampling_and_calibration_report_uses_real_sensor_counts(conn, network):
    s = run(conn, "R042")
    cl = by(rows(s), "sensor", "CHLORINE")
    assert cl["oor"] == 1 and cl["status"] == "Reading, with fault flags" and len(rows(s)) == 5 and s["status"] == "partial"
    assert {x["item"] for x in rows(s, 1)} >= {"Sampling schedule and coverage", "Last calibration date"} and all(x["value"] == "Not recorded" for x in rows(s, 1))


# ------------------------------------------------------------------------------------------------ 6. Pump Houses & IPS
@pg
def test_pump_status_hours_and_starts(conn, network):
    st = by([x for x in rows(run(conn, "R043")) if x["days"]], "station", "Yadiki")
    assert (st["state"], st["hours"], st["days"], st["share"]) == ("OFF", 13.0, 3, 18.1)
    h = run(conn, "R044")
    y = next(x for x in rows(h) if x["days"])
    assert (y["hours"], y["starts"], y["days"]) == (13.0, 1, 2) and y["life"] is None            # no lifetime counter was recorded
    assert [(m["month"], m["hours"]) for m in rows(h, 1) if m["hours"]] == [("Dec 2026", 13.0)]
    s = next(x for x in rows(run(conn, "R045")))
    assert (s["starts"], s["days"], s["avg"], s["max"], s["per_start"]) == (1, 1, 1.0, 1, 13.0)


@pg
def test_pump_trips_flow_and_pressure(conn, network):
    r = run(conn, "R046")
    assert r["status"] == "partial" and r["kpis"][2]["value"] == 1 and rows(r, 1)[0]["trips"] == 1 and all(x["value"] == "Not recorded" for x in rows(r, 2))
    f = {x["station"]: x for x in rows(run(conn, "R047"))}
    y, a = by(f.values(), "station", "Yadiki"), by(f.values(), "station", "Aravinda")
    assert (y["m3"], y["f_avg"], y["f_max"]) == (6000.0, 150.0, 200.0)                         # zero readings do not pull the average down
    assert a["m3"] == 700.0 and a["f_avg"] is None
    pr = run(conn, "R048")
    y = rows(pr)[0]
    assert pr["status"] == "partial" and (y["avg"], y["max"], y["suction"]) == (4.0, 5.0, "Not recorded") and pr["kpis"][2]["value"] == 0


@pg
def test_efficiency_vibration_and_temperature_are_not_invented(conn, network):
    e = run(conn, "R049")
    assert e["status"] == "needs_data" and all(x["eff"] == "Not recorded" and x["curve"] == "Not recorded" for x in rows(e))
    assert by(rows(e), "station", "Yadiki")["kwh_m3"] == 0.3
    v = run(conn, "R050")
    assert all(x["vib"] == "Not recorded" and x["limit"] == "Not recorded" for x in rows(v)) and by([x for x in rows(v) if x["hours"]], "station", "Yadiki")["hours"] == 13.0
    t = run(conn, "R051")
    assert t["status"] == "needs_data" and t["kpis"][0]["value"] == 0 and all(x["value"] == "Not recorded" for x in rows(t))


@pg
def test_status_vs_delivery_mismatches(conn, network):
    r = run(conn, "R052")
    f = {x["day"]: x["finding"] for x in rows(r)}
    assert f["15 Dec 2026"] == "Pumps ran but the flow meter read zero" and f["16 Dec 2026"].startswith("Flow measured but the pumps show no running hours")
    assert r["status"] == "partial"


# ------------------------------------------------------------------------------------------------ 7. Reservoirs & Storage Tanks
@pg
def test_reservoir_level_report(conn, network):
    r = run(conn, "R053")
    s = {x["name"]: x for x in rows(r)}
    y = next(v for k, v in s.items() if "Yadiki 40KL" in k)
    assert (y["lo"], y["avg"], y["hi"], y["n"], y["status"]) == (1.0, 1.45, 2.0, 4, "Reporting")
    assert next(v for k, v in s.items() if "Kondapuram" in k)["status"].startswith("Suspected stuck sensor")
    assert sum(v["status"].startswith("No readings") for v in s.values()) == 4
    assert any(x["avg"] == 1.45 for x in rows(r, 1) if x["day"] == "14 Dec 2026")


@pg
def test_storage_volume_capacity_and_flows_are_not_invented(conn, network):
    v = run(conn, "R054")
    assert v["status"] == "needs_data" and all(x["shape"] == "Not recorded" and x["vol"] == "Not recorded" for x in rows(v))
    assert by(rows(v), "name", "Yadiki 40KL")["avg"] == 1.45
    c = run(conn, "R055")
    assert all(x["cap"] == "Not recorded" and x["util"] == "Not recorded" for x in rows(c))
    i = run(conn, "R056")
    assert all(x["inlet"] == "No meter" and x["vol"] == "Not recorded" for x in rows(i))
    b = run(conn, "R060")
    assert b["status"] == "needs_data" and all(x["diff"] == "Not recorded" and x["inflow"] == "Not recorded" for x in rows(b))
    assert by(rows(b), "name", "Yadiki 40KL")["change_m"] == 0.5


@pg
def test_overflow_report(conn, network):
    r = run(conn, "R057")
    ev = rows(r)
    assert [(e["name"], e["peak"], e["hours"], e["loss"]) for e in ev] == [("Balappakona GLBR", 3.1, 0.08, "Not recorded")]
    lim = {x["name"]: x for x in rows(r, 1)}
    assert lim["Balappakona GLBR"]["status"] == "Assessed" and lim["Balappakona GLBR"]["limit"] == "2.9 m"
    assert by(lim.values(), "name", "Yadiki 40KL")["status"] == "No overflow level set"
    assert r["status"] == "partial" and r["kpis"][1]["value"] == 1


@pg
def test_low_level_and_dry_tank_report(conn, network):
    r = run(conn, "R058")
    ev = rows(r)
    assert [(e["name"], e["lowest"], e["hours"]) for e in ev] == [("Turkapalli GLBR", 0.1, 0.08)]
    s = {x["name"]: x["status"] for x in rows(r, 1)}
    assert s["A. Kondapuram GLBR"].startswith("Suspected stuck sensor") and s["Yadiki 40KL GLBR"] == "Above the low-level limit" and s["Turkapalli GLBR"] == "Below the low-level limit"
    assert not any("Kondapuram" in e["name"] for e in ev), "a stuck sensor must not produce events"


@pg
def test_filling_and_depletion(conn, network):
    y = by(rows(run(conn, "R059", D14, D14)), "name", "Yadiki 40KL")
    assert (y["up"], y["rise"]) == (1, 0.3)


# ------------------------------------------------------------------------------------------------ 8. Distribution, Pipeline & Leakage
@pg
def test_bulk_distribution(conn, network):
    r = run(conn, "R061")
    assert len(rows(r)) == 7 and r["kpis"][1]["value"] == 4600.0 and r["kpis"][2]["value"] == "Bulk industrial"   # trunk main (9,000) is not added
    t = {x["cls"]: x for x in rows(r, 1)}
    assert t["Bulk industrial"]["m3"] == 3000.0 and t["Bulk industrial"]["share"] == 65.2 and "Trunk main" not in t


@pg
def test_branch_pipeline_flow_and_interruptions(conn, network):
    r = run(conn, "R062")
    assert rows(r)[0]["m3"] == 300.0
    stop = rows(r, 1)[0]
    assert (stop["hours"], stop["cause"]) == (0.67, "zero flow") and r["kpis"][2]["value"] == 1


@pg
def test_flow_meter_performance(conn, network):
    r = run(conn, "R064")
    m = by(rows(r), "meter", "Vanganur")
    assert (m["days"], m["avail"], m["n"], m["zero"], m["mx"]) == (1, 33.3, 6, 66.7, 100.0)
    assert m["falls"] == 1 and m["status"].startswith("Totaliser fell 1 time") and r["kpis"][2]["value"] == 1
    assert any(x["status"] == "No readings in this period" for x in rows(r))


@pg
def test_pressure_monitoring_is_not_invented(conn, network):
    p = run(conn, "R063")
    assert p["status"] == "needs_data" and p["kpis"][0]["value"] == 0 and all(x["avg"] == "Not recorded" for x in rows(p))
    assert any(x["avg"] == 4.0 for x in rows(p, 1))                                         # pump discharge pressure is real


@pg
def test_transmission_and_distribution_balance(conn, network):
    r = run(conn, "R065")
    t = by(rows(r), "day", "14 Dec")
    assert (t["prod"], t["trunk"], t["diff"], t["diff_pct"]) == (18500.0, 9000.0, 9500.0, 51.4)
    b = {x["day"]: x for x in rows(r, 1)}
    assert (b["14 Dec 2026"]["sold"], b["14 Dec 2026"]["diff"], b["14 Dec 2026"]["diff_pct"], b["14 Dec 2026"]["status"]) == (4600.0, 13900.0, 75.1, "All meters reported")
    assert b["15 Dec 2026"]["status"] == "No delivery meter reported" and r["status"] == "partial"


@pg
def test_suspected_leakage_uses_complete_days_only(conn, network):
    r = run(conn, "R066")
    assert r["status"] == "partial" and r["kpis"][0]["value"] == 13900.0 and len(rows(r)) == 1
    assert all(x["value"] == "Not recorded" for x in rows(r, 2))
    assert any("Neither says where" in n for n in r["notes"]) and r["notes"][-1].startswith("Not yet recorded")


@pg
def test_minimum_night_flow(conn, network):
    n = run(conn, "R067")
    s = rows(n, 1)[0]
    assert (s["night"], s["avg"], s["ratio"]) == (40.0, 92.5, 43.2) and n["status"] == "partial"


@pg
def test_valves_tail_end_and_repairs_are_not_invented(conn, network):
    v = run(conn, "R068")
    assert v["status"] == "needs_data" and v["kpis"][0]["value"] == 0 and all(x["value"] == "Not recorded" for x in rows(v))
    assert len(rows(v, 1)) >= 1                                                              # real interruptions, labelled as context only
    t = run(conn, "R069")
    assert t["status"] == "needs_data" and len(rows(t)) == 6 and all(x["tail"] == "Not recorded" for x in rows(t))
    assert by(rows(t), "name", "Suguna")["m3"] == 1000.0
    lk = run(conn, "R070")
    assert lk["status"] == "needs_data" and [i["title"] for i in rows(lk)] == ["Pipeline leak at Vanganur"] and all(x["value"] == "Not recorded" for x in rows(lk, 1))


# ------------------------------------------------------------------------------------------------ all 38
@pg
@pytest.mark.parametrize("rid", IDS)
def test_report_runs_on_data_and_on_an_empty_period(conn, network, rid):
    full = run(conn, rid)
    empty = run(conn, rid, date(2026, 3, 1), date(2026, 3, 2))
    n = int(rid[1:])
    for r in (full, empty):
        assert r["id"] == rid and r["title"] == OFFICIAL[n] and r["purpose"] and r["kpis"] and r["tables"] and r["notes"]
        assert r["category_name"] and r["status"] in ("ready", "partial", "needs_data")
        assert all(isinstance(t["rows"], list) and t["columns"] for t in r["tables"])
    if full["status"] == "needs_data":
        assert any(m in str(full["tables"]) for m in ("Not recorded", "No sensor", "No meter"))


@pg
@pytest.mark.parametrize("rid", IDS)
def test_report_downloads_as_pdf_xlsx_and_csv(conn, network, rid):
    from openpyxl import load_workbook
    r = run(conn, rid)
    assert to_pdf(r).startswith(b"%PDF")
    assert load_workbook(io.BytesIO(to_xlsx(r))).sheetnames[0] == "Summary"
    assert r["title"] in to_csv(r).decode("utf-8-sig")
    assert file_name(r, "csv").startswith(f"WG360_{rid}_")


@pg
def test_sample_data_is_excluded_by_default(conn, network):
    puts(conn, "GLBR-YADIKI40KL", "LEVEL", D16, 9, 3.3, 0, 64)         # sample-flagged reading
    assert not any(x["day"] == "16 Dec 2026" and "Yadiki 40KL" in x["name"] for x in rows(run(conn, "R053"), 1))
    assert any(x["day"] == "16 Dec 2026" and x["hi"] == 3.3 for x in rows(run(conn, "R053", sample=True), 1))


@pg
def test_endpoints_list_and_serve_the_new_categories(conn, network):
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
    assert [len(cats[n]["reports"]) for n in (5, 6, 7, 8)] == [10, 10, 8, 10] and all(cats[n]["status"] == "available" for n in (5, 6, 7, 8))
    assert [r["name"] for r in cats[7]["reports"]][:2] == ["Reservoir Water Level Report", "Reservoir Storage Volume Report"]
    q = {"start": "2026-12-14", "end": "2026-12-16"}
    assert c.get("/api/v1/reports/library/R061", params=q).json()["title"] == "Bulk Water Distribution Report"
    for fmt, head in (("pdf", b"%PDF"), ("xlsx", b"PK"), ("csv", b"")):
        got = c.get("/api/v1/reports/library/R061/download", params={"format": fmt, **q})
        assert got.status_code == 200 and got.content.startswith(head)
    assert c.get("/api/v1/reports/library/R999").status_code == 404
