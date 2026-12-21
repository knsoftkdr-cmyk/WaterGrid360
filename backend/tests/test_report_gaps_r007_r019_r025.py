"""Gap-analysis changes to R007, R019 and R025, run on a stubbed data layer (no database needed)."""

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


def _supply(vals):
    return {day: {"m3": v, "method": "Mirrant daily total", "coverage": 1.0} for day, v in zip(DAYS, vals) if v is not None}


def test_r007_separates_missing_from_zero_and_reports_coverage(monkeypatch):
    d = FakeData()
    d.pts = [{"code": c, "name": n, "site_type": t} for c, n, t in
             [("DOM", "Vanganur", "branch_line"), ("TR", "Trunk", "trunk_main"), ("NAG", "Nagarur Sump", "sump"),
              ("TID", "TIDCO Houses", "housing"), ("MUN", "Nandalapadu", "municipal_supply")]]
    sup = {"DOM": _supply([1000, 1100, 1200, 1000, 900, 1000, 1100]), "TR": _supply([4000] * 7), "NAG": {},
           "TID": _supply([0, 0, 0, 0, 0, 0, 571]), "MUN": _supply([200, 210, 190, 205, 200, 1.4, 200])}
    monkeypatch.setattr(lib, "supply_daily", lambda _d, _p: sup)
    r = lib.r_village_daily(d, {})
    k = {x["label"]: x for x in r["kpis"]}
    assert k["Points with readings"]["value"] == "4 / 5" and k["Points with readings"]["tone"] == "warn"
    daily = r["tables"][0]["rows"]
    assert next(x for x in daily if x["point"] == "Nagarur Sump")["2026-12-03"] is None       # missing stays missing, not 0
    status = {x["point"]: x["status"] for x in r["tables"][2]["rows"]}
    assert status["Nagarur Sump"] == "No data" and status["Trunk"] == "Data complete"
    watch = {x["point"]: x["observation"] for x in r["tables"][3]["rows"]}
    assert set(watch) == {"Nagarur Sump", "TIDCO Houses", "Nandalapadu"} and "6 day(s)" in watch["TIDCO Houses"]
    assert "1.4 m³ on 08 Dec" in watch["Nandalapadu"]
    by_class = {x["class"]: x for x in r["tables"][1]["rows"]}
    assert by_class["Transmission"]["vol"] == 28000.0 and by_class["Total"]["vol"] == sum(x["vol"] for c, x in by_class.items() if c != "Total")
    assert any("incomplete day" in n for n in r["notes"])                                      # data ends 09 Dec 16:44


def _wtp_tags():
    return [{"site": "WTP-BALAPPAKONA", "device": "DEV-MA263FM_C2", "code": "FM1_TODAY_VOLUME", "num": 1, "device_name": "Clear water"},
            {"site": "WTP-BALAPPAKONA", "device": "DEV-MA262FM_AM2", "code": "DAILY_VOLUME", "num": 2, "device_name": "Inlet 1"},
            {"site": "WTP-BALAPPAKONA", "device": "DEV-MA262FM_AM3", "code": "DAILY_VOLUME", "num": 3, "device_name": "Inlet 2"}]


def _rows(vals, q=0):
    return {day: {"v": v, "q": q} for day, v in zip(DAYS, vals) if v is not None}


def test_r019_missing_intake_is_unavailable_not_zero(monkeypatch):
    d = FakeData()
    d.fake_tags = _wtp_tags() + [{"site": "INTAKE", "device": "DEV-G2", "code": "FM1_TODAY_VOLUME", "num": 8, "device_name": "Intake Well"}]
    d.daily_rows = {2: _rows([0.0] * 7), 3: _rows([0.0] * 7)}                                 # inlet meters report 0; intake reports nothing
    monkeypatch.setattr(lib, "intake_volume", lambda _d: {})
    monkeypatch.setattr(lib, "wtp_receipt", lambda _d: {day: {"m3": 0.0, "method": "Mirrant daily total", "meters": 2} for day in DAYS})
    r = lib.r_intake_qty(d, {})
    k = {x["label"]: x for x in r["kpis"]}
    assert k["Valid intake reading days"]["value"] == "0 / 7" and k["Valid intake reading days"]["tone"] == "bad"
    assert k["Raw water drawn"]["value"] == "Unavailable" and k["Raw water drawn"]["unit"] is None
    assert k["WTP design capacity"]["hint"] == "37 MLD plant capacity, not intake capacity"
    day = r["tables"][0]["rows"][0]
    assert day["total"] is None and day["receipt"] == 0.0 and "No intake reading" in day["status"] and "WTP inlet reads zero: verify" in day["status"]
    meters = {m["meter"]: m for m in r["tables"][1]["rows"]}
    assert meters["Intake flow meter 1"]["status"] == "No data" and meters["Intake flow meter 2"]["status"] == "Not mapped"
    assert meters["WTP raw water inlet flowmeter 1"]["status"] == "Measured zero: verify"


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
