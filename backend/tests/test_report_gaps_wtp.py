"""Gap-analysis changes to the Water Treatment Plant report R025, run on a stubbed data layer (no database needed)."""

from datetime import date, datetime, timedelta

import pytest

from app.config import get_settings
from app.services import report_library as lib
from app.services.report_writers import to_csv, to_pdf, to_xlsx

IST = lib.IST
DAYS = [date(2026, 12, 3) + timedelta(days=i) for i in range(7)]
END = datetime(2026, 12, 9, 16, 44, tzinfo=IST)


class _Conn:
    """Answers the one query R019 makes directly (last good reading of a meter)."""
    last = {}

    def execute(self, sql, params=()):
        outer = self

        class R:
            def fetchone(self):
                ts = outer.last.get(params[0])
                return {"ts": ts} if ts else None
        return R()


class FakeData(lib.Data):
    def __init__(self, include_sample=False):
        super().__init__(_Conn(), DAYS[0], DAYS[-1], include_sample, END)
        self.pts, self.fake_tags, self.daily_rows, self.last = [], [], {}, {}

    def tags(self):
        return self.fake_tags

    def supply_points(self, site=None):
        return self.pts

    def last_readings(self):
        return self.last

    def daily(self, nums, fn="sum"):
        return {n: self.daily_rows[n] for n in nums if n in self.daily_rows}


def _wtp_tags():
    return [{"site": "WTP-BALAPPAKONA", "device": "DEV-MA263FM_C2", "code": "FM1_TODAY_VOLUME", "num": 1, "device_name": "Clear water"},
            {"site": "WTP-BALAPPAKONA", "device": "DEV-MA262FM_AM2", "code": "DAILY_VOLUME", "num": 2, "device_name": "Inlet 1"},
            {"site": "WTP-BALAPPAKONA", "device": "DEV-MA262FM_AM3", "code": "DAILY_VOLUME", "num": 3, "device_name": "Inlet 2"}]


def _rows(vals, q=0):
    return {day: {"v": v, "q": q} for day, v in zip(DAYS, vals) if v is not None}


def _r025(monkeypatch, include_sample, demo_days=()):
    d = FakeData(include_sample)
    d.fake_tags = _wtp_tags()
    d.daily_rows = {1: {day: {"v": 1.0, "q": lib.SAMPLE if day in demo_days else 0} for day in DAYS}}
    prod = dict(zip(DAYS, [7672.4, 14820.0, 7697.0, 14630.0, 7654.0, 14628.0, 6850.0]))
    monkeypatch.setattr(lib, "wtp_production", lambda _d: prod)
    monkeypatch.setattr(lib, "wtp_receipt", lambda _d: {day: {"m3": 0.0, "method": "m", "meters": 2} for day in DAYS})
    return d, lib.r_wtp_production(d, {})


def test_r025_demo_data_is_separated_and_excluded_from_kpis(monkeypatch):
    d, r = _r025(monkeypatch, True, demo_days=set(DAYS))
    k = {x["label"]: x for x in r["kpis"]}
    assert k["Treated water produced"]["value"] == "Unavailable" and k["Average plant loading"]["value"] is None
    assert k["Demonstration production"]["value"] == 73951.4
    assert {x["data"] for x in r["tables"][0]["rows"]} == {"Demonstration"} and "Rows marked Demonstration" in r["notes"][0]


def test_r025_real_data_loading_uses_unrounded_totals_and_new_wording(monkeypatch):
    d, r = _r025(monkeypatch, False)
    k = {x["label"]: x for x in r["kpis"]}
    assert k["Treated water produced"]["value"] == 73951.4 and "Demonstration production" not in k
    assert k["Average plant loading"]["value"] == round(100 * 73951.4 / (37_000 * 7), 1) == 28.6
    row = r["tables"][0]["rows"][0]
    assert row["data"] == "Real" and row["status"] == "Suspected meter or data anomaly - verification pending"
    assert "meter fault" not in " ".join(x["status"] for x in r["tables"][0]["rows"]).lower()


def test_r025_tolerance_is_configurable(monkeypatch):
    monkeypatch.setenv("WTP_METER_TOLERANCE_PCT", "12.5")
    get_settings.cache_clear()
    try:
        assert lib._loss_tolerance() == 12.5
    finally:
        monkeypatch.delenv("WTP_METER_TOLERANCE_PCT")
        get_settings.cache_clear()
    assert lib._loss_tolerance() == 5.0


@pytest.mark.parametrize("fn", [to_pdf, to_xlsx, to_csv])
def test_new_tables_export(monkeypatch, fn):
    d, r = _r025(monkeypatch, True, demo_days={DAYS[0]})
    res = {"id": "R025", "no": 25, "category": 4, "name": "WTP", "purpose": "p", "period": {"start": "2026-12-03", "end": "2026-12-09", "label": "x"},
           "status": "ready", "needs": None, "site": None, "site_name": None, "category_name": "c", "title": "WTP", "scheme": "s",
           "generated_by": "t", "generated_at": "now", "sample": True, "sources": ["s"], **r}
    assert len(fn(res)) > 500


# ---- categories 4 and 5: chlorine exceptions stay unverified, demo production stays out of calculations

def _cl(n, implausible=0, low=0, plo=0.6, pavg=0.7, phi=0.8):
    return {"n": n, "implausible": implausible, "outside": low, "plo": plo, "pavg": pavg, "phi": phi,
            "lo": plo, "mean": pavg, "hi": phi, "q": 0}


def _chlorine_days(monkeypatch):
    cl = {DAYS[0]: _cl(10), DAYS[1]: _cl(10, implausible=2), DAYS[2]: _cl(3, implausible=3, plo=None, pavg=None, phi=None)}
    monkeypatch.setattr(lib, "quality_daily", lambda _d, _dev, code: cl if code == "CHLORINE" else {})
    return FakeData()


def test_r027_chlorine_exceptions_are_unverified_not_confirmed_faults(monkeypatch):
    r = lib.r_wtp_chlorine(_chlorine_days(monkeypatch), {})
    v = [x["verdict"] for x in r["tables"][0]["rows"]]
    assert v == ["Meets 0.2 mg/L minimum", "Verification pending: 2 implausible reading(s) excluded; the rest meet 0.2 mg/L",
                 "Suspected sensor fault - verification pending"]
    k = {x["label"]: x for x in r["kpis"]}
    assert k["Days fully compliant"]["value"] == "1 / 3"                       # a day with unverified readings is not fully compliant
    assert k["Implausible readings"]["value"] == 5 and k["Readings meeting 0.2 mg/L"]["tone"] == "warn"
    assert any("not evidence that the water is safe" in n for n in r["notes"])


def test_r037_follows_r027(monkeypatch):
    d = _chlorine_days(monkeypatch)
    assert lib.r_q_chlorine(d, {})["tables"][0]["rows"] == lib.r_wtp_chlorine(d, {})["tables"][0]["rows"]


def test_r038_chlorine_is_not_called_compliant_while_readings_are_unverified(monkeypatch):
    d = _chlorine_days(monkeypatch)
    cl = lib.quality_daily(d, None, "CHLORINE")
    ok = {day: _cl(10, plo=7.0, pavg=7.2, phi=7.4) for day in DAYS[:3]}          # pH and turbidity measured and within limits
    monkeypatch.setattr(lib, "quality_daily", lambda _d, _dev, code: cl if code == "CHLORINE" else ok)
    r = lib.r_q_compliance(d, {})
    chlorine = next(x for x in r["tables"][0]["rows"] if x["param"] == "Residual chlorine")
    assert chlorine["verdict"] == "Verification pending: 5 implausible reading(s) excluded"
    day = {x["day"]: x["CHLORINE"] for x in r["tables"][1]["rows"]}
    assert day["03 Dec 2026"] == "Yes" and day["04 Dec 2026"] == "Verification pending" and day["05 Dec 2026"] == "Verification pending"
    k = {x["label"]: x for x in r["kpis"]}
    assert k["Excluded chlorine readings"]["value"] == 5 and k["Excluded chlorine readings"]["tone"] == "bad"
    assert k["Fully compliant days"]["value"] == "1 / 3"
    assert any("not laboratory-verified" in n for n in r["notes"])


def test_r038_without_exceptions_has_no_extra_kpi(monkeypatch):
    cl = {DAYS[0]: _cl(10)}
    monkeypatch.setattr(lib, "quality_daily", lambda _d, _dev, code: cl if code == "CHLORINE" else {})
    r = lib.r_q_compliance(FakeData(), {})
    assert "Excluded chlorine readings" not in {x["label"] for x in r["kpis"]}
    assert next(x for x in r["tables"][0]["rows"] if x["param"] == "Residual chlorine")["verdict"] == "Compliant"


def test_demo_production_is_excluded_from_energy_and_chemicals(monkeypatch):
    d = FakeData(True)
    d.fake_tags = _wtp_tags()
    d.daily_rows = {1: {day: {"v": 1.0, "q": lib.SAMPLE if day == DAYS[0] else 0} for day in DAYS}}
    monkeypatch.setattr(lib, "wtp_production", lambda _d: {DAYS[0]: 5000.0, DAYS[1]: 9000.0})
    assert lib._real_production(d) == {DAYS[1]: 9000.0}
    monkeypatch.setattr(lib, "quality_daily", lambda *_: {})
    r = lib.r_wtp_chemicals(d, {})
    assert next(x for x in r["kpis"] if x["label"] == "Treated water produced")["value"] == 9000.0


# ---- common reporting framework: categories 4, 5 and 6 only

from types import SimpleNamespace


class _FwConn:
    def __init__(self, valid=0, rej=0, smp=0, devices=(0, 0, 0)):
        self.valid, self.rej, self.smp, self.dev = valid, rej, smp, devices

    def execute(self, sql, params=()):
        out = ({"n": self.valid} if "select tag_num" in sql else {"rej": self.rej, "smp": self.smp} if "filter (where quality" in sql
               else {"n": self.dev[0], "dated": self.dev[1], "overdue": self.dev[2]})
        return SimpleNamespace(fetchone=lambda: out)


class _FwData(lib.Data):
    def __init__(self, conn, start, end, include_sample, data_end):
        super().__init__(conn, start, end, include_sample, data_end)

    def tags(self):
        return [{"site": "WTP-BALAPPAKONA", "site_type": "wtp", "num": n, "device": "d", "code": "c"} for n in (1, 2)] + \
               [{"site": "PH1", "site_type": "pump_house", "num": 9, "device": "p", "code": "c"}]


def _fw(category, rid, conn, data_end=END, include_sample=False, mode="export", scheme=None, day=0):
    d = _FwData(conn, DAYS[day], DAYS[day], include_sample, data_end)
    rd = SimpleNamespace(id=rid, category=category, period="range")
    sch = scheme or {"code": "S1", "name": "JC Nagi Reddy RWSS", "state": "Andhra Pradesh", "district": "Ananthapur", "mandal": "Tadipatri"}
    return d, lib._framework(d, rd, sch, None, DAYS[day], DAYS[day], include_sample, "Test User", mode)


def test_framework_reliability_counts_and_status():
    full = datetime(2026, 12, 4, 6, 0, tzinfo=IST)                      # the whole of 03 Dec has been received
    d, (kpis, tables, _) = _fw(4, "R027", _FwConn(valid=100, rej=7, smp=0, devices=(3, 2, 1)), data_end=full)
    rel = {r["item"]: r["value"] for r in tables[0]["rows"]}
    assert rel["Total expected readings"] == 2 * 96 and rel["Valid received readings"] == 100 and rel["Missing readings"] == 92
    assert rel["Rejected readings (out of range or spike)"] == 7 and rel["Duplicate readings"] == 0
    assert rel["Data completeness"] == "52.1 %" and rel["Data status"] == "Partial data" and rel["Reporting day complete"] == "Yes"
    assert rel["Calibration status"] == "2 of 3 devices have a calibration date; 1 overdue"
    assert kpis[0]["label"] == "Data reliability" and kpis[0]["value"] == "Partial data" and kpis[0]["tone"] == "warn"


def test_framework_status_labels():
    assert lib._reliability_status(192, 192, 0, False) == ("Data complete (not independently verified)", "good")
    assert lib._reliability_status(192, 0, 0, False) == ("No data", "bad")
    assert lib._reliability_status(0, 0, 0, False) == ("No data", "bad")
    assert lib._reliability_status(192, 192, 5, True)[0] == "Demonstration data included"
    assert lib._reliability_status(192, 192, 5, False)[0].startswith("Data complete")      # sample readings were excluded
    assert "Verified" not in lib._reliability_status(192, 192, 0, False)[0].split(" (")[0]


def test_framework_incomplete_day_and_report_information():
    d, (kpis, tables, _) = _fw(5, "R038", _FwConn(valid=10), day=6)
    rel = {r["item"]: r["value"] for r in tables[0]["rows"]}
    assert rel["Reporting day complete"].startswith("No: 09 Dec is incomplete")
    assert rel["Total expected readings"] == 2 * 67                                       # 09 Dec 00:00 to 16:44 IST = 66.9, so 67 intervals
    info = {r["item"]: r["value"] for r in tables[1]["rows"]}
    assert info["Report ID and version"] == "R038 · v1.0" and info["Reporting frequency"] == "Daily"
    assert info["Verified by"] == "Pending" and info["Approved by"] == "Pending" and info["Prepared by"] == "Test User"
    assert info["Report type"].startswith("Historical snapshot") and info["Location"] == "Tadipatri, Ananthapur, Andhra Pradesh"


def test_framework_scope_by_category_and_no_telemetry_report():
    _, (_, t4, _) = _fw(4, "R025", _FwConn(valid=1))
    _, (_, t6, _) = _fw(6, "R043", _FwConn(valid=1))
    ch = lambda t: next(r["value"] for r in t[0]["rows"] if r["item"] == "Channels in scope")
    assert ch(t4).startswith("2 ") and ch(t6).startswith("1 ")                             # WTP channels vs pump-house channels
    kpis, tables, _ = _fw(5, "R041", _FwConn())[1]
    assert kpis == [] and [t["title"] for t in tables] == ["Report information and approval"]


def test_framework_demonstration_readings_are_flagged_when_allowed():
    _, (kpis, tables, _) = _fw(4, "R025", _FwConn(valid=192, smp=30), include_sample=True)
    rel = {r["item"]: r["value"] for r in tables[0]["rows"]}
    assert kpis[0]["value"] == "Demonstration data included" and rel["Demonstration (sample) readings"] == "30 (included in this report)"


@pytest.mark.parametrize("period,start,end,expected", [("day", 0, 0, "Daily"), ("hourly", 0, 0, "Hourly"), ("range", 0, 6, "Weekly"),
                                                     ("range", 0, 0, "Daily"), ("range", 0, 2, "Custom range (3 days)"), ("monthly", 0, 0, "Monthly")])
def test_frequency(period, start, end, expected):
    assert lib._frequency(period, DAYS[start], DAYS[end]) == expected


def _run(monkeypatch, category, rid):
    rd = SimpleNamespace(id=rid, category=category, period="range", name="X", needs=None, build=lambda d, p: {"kpis": [], "tables": [], "notes": []},
                         meta=lambda: {"id": rid, "no": 1, "category": category, "name": "X", "purpose": "p", "period": "range",
                                       "site_filter": False, "status": "ready", "needs": None})
    monkeypatch.setattr(lib, "REPORTS", {rid: rd})
    monkeypatch.setattr(lib, "Data", _FwData)
    # reports outside the framework categories get the general reliability section, which this fake data cannot feed
    monkeypatch.setattr(lib, "_reliability", lambda d, rd, extra: lib.table("Data reliability and freshness", [], []))
    monkeypatch.setattr(lib, "data_end", lambda conn, mode: END)
    monkeypatch.setattr(lib, "_scheme", lambda d: {"code": "S1", "name": "S", "state": "A", "district": "B", "mandal": "C"})
    return lib.run(_FwConn(valid=5), rid, DAYS[0], DAYS[0], None, False, "Test User")


@pytest.mark.parametrize("category,has_framework", [(1, False), (2, False), (3, False), (4, True), (5, True), (6, True), (7, True), (8, True), (9, True), (10, True), (11, True), (12, False), (13, False), (15, False)])
def test_framework_is_added_to_categories_4_to_11_only(monkeypatch, category, has_framework):
    out = _run(monkeypatch, category, "R999")
    titles = [t["title"] for t in out["tables"]]
    assert ("Report information and approval" in titles) == has_framework and ("Data reliability summary" in titles) == has_framework
    assert (out["kpis"] != []) == has_framework


# ---- categories 7, 8 and 9

def _scoped(tags):
    d = FakeData()
    d.fake_tags = tags
    return d


def test_framework_scope_for_categories_7_8_9():
    t = lambda site, st, code, n: {"site": site, "site_type": st, "code": code, "num": n, "device": "d"}
    d = _scoped([t("WTP-BALAPPAKONA", "wtp", "FM1_TODAY_VOLUME", 1), t("PH1", "pump_house", "STATION_DAILY_KWH", 2),
                 t("GLBR1", "glbr", "LEVEL", 3), t("GLSR1", "glsr", "LEVEL", 4), t("TM1", "trunk_main", "DAILY_VOLUME", 5),
                 t("BL1", "branch_line", "TOTALIZER", 6), t("WTP-BALAPPAKONA", "wtp", "EM3_DAILY_KWH", 7), t("PH1", "pump_house", "EM1_FLOW", 8)])
    nums = lambda c: sorted(x["num"] for x in lib._scope_tags(d, c))
    assert nums(7) == [3, 4] and nums(8) == [5, 6] and nums(9) == [2, 7]
    assert nums(10) == nums(11) == list(range(1, 9))                                      # every registered channel
    assert nums(4) == [1, 7] and nums(6) == [2, 8]


def test_framework_text_for_new_categories():
    for category in (7, 8, 9, 10, 11):
        _, (kpis, tables, _) = _fw(category, "R0XX", _FwConn(valid=1))
        ch = next(r["value"] for r in tables[0]["rows"] if r["item"] == "Channels in scope")
        assert ch.endswith(f"({lib.SCOPE_NOTE[category]})")


def test_demo_production_is_excluded_from_water_balance_and_energy_per_kl(monkeypatch):
    d = FakeData(True)
    d.fake_tags = _wtp_tags()
    d.daily_rows = {1: {day: {"v": 1.0, "q": lib.SAMPLE if day == DAYS[0] else 0} for day in DAYS}}
    monkeypatch.setattr(lib, "wtp_production", lambda _d: {DAYS[0]: 5000.0, DAYS[1]: 9000.0})
    monkeypatch.setattr(lib, "_stations", lambda _d: [])
    monkeypatch.setattr(lib, "_bulk", lambda _d, types=(): ([], {}))
    assert lib._asset_volume(d)[lib.WTP_SITE] == {DAYS[1]: 9000.0}                       # energy per kL (R075, R078)
    _, _, rows, _ = lib._consumer_balance(d)                                             # water balance (R065, R066)
    assert [r["day"] for r in rows] == [lib._fmt_day(DAYS[1])] and rows[0]["prod"] == 9000.0
    td = lib.r_ds_td_balance(d, {})
    assert [r["day"] for r in td["tables"][0]["rows"]] == [lib._fmt_day(DAYS[1])]
