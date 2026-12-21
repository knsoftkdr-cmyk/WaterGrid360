import io
from datetime import date, datetime, timedelta

from app.services import report_library as lib
from app.services.report_writers import file_name, fmt, to_csv, to_pdf, to_xlsx

IST = lib.IST


def test_catalogue_covers_every_planned_report():
    meta = lib.library()
    counts = {c["no"]: len(c["reports"]) for c in meta["categories"]}
    assert meta["total"] == 120 and meta["implemented"] == 120
    assert [counts[n] for n in range(1, 16)] == [6, 12, 6, 8, 10, 10, 8, 10, 8, 10, 8, 8, 5, 5, 6]
    assert [r["id"] for r in meta["categories"][0]["reports"]] == ["R001", "R002", "R003", "R004", "R005", "R006"]


def test_damped_forecast_and_network_distance():
    from app.services import report_library_ext as ext
    flat, _ = ext.holt([100.0] * 10, 3)
    assert all(abs(v - 100) < 1e-6 for v in flat)
    rising, _ = ext.holt([float(x) for x in range(100, 120)], 7)
    assert rising[0] > 119 and rising[-1] - rising[-2] < rising[1] - rising[0]   # trend fades
    assert ext.holt([5.0, 1.0, 0.0], 5)[0][-1] >= 0                              # never negative
    km = ext._km({"lat": 14.9, "lon": 78.0}, {"lat": 15.0, "lon": 78.0})
    assert 11.0 < km < 11.2


def _ts(h, m=0):
    return datetime(2026, 12, 8, h, m, tzinfo=IST)


def test_interruptions_zero_flow_and_gap():
    q = lambda h, m, v: (_ts(h, m), v)  # noqa: E731
    pts = ([q(0, m, 50.0) for m in (0, 15, 30, 45)] + [q(1, m, 0.0) for m in (0, 15, 30, 45)]   # 1 h of zero flow
           + [q(2, 0, 40.0), q(2, 15, 41.0)] + [q(4, m, 39.0) for m in (0, 15, 30, 45)]       # 1.5 h without readings
           + [q(5, 0, 0.5), q(5, 15, 0.5), q(5, 20, 30.0)])                                    # 20 min: too short
    out = lib.interruptions(pts, _ts(0), _ts(0) + timedelta(days=1))
    assert [(o["cause"], round(o["hours"], 2)) for o in out] == [("zero flow", 1.0), ("no data", 1.5)]


def test_status_runs_split_at_midnight():
    pts = [(_ts(22), 1.0), (_ts(23), 0.0), (_ts(23, 30), 1.0)]
    runs = lib._status_runs(pts + [(datetime(2026, 12, 9, 1, 0, tzinfo=IST), 0.0)], _ts(0) + timedelta(days=2))
    assert runs[date(2026, 12, 8)]["starts"] == 2 and runs[date(2026, 12, 8)]["secs"] == 5400
    assert runs[date(2026, 12, 9)]["secs"] == 3600 and runs[date(2026, 12, 9)]["starts"] == 0


def _result():
    return {
        "id": "R007", "no": 7, "category": 2, "name": "Village-wise Daily Water Supply Report",
        "purpose": "Water quantity received by each village", "period": {"start": "2026-12-03", "end": "2026-12-09",
                                                                          "label": "03 Dec 2026 to 09 Dec 2026"},
        "status": "ready", "needs": None, "site": None, "site_name": None, "category_name": "Village Water Supply",
        "title": "Village-wise Daily Water Supply Report", "scheme": "JC Nagi Reddy RWS Scheme",
        "generated_by": "Tester", "generated_at": "17 Dec 2026 10:00 IST", "sample": True, "version": "1.1", "banner": "Partial coverage",
        "kpis": [lib.kpi("Total delivered", 1234.5, "m³"), lib.kpi("Shortage", None, None, "≥ 3 days", "warn")],
        "chart": lib.chart("bar", "day", [("a", "Vanganur"), ("b", "Arjas")],
                           [{"day": "03 Dec", "a": 10.0, "b": 20.0}, {"day": "04 Dec", "a": None, "b": 5.0}], "m³", "Daily"),
        "tables": [lib.table("Daily water supply", [lib.col("point", "Supply point"), lib.col("m3", "Delivered", "m³", True),
                                                    lib.col("status", "Status")],
                             [{"point": "Vanganur", "m3": 1234.5, "status": "Below norm"},
                              {"point": "Total", "m3": 1234.5, "status": ""}]),
                   lib.table("Empty", [lib.col("x", "X")], [], "No rows.")],
        "notes": ["A note with m³ and ≥ signs."], "sources": ["Mirrant"],
    }


def test_writers_produce_valid_files():
    r = _result()
    pdf = to_pdf(r)
    assert pdf.startswith(b"%PDF") and len(pdf) > 2000
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(to_xlsx(r)))
    assert wb.sheetnames[0] == "Summary" and "Daily water supply" in wb.sheetnames and "Chart" in wb.sheetnames
    ws = wb["Daily water supply"]
    assert ws["A4"].value == "Supply point" and ws["B4"].value == "Delivered (m³)" and ws["B5"].value == 1234.5
    csv = to_csv(r).decode("utf-8-sig")
    assert "Delivered (m³)" in csv and 'Contains sample data,"Yes:' in csv
    assert file_name(r, "pdf") == "WG360_R007_Village_wise_Daily_Water_Supply_Report_2026-12-03_to_2026-12-09_DEMO.pdf"
    r["sample"] = False
    assert file_name(r, "pdf").endswith("_2026-12-03_to_2026-12-09.pdf")


def test_number_format():
    assert fmt(None) == "–" and fmt(12345.67) == "12,346" and fmt(12.34) == "12.3" and fmt(0.456) == "0.46"
    assert fmt(3) == "3" and fmt("Not recorded") == "Not recorded"


def test_validation_rules_missing_is_not_zero_and_chlorine_unverified():
    d1 = date(2026, 12, 3)
    days = [d1 + timedelta(days=i) for i in range(7)]
    end = datetime(2026, 12, 9, 16, 44, tzinfo=IST)
    assert lib.data_status(0, 7) == "No data"
    assert lib.data_status(7, 7, zero_days=7) == "Measured zero"
    assert lib.data_status(5, 7) == "Partial data"
    assert lib.data_status(7, 7, last_ts=end - timedelta(days=3), data_end=end) == "Stale data"
    assert lib.data_status(7, 7, demo=True) == "Demonstration"
    # missing days are reported as missing, and a single positive day next to zeros is flagged
    obs = lib.point_observations("X", {days[0]: 0.0, days[1]: 0.0, days[2]: 2.02}, days)
    assert any("No reading on" in o for o, _ in obs) and any("Zero recorded on 2" in o for o, _ in obs)
    assert lib.point_observations("Y", {}, days)[0][0] == "No readings for 7 day(s)"
    # thousands of implausible chlorine readings make compliance unverified, never "compliant"
    v, _, tone = lib.chlorine_verdict({d1: {"n": 1000, "implausible": 900, "outside": 0}})
    assert v == "Unverified" and tone == "bad"
    assert lib.chlorine_verdict({})[0] == "No data"
    assert lib.chlorine_verdict({d1: {"n": 1000, "implausible": 0, "outside": 10}})[0] == 99.0
    # scorecard: no target means no achievement, missing actual is "Not recorded"
    assert lib._score("LPCD", None, "LPCD", 55)["status"] == "Not recorded"
    r = lib._score("Points", 8, "points", 10)
    assert r["variance"] == -2 and r["ach"] == 80.0 and r["status"] == "Not met"
    assert lib._score("Volume", 100.0, "m3")["status"] == "Target not set"
    exc = lib.exception("High", "a", "b", "c", "d", "e")
    assert exc["status"] == "No ticket yet" and set(exc) >= {c["key"] for c in lib.EXC_COLS}


def test_demo_counter_becomes_daily_total():
    from app.services.report_library_ext import counter_step
    t = datetime(2026, 12, 4, 0, 30, tzinfo=IST)
    prev, got = None, 0.0
    for i, v in enumerate([0.0, 0.25, 4.0, 10.0, 10.0]):
        ts = t + timedelta(hours=i)
        got += counter_step(prev, ts, v)
        prev = (ts, v)
    assert got == 10.0
    assert counter_step(prev, t + timedelta(days=1), 0.5) == 0.5   # restarts the next day


def test_pdf_pages_are_all_a4_portrait_and_tables_fill_the_width():
    import re as _re

    from app.services import report_writers as w
    r = _result()
    r["tables"].append(lib.table("Wide", [lib.col("name", "Supply point")] +
                                 [lib.col(f"d{i}", f"{i:02d} Dec", "m³", True) for i in range(1, 32)],
                                 [{"name": f"Point {n}", **{f"d{i}": 1234.5 for i in range(1, 32)}} for n in range(30)]))
    pdf = w.to_pdf(r)
    boxes = _re.findall(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", pdf)
    assert boxes and all(abs(float(a) - 595.28) < 1 and abs(float(b) - 841.89) < 1 for a, b in boxes)
    sizes = [(20.0, 60.0), (12.0, 12.0), (30.0, 80.0)] * 6
    groups = w._groups(sizes, 190)
    assert all(g[0] == 0 for g in groups) and sorted({i for g in groups for i in g}) == list(range(18))
    for g in groups:
        assert abs(sum(w._widths([sizes[i] for i in g], 190)) - 190) < 0.01
