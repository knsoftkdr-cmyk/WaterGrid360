import io
from datetime import date, datetime, timedelta

from app.services import report_library as lib
from app.services.report_writers import file_name, fmt, to_csv, to_pdf, to_xlsx

IST = lib.IST


def test_catalogue_has_the_first_eleven_categories():
    meta = lib.library()
    counts = {c["no"]: len(c["reports"]) for c in meta["categories"]}
    assert meta["total"] == 120 and meta["implemented"] == 96
    assert counts[1] == 6 and counts[2] == 12 and counts[3] == 6 and counts[4] == 8
    assert [counts[n] for n in (5, 6, 7, 8)] == [10, 10, 8, 10] and [counts[n] for n in (9, 10, 11)] == [8, 10, 8]
    assert [r["id"] for r in meta["categories"][0]["reports"]] == ["R001", "R002", "R003", "R004", "R005", "R006"]
    assert all(c["status"] == "available" for c in meta["categories"][:11]) and all(c["status"] == "planned" for c in meta["categories"][11:])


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
        "generated_by": "Tester", "generated_at": "17 Dec 2026 10:00 IST", "sample": True,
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
    assert file_name(r, "pdf") == "WG360_R007_Village_wise_Daily_Water_Supply_Report_2026-12-03_to_2026-12-09.pdf"


def test_number_format():
    assert fmt(None) == "–" and fmt(12345.67) == "12,346" and fmt(12.34) == "12.3" and fmt(0.456) == "0.46"
    assert fmt(3) == "3" and fmt("Not recorded") == "Not recorded"
