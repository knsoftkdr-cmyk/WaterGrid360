from datetime import datetime, timedelta, timezone

import pytest

from app.config import PROJECT_ROOT
from app.services.mirrant_csv import compress, map_file, parse_file
from app.services.registry_seed import device_code, expand_profile, load_seed

UTC = timezone.utc


@pytest.mark.parametrize(
    ("name", "device", "tag"),
    [
        ("MA263FM_S1__main.csv", "MA263FM_S1", "LEVEL"),
        ("MA251FM_AD1__main__FLOW_RATE.csv", "MA251FM_AD1", "FLOW_RATE"),
        ("MA251FM_AD1__main__HOURLY_TOTAL.csv", "MA251FM_AD1", "HOURLY_VOLUME"),
        ("MA262FM_D1__ORP_Value_Monitoring__NTU.csv", "MA262FM_D1", "TURBIDITY"),
        ("MA263FM_H2__Analog_Data__2_PRESSURE_TRANSMETER.csv", "MA263FM_H2", "PT1"),
        ("MA263FM_K2__Analog_Data__3_PRESSURE_TRANSMETER_2.csv", "MA263FM_K2", "PT2"),
        ("MA264FM_VE2__T1_Analog_Data__1_SUMP_LT.csv", "MA264FM_VE2", "SUMP_LEVEL"),
        ("MA264FM_VB_N2__Flowmeter_2_Data__3_TODAY_TOTALIZER.csv", "MA264FM_VB_N2", "FM2_TODAY_VOLUME"),
        ("MA263FM_K2__Pump_status__4_Pump_4_Status.csv", "MA263FM_K2", "P4_STATUS"),
        ("MA263FM_K2__Energy_Meter_3__3_Monthly_kwh.csv", "MA263FM_K2", "EM3_MONTHLY_KWH"),
        ("MA264FM_VC_N2__0__3_ALL_TOTAL_KWH.csv", "MA264FM_VC_N2", "STATION_TOTAL_KWH"),
        ("MA264FM_VB_N2__TOTAL_ENERGY_KWH__2_DAILY_KWH.csv", "MA264FM_VB_N2", "STATION_DAILY_KWH"),
        ("MA263FM_K2__0__1_D48.csv", "MA263FM_K2", "D48"),
        ("MA264FM_VB_N2__Pump_Run_Hours__3_Pump_Run_Hours.csv", "MA264FM_VB_N2", "P2_RUN_HOURS"),
        ("MA264FM_VB_N2__Pump_Run_Hours__4_Today_Run_Hours.csv", "MA264FM_VB_N2", "P2_TODAY_RUN_HOURS"),
    ],
)
def test_map_file(name, device, tag):
    m = map_file(name)
    assert (m.vendor_device_id, m.tag_code) == (device, tag)


def test_ambiguous_files_are_skipped_with_a_reason():
    for name in (
        "MA263FM_K2__Pump_Run_Hours__2_PRESSURE_TRANSMETER_1.csv",   # overwritten during export
        "MA263FM_H2__Pump_Run_Hours__Pump_Run_Hours.csv",            # no index: pump unknown
    ):
        m = map_file(name)
        assert m.tag_code is None and m.reason


def test_every_real_export_maps_to_a_registry_tag_or_is_explained():
    root = PROJECT_ROOT / "mirrant_exports"
    files = [p for p in root.glob("*/*.csv") if p.parent.name.upper() != "TEST"]
    if not files:
        pytest.skip("no exports on this machine")
    tags = {
        (d["vendor_id"], t.code) for d in load_seed()["devices"] if d["vendor_id"] for t in expand_profile(d)
    }
    assert all(device_code(d) for d in load_seed()["devices"])
    for p in files:
        m = map_file(p)
        if m.tag_code is None:
            assert m.reason, p.name
        else:
            assert (m.vendor_device_id, m.tag_code) in tags, p.name


def test_parse_semicolon_file_with_units_and_ist(tmp_path):
    f = tmp_path / "x.csv"
    f.write_text('﻿"Date";"Time";"Level"\n"09/11/2026";"04:05:00 pm";"0.70 m"\n"09/11/2026";"12:00:30 am";bad\n', encoding="utf-8")
    p = parse_file(f)
    assert p.rows == [(datetime(2026, 11, 9, 10, 35, tzinfo=UTC), 0.70)]   # 16:05 IST = 10:35 UTC
    assert (p.rows_read, p.rows_bad) == (2, 1)


def test_parse_hourly_and_daily_totals(tmp_path):
    h = tmp_path / "h.csv"
    h.write_text('"Date","Time","Totalizer(m³)"\n"08/12/2026","03:00 pm-04:00 pm",47.65\n', encoding="utf-8")
    d = tmp_path / "d.csv"
    d.write_text('"Date","Totalizer(m³)"\n"01/12/2026",5825.34\n', encoding="utf-8")
    assert parse_file(h).rows == [(datetime(2026, 12, 8, 9, 30, tzinfo=UTC), 47.65)]
    assert parse_file(d).rows == [(datetime(2026, 11, 30, 18, 30, tzinfo=UTC), 5825.34)]


def test_compress_keeps_changes_heartbeat_and_end():
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    rows = [(t0 + timedelta(seconds=30 * i), 1.0) for i in range(100)]      # 49.5 min flat
    rows[50] = (rows[50][0], 2.0)
    kept = compress(rows)
    times = [ts for ts, _ in kept]
    assert rows[0][0] in times and rows[-1][0] in times
    assert rows[50][0] in times and rows[51][0] in times                     # change and change back
    assert all(b - a <= timedelta(minutes=15) for a, b in zip(times, times[1:]))
    assert len(kept) < 15


def test_rejected_rows_keep_raw_text_and_reason(tmp_path):
    f = tmp_path / "r.csv"
    f.write_text('"Date","Time","Totalizer"\n"Invalid date","Invalid date-Invalid date","N/A"\n"01/12/2026","03:00 pm-04:00 pm","N/A"\n', encoding="utf-8")
    p = parse_file(f)
    assert p.rows == []
    assert [(n, reason) for n, _, reason in p.rejected] == [(2, "INVALID_PAYLOAD"), (3, "NULL_VALUE")]
    assert "Invalid date" in p.rejected[0][1]
