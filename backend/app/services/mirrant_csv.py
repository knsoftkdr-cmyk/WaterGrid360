"""Parse Mirrant Cloud CSV exports and map each file to a WaterGrid tag.

File names follow mirrant_exports/README.md:  <deviceID>__<tab>__[<n>_]<series>.csv
Times in the files are IST wall-clock (DD/MM/YYYY, 12-hour clock). We store UTC.
"""

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

PARSER_VERSION = "mirrant_csv/1"
IST = timezone(timedelta(hours=5, minutes=30))
HEARTBEAT = timedelta(minutes=15)


@dataclass(frozen=True)
class FileMapping:
    vendor_device_id: str
    tag_code: str | None          # None = skip this file
    reason: str | None = None     # why it was skipped


def _strip_index(part: str) -> tuple[int | None, str]:
    m = re.match(r"^(\d+)_(.+)$", part)
    return (int(m.group(1)), m.group(2)) if m else (None, part)


def map_file(path: Path | str) -> FileMapping:
    """Map an export file name to (Mirrant device id, WaterGrid tag code)."""
    stem = Path(path).stem
    parts = stem.split("__")
    device = parts[0]

    if parts[1:] == ["main"]:
        return FileMapping(device, "LEVEL")
    if len(parts) == 3 and parts[1] == "main":
        code = {"FLOW_RATE": "FLOW_RATE", "HOURLY_TOTAL": "HOURLY_VOLUME", "DAILY_TOTAL": "DAILY_VOLUME"}.get(parts[2])
        return FileMapping(device, code, None if code else f"unknown flowmeter series {parts[2]}")
    if len(parts) != 3:
        return FileMapping(device, None, "unrecognised file name")

    tab = re.sub(r"^T\d+_", "", parts[1])          # tab index added during export
    idx, series = _strip_index(parts[2])
    s = series.upper()

    if tab == "ORP_Value_Monitoring":
        code = {"CHLORINE": "CHLORINE", "NTU": "TURBIDITY", "PH": "PH"}.get(s)
        return FileMapping(device, code, None if code else f"unknown analyser series {series}")

    if tab == "Analog_Data":
        if s == "SUMP_LT":
            return FileMapping(device, "SUMP_LEVEL")
        m = re.fullmatch(r"PRESSURE_TRANSMETER(?:_(\d))?", s)
        if m:
            return FileMapping(device, f"PT{m.group(1) or 1}")

    m = re.fullmatch(r"Flowmeter_(\d)(?:_Data)?", tab)
    if m:
        k = m.group(1)
        code = {"FLOWRATE": "FLOW_RATE", "TOTALIZER": "TOTALIZER", "TODAY_TOTALIZER": "TODAY_VOLUME"}.get(s)
        return FileMapping(device, f"FM{k}_{code}" if code else None, None if code else f"unknown series {series}")

    if tab.lower() == "pump_status":
        m = re.fullmatch(r"PUMP_(\d)_STATUS", s)
        if m:
            return FileMapping(device, f"P{m.group(1)}_STATUS")

    m = re.fullmatch(r"Energy_Meter_(\d)(?:_Data)?", tab)
    if m:
        code = {"TOTAL_KWH": "TOTAL_KWH", "DAILY_KWH": "DAILY_KWH", "MONTHLY_KWH": "MONTHLY_KWH"}.get(s)
        return FileMapping(device, f"EM{m.group(1)}_{code}" if code else None, None if code else f"unknown series {series}")

    station = {
        "TOTAL_KWH": "STATION_TOTAL_KWH", "ALL_TOTAL_KWH": "STATION_TOTAL_KWH",
        "DAILY_KWH": "STATION_DAILY_KWH", "TODAY_TOTAL_KWH": "STATION_DAILY_KWH",
        "MONTHLY_KWH": "STATION_MONTHLY_KWH", "MONTHLY_TOTAL_KWH": "STATION_MONTHLY_KWH",
    }
    if tab in ("TOTAL_ENERGY_KWH", "0") and s in station:
        return FileMapping(device, station[s])
    if tab == "0" and re.fullmatch(r"D\d\d", s):
        return FileMapping(device, s)

    if tab == "Pump_Run_Hours":
        if device == "MA263FM_K2":
            return FileMapping(device, None, "two Mirrant tabs share the name 'Pump Run Hours'; export overwrote files")
        if idx is None:
            return FileMapping(device, None, "no series index, so the pump number is unknown")
        pump = (idx + 1) // 2
        if s == "PUMP_RUN_HOURS" and idx % 2 == 1:
            return FileMapping(device, f"P{pump}_RUN_HOURS")
        if s == "TODAY_RUN_HOURS" and idx % 2 == 0:
            return FileMapping(device, f"P{pump}_TODAY_RUN_HOURS")
        return FileMapping(device, None, "series index does not match the run-hours / today pattern")

    return FileMapping(device, None, f"no mapping for tab {tab!r} series {series!r}")


_NUM = re.compile(r"-?\d+(?:\.\d+)?(?:[eE]-?\d+)?")


def _parse_value(raw: str) -> float | None:
    m = _NUM.search(raw)                           # levels come as "0.70 m"
    return float(m.group(0)) if m else None


def _parse_time(date_s: str, time_s: str | None) -> datetime:
    day = datetime.strptime(date_s.strip(), "%d/%m/%Y")
    if time_s is None:                                       # daily total
        local = day
    elif "-" in time_s:                                      # hourly total "03:00 pm-04:00 pm"
        t = datetime.strptime(time_s.split("-")[0].strip().upper(), "%I:%M %p")
        local = day.replace(hour=t.hour, minute=t.minute)
    else:
        t = datetime.strptime(time_s.strip().upper(), "%I:%M:%S %p")
        local = day.replace(hour=t.hour, minute=t.minute, second=t.second)
    return local.replace(tzinfo=IST).astimezone(timezone.utc)


@dataclass
class ParsedFile:
    sha256: str
    rows: list[tuple[datetime, float]]   # sorted, unique timestamps, UTC
    rows_read: int
    rows_bad: int
    rejected: list[tuple[int, str, str]]  # (line number, raw line, reason code)
    size: int = 0
    duplicates: int = 0        # rows whose time was already in the file; the last one is kept
    conflicts: int = 0         # of those, rows that carried another value


def parse_file(path: Path | str, latest: datetime | None = None) -> ParsedFile:
    """Rows later than `latest` are rejected as FUTURE_TIMESTAMP."""
    data = Path(path).read_bytes()
    text = data.decode("utf-8-sig")
    header = text.split("\n", 1)[0]
    sep = ";" if header.count(";") > header.count(",") else ","
    reader = csv.reader(io.StringIO(text), delimiter=sep)
    next(reader, None)
    by_ts: dict[datetime, float] = {}
    rejected: list[tuple[int, str, str]] = []
    read = duplicates = conflicts = 0
    for rec in reader:
        if not rec or not any(c.strip() for c in rec):
            continue
        read += 1
        line_no = reader.line_num
        try:
            if len(rec) >= 3:
                ts, value = _parse_time(rec[0], rec[1]), _parse_value(rec[2])
            else:
                ts, value = _parse_time(rec[0], None), _parse_value(rec[1])
        except (ValueError, IndexError):
            rejected.append((line_no, sep.join(rec), "INVALID_PAYLOAD"))
            continue
        if value is None:
            rejected.append((line_no, sep.join(rec), "NULL_VALUE"))
            continue
        if latest is not None and ts > latest:
            rejected.append((line_no, sep.join(rec), "FUTURE_TIMESTAMP"))
            continue
        if ts in by_ts:
            duplicates += 1
            conflicts += by_ts[ts] != value
        by_ts[ts] = value
    rows = sorted(by_ts.items())
    return ParsedFile(hashlib.sha256(data).hexdigest(), rows, read, len(rejected), rejected, len(data),
                      duplicates, conflicts)


def compress(rows: list[tuple[datetime, float]], heartbeat: timedelta = HEARTBEAT) -> list[tuple[datetime, float]]:
    """Keep a row when the value changes or `heartbeat` has passed since the last kept row.

    The last row is always kept so the series end time is preserved.
    """
    out: list[tuple[datetime, float]] = []
    for i, (ts, v) in enumerate(rows):
        if not out or v != out[-1][1] or ts - out[-1][0] >= heartbeat or i == len(rows) - 1:
            out.append((ts, v))
    return out
