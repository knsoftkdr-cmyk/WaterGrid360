"""Seed the asset & tag registry from db/seed/mirrant_registry.json.

Device "profiles" describe which tags a Mirrant device page carries. Expanding a profile into
tags is a pure function so it can be unit-tested without a database.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from ..config import PROJECT_ROOT

SEED_FILE = PROJECT_ROOT / "db" / "seed" / "mirrant_registry.json"


@dataclass(frozen=True)
class TagSpec:
    code: str
    name: str
    quantity: str
    unit: str | None
    kind: str
    range_min: float | None = None
    range_max: float | None = None


def _level(code: str, name: str, rmax: float = 10) -> TagSpec:
    return TagSpec(code, name, "level", "m", "instant", 0, rmax)


def _pressure(code: str, name: str) -> TagSpec:
    return TagSpec(code, name, "pressure", "bar", "instant", 0, 20)


def _flowmeter(prefix: str, label: str, today: bool = False) -> list[TagSpec]:
    tags = [
        TagSpec(f"{prefix}FLOW_RATE", f"{label}Flow rate", "flow_rate", "m3/h", "instant", 0, 5000),
        TagSpec(f"{prefix}TOTALIZER", f"{label}Totaliser", "volume", "m3", "counter", 0, None),
    ]
    if today:
        tags.append(TagSpec(f"{prefix}TODAY_VOLUME", f"{label}Today volume", "volume", "m3", "daily_counter", 0, None))
    return tags


def _pump(n: int, trip: bool = False) -> list[TagSpec]:
    tags = [
        TagSpec(f"P{n}_STATUS", f"Pump {n} status", "state", None, "state", 0, 1),
        TagSpec(f"P{n}_RUN_HOURS", f"Pump {n} run hours", "runtime", "h", "counter", 0, None),
        TagSpec(f"P{n}_TODAY_RUN_HOURS", f"Pump {n} today run hours", "runtime", "h", "daily_counter", 0, 24),
    ]
    if trip:
        tags.append(TagSpec(f"P{n}_TRIP", f"Pump {n} trip", "state", None, "state", 0, 1))
    return tags


def _energy(n: int) -> list[TagSpec]:
    return [
        TagSpec(f"EM{n}_TOTAL_KWH", f"Energy meter {n} total", "energy", "kWh", "counter", 0, None),
        TagSpec(f"EM{n}_DAILY_KWH", f"Energy meter {n} daily", "energy", "kWh", "daily_counter", 0, None),
        TagSpec(f"EM{n}_MONTHLY_KWH", f"Energy meter {n} monthly", "energy", "kWh", "monthly_counter", 0, None),
    ]


def expand_profile(device: dict) -> list[TagSpec]:
    profile = device["profile"]
    if profile == "level":
        return [_level("LEVEL", "Level", device.get("range_max", 10))]
    if profile == "flowmeter":
        return _flowmeter("", "") + [
            TagSpec("HOURLY_VOLUME", "Hourly volume", "volume", "m3", "hourly_total", 0, None),
            TagSpec("DAILY_VOLUME", "Daily volume", "volume", "m3", "daily_total", 0, None),
        ]
    if profile == "analyser_clear":
        return [
            TagSpec("PH", "pH", "ph", "pH", "instant", 0, 14),
            TagSpec("TURBIDITY", "Turbidity", "turbidity", "NTU", "instant", 0, 1000),
            TagSpec("CHLORINE", "Residual chlorine", "chlorine", "mg/L", "instant", 0, 10),
        ]
    if profile == "analyser_raw":
        return [
            TagSpec("PH", "pH", "ph", "pH", "instant", 0, 14),
            TagSpec("TURBIDITY", "Turbidity", "turbidity", "NTU", "instant", 0, 1000),
            _pressure("PRESSURE", "Pressure"),
            _level("LEVEL", "Level"),
            *_flowmeter("", ""),
        ]
    if profile == "pump_house":
        tags = [_level("SUMP_LEVEL", "Sump level")]
        tags += [_pressure(f"PT{i}", f"Pressure transmitter {i}") for i in range(1, device["pt"] + 1)]
        for k in range(1, device["fm"] + 1):
            tags += _flowmeter(f"FM{k}_", f"Flowmeter {k} ", today=True)
        for n in range(1, device["pumps"] + 1):
            tags += _pump(n)
        for k in range(1, device["em"] + 1):
            tags += _energy(k)
        if device.get("station_energy"):
            tags += [
                TagSpec("STATION_TOTAL_KWH", "Station energy total", "energy", "kWh", "counter", 0, None),
                TagSpec("STATION_DAILY_KWH", "Station energy today", "energy", "kWh", "daily_counter", 0, None),
                TagSpec("STATION_MONTHLY_KWH", "Station energy this month", "energy", "kWh", "monthly_counter", 0, None),
            ]
        tags += [TagSpec(d, f"Digital input {d}", "digital", None, "digital") for d in device.get("digital", [])]
        return tags
    if profile == "wtp":
        tags = [
            _level("CWPH_SUMP_LEVEL", "Clear water sump level"),
            _level("BACKWASH_LEVEL", "Backwash tank level"),
            _pressure("CWPH_PRESSURE", "Clear water pump header pressure"),
            *_flowmeter("FM1_", "Outlet flowmeter ", today=True),
        ]
        for n in range(1, 6):
            tags += _pump(n, trip=True)
        for k in range(1, 6):
            tags += _energy(k)
        return tags
    if profile == "intake":
        tags = [_level("INTAKE_SUMP_LEVEL", "Intake sump level")]
        tags += [_pressure(f"P{n}_PRESSURE", f"Pump {n} pressure") for n in range(1, 4)]
        tags += _flowmeter("FM1_", "Flowmeter 1 ", today=True) + _flowmeter("FM2_", "Flowmeter 2 ", today=True)
        for n in range(1, 4):
            tags += _pump(n)
        for k in range(1, 4):
            tags += _energy(k)
        return tags
    raise ValueError(f"Unknown device profile: {profile}")


def device_code(device: dict) -> str:
    return device.get("code") or f"DEV-{device['vendor_id']}"


def load_seed(path: Path = SEED_FILE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def seed_registry(conn, data: dict | None = None) -> dict[str, int]:
    """Upsert tenant, scheme, sites, devices and tags. Safe to run repeatedly."""
    data = data or load_seed()
    counts = {"sites": 0, "devices": 0, "tags": 0}
    with conn.transaction():
        t = data["tenant"]
        tenant_id = conn.execute(
            "insert into wg.tenant(code, name) values (%s, %s) "
            "on conflict (code) do update set name = excluded.name returning id",
            (t["code"], t["name"]),
        ).fetchone()["id"]
        s = data["scheme"]
        scheme_id = conn.execute(
            "insert into wg.scheme(tenant_id, code, name, state, district, mandal) values (%s,%s,%s,%s,%s,%s) "
            "on conflict (tenant_id, code) do update set name = excluded.name returning id",
            (tenant_id, s["code"], s["name"], s.get("state"), s.get("district"), s.get("mandal")),
        ).fetchone()["id"]

        site_ids: dict[str, str] = {}
        for site in data["sites"]:
            site_ids[site["code"]] = conn.execute(
                "insert into wg.site(scheme_id, code, name, site_type) values (%s,%s,%s,%s) "
                "on conflict (scheme_id, code) do update set name = excluded.name, site_type = excluded.site_type "
                "returning id",
                (scheme_id, site["code"], site["name"], site["type"]),
            ).fetchone()["id"]
            for alias in site.get("aliases", []):
                conn.execute(
                    "insert into wg.site_alias(site_id, alias, source) values (%s,%s,'mirrant') on conflict do nothing",
                    (site_ids[site["code"]], alias),
                )
            counts["sites"] += 1

        for dev in data["devices"]:
            device_id = conn.execute(
                "insert into wg.device(site_id, code, name, vendor_device_id, vendor_device_type, status, "
                " last_calibration_on, notes) values (%s,%s,%s,%s,%s,%s,%s,%s) "
                "on conflict (code) do update set name = excluded.name, site_id = excluded.site_id, "
                " vendor_device_id = excluded.vendor_device_id, status = excluded.status, "
                " last_calibration_on = excluded.last_calibration_on, notes = excluded.notes "
                "returning id",
                (
                    site_ids[dev["site"]], device_code(dev), dev["name"], dev.get("vendor_id"),
                    dev.get("vendor_type"), dev.get("status", "active"), dev.get("calibrated_on"), dev.get("notes"),
                ),
            ).fetchone()["id"]
            counts["devices"] += 1
            for tag in expand_profile(dev):
                conn.execute(
                    "insert into wg.tag(device_id, code, name, quantity, unit, kind, range_min, range_max) "
                    "values (%s,%s,%s,%s,%s,%s,%s,%s) "
                    "on conflict (device_id, code) do update set name = excluded.name, unit = excluded.unit, "
                    " range_min = excluded.range_min, range_max = excluded.range_max",
                    (device_id, tag.code, tag.name, tag.quantity, tag.unit, tag.kind, tag.range_min, tag.range_max),
                )
                counts["tags"] += 1
        conn.execute(
            "insert into wg.audit_log(actor, action, entity, detail) values ('system', 'seed', 'registry', %s)",
            (json.dumps(counts),),
        )
    return counts
