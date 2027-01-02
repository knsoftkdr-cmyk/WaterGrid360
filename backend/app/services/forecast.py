"""Task 58: next-day forecast of daily water and energy. Two simple methods (same as the day before, average of the
7 days before) are backtested day by day. Every prediction, and every choice of method, uses earlier days only.
Lists hold one entry per calendar day; None is a missing day and is never treated as zero. No AI, nothing saved."""

from __future__ import annotations

from datetime import date, timedelta


def _last_day(v: list) -> float | None:
    """The value of the day immediately before, not the last value that happens to exist."""
    return v[-1] if v else None


def _week(v: list) -> float | None:
    """Average over the 7 calendar days before; at least 4 of them must have data."""
    known = [x for x in v[-7:] if x is not None]
    return sum(known) / len(known) if len(known) >= 4 else None


METHODS = {"same as last day": _last_day, "7-day average": _week}
MIN_DAYS = 7           # days with data needed at all
MIN_COVERAGE = 50      # percent of calendar days with data
MIN_TESTED = 5         # backtested days needed before a number is shown
MIN_FOR_RANGE = 10     # past errors needed before a range is shown
TEST_DAYS = 30
RANGE = 0.8            # share of past errors the range covers


def _best(errors: dict, usable: list[str]) -> str:
    """Smallest average miss so far; a method with no record yet comes last."""
    return min(usable, key=lambda m: sum(abs(e) for e in errors[m]) / len(errors[m]) if errors[m] else float("inf"))


def _quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    at = (len(ordered) - 1) * q
    i = int(at)
    return ordered[i] + (ordered[min(i + 1, len(ordered) - 1)] - ordered[i]) * (at - i)


def backtest(values: list) -> tuple[dict, dict]:
    """(predicted by day index, past errors of each method). Day t sees only values[:t] and errors before t."""
    errors: dict = {m: [] for m in METHODS}
    predicted = {}
    for t in range(1, len(values)):
        options = {name: method(values[:t]) for name, method in METHODS.items()}
        usable = [m for m, p in options.items() if p is not None]
        if values[t] is None or not usable:
            continue
        predicted[t] = options[_best(errors, usable)]
        for m in usable:
            errors[m].append(values[t] - options[m])
    return predicted, errors


def evaluate(values: list) -> dict:
    values = [None if v is None else float(v) for v in values]
    known = sum(v is not None for v in values)
    coverage = round(100 * known / len(values)) if values else 0
    predicted, errors = backtest(values)
    tested = sorted(predicted)[-TEST_DAYS:]
    out = {"coverage": coverage, "known": known, "days": len(values), "predicted": {t: predicted[t] for t in tested},
           "forecast": None, "reason": None}
    usable = [name for name, method in METHODS.items() if method(values) is not None]
    if known < MIN_DAYS or coverage < MIN_COVERAGE:
        out["reason"] = f"Only {known} of {len(values)} days have good data ({coverage}%)."
    elif len(tested) < MIN_TESTED:
        out["reason"] = f"Only {len(tested)} past days could be tested."
    elif not usable:
        out["reason"] = "The most recent days have no good data."
    else:
        method = _best(errors, usable)
        value = METHODS[method](values)
        misses = [values[t] - predicted[t] for t in tested]
        total = sum(abs(values[t]) for t in tested)
        low = high = None
        if len(misses) >= MIN_FOR_RANGE:
            tail = (1 - RANGE) / 2
            low = round(max(0.0, value + _quantile(misses, tail)), 1)
            high = round(max(0.0, value + _quantile(misses, 1 - tail)), 1)
        out["forecast"] = {
            "value": round(value, 1), "method": method, "days_used": known, "tested": len(tested), "low": low, "high": high,
            "error_pct": round(100 * sum(map(abs, misses)) / total) if total else None,
            "mae": round(sum(map(abs, misses)) / len(misses), 1),
            "rmse": round((sum(e * e for e in misses) / len(misses)) ** 0.5, 1),
            "bias": round(-sum(misses) / len(misses), 1),  # positive: predictions ran above what happened
        }
    return out


def forecast(values: list) -> dict | None:
    return evaluate(values)["forecast"]


def next_day(repo, mode: str) -> dict:
    ops = repo.operations(60, mode)
    first, last = (date.fromisoformat(ops["window"][k]) for k in ("first_day", "last_day"))
    calendar = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    rows = []

    def add(site: str, measure: str, unit: str, by_day: dict) -> None:
        values = [by_day.get(d.isoformat()) for d in calendar]  # aligned by date, gaps stay gaps
        if all(v is None for v in values):
            return
        result = evaluate(values)
        predicted = result.pop("predicted")
        rows.append({"site": site, "measure": measure, "unit": unit, "last": values[-1], **result,
                     "series": [{"day": d.isoformat(), "actual": values[i],
                                 "predicted": round(predicted[i], 1) if i in predicted else None}
                                for i, d in enumerate(calendar)]})

    for st in ops["stations"]:
        for measure, unit, key in (("Energy", "kWh", "energy_kwh"), ("Water pumped", "m³", "volume_m3")):
            add(st["site_name"], measure, unit, {d["day"]: (d[key] or {}).get("value") for d in st["days"]})
    for b in ops["bulk"]:
        add(b["site_name"], "Water supplied", "m³", {d["day"]: d["m3"] for d in b["days"]})
    return {"for_day": (last + timedelta(days=1)).isoformat(), "first_day": first.isoformat(),
            "last_day": last.isoformat(), "rows": rows}
