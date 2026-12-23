"""Task 58: next-day forecast of daily water and energy. Two simple methods (same as yesterday, 7-day average)
are tested on the recent past and the one with the smaller error is used. No AI, nothing saved."""

from __future__ import annotations

from datetime import date, timedelta

METHODS = {"same as last day": lambda v: v[-1], "7-day average": lambda v: sum(v[-7:]) / len(v[-7:])}
MIN_DAYS = 7
TEST_DAYS = 14


def forecast(values: list) -> dict | None:
    """values: one number per day, oldest first, None where the day has no good data. None if too few days."""
    known = [float(v) for v in values if v is not None]
    if len(known) < MIN_DAYS:
        return None
    first_test = max(3, len(known) - TEST_DAYS)
    actual = sum(abs(a) for a in known[first_test:])
    scored = []
    for name, method in METHODS.items():
        miss = sum(abs(method(known[:i]) - known[i]) for i in range(first_test, len(known)))
        scored.append((miss, name, method))
    miss, name, method = min(scored, key=lambda x: x[0])
    return {"value": round(method(known), 1), "method": name, "days_used": len(known),
            "error_pct": round(100 * miss / actual) if actual else None}


def next_day(repo, mode: str) -> dict:
    ops = repo.operations(31, mode)
    last = date.fromisoformat(ops["window"]["last_day"])
    rows = []

    def add(site: str, measure: str, unit: str, values: list) -> None:
        if any(v is not None for v in values):
            rows.append({"site": site, "measure": measure, "unit": unit, "last": values[-1],
                         "forecast": forecast(values)})

    for st in ops["stations"]:
        add(st["site_name"], "Energy", "kWh", [(d["energy_kwh"] or {}).get("value") for d in st["days"]])
        add(st["site_name"], "Water pumped", "m³", [(d["volume_m3"] or {}).get("value") for d in st["days"]])
    for b in ops["bulk"]:
        add(b["site_name"], "Water supplied", "m³", [d["m3"] for d in b["days"]])
    return {"for_day": (last + timedelta(days=1)).isoformat(), "last_day": last.isoformat(), "rows": rows}
