"""Independent check of AI answers (blueprint tasks 49 and 54). Plain code, no AI model.

1. Every measured figure in an answer (a number with a unit, a decimal, or 100 and above) is looked up in the data the
   tools returned. A figure that is not there was worked out by the AI or is wrong; either way a person must check it.
2. The readings behind the answer are counted. When none of them is a good, recent reading the evidence is insufficient
   and the AI is not allowed to claim high or medium confidence.

Limits, said openly: small whole numbers without a unit (counts such as "3 pumps") are not checked, and a match shows
that the number is in the data, not that the AI attached it to the right site.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any

from .analytics import IST  # noqa: F401  (used by the agents for the time of the data)

MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_UNIT = (r"(?:m³/h|m³/hr|m³|kwh/m³|kwh|kw|mg/l|ntu|mld|kl|bar|metres?|meters?|m|%|percent|ppm|volts?|amps?|hz|"
         r"litres?|liters?|cum)")
# Not measurements: dates, clock times, list numbers and codes such as FM1, INC-0004, P2 or D45.
_STRIP = [re.compile(p, re.I) for p in (
    r"\b\d{4}-\d{2}-\d{2}(?:[t ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:z|[+-]\d{2}:?\d{2})?)?",
    r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b",
    rf"\b\d{{1,2}}(?:st|nd|rd|th)?(?:\s*(?:-|–|to|and|,)\s*\d{{1,2}}(?:st|nd|rd|th)?)*\s*-?\s*{MONTH}\b(?:,?\s*-?\s*20\d\d\b)?",
    rf"\b{MONTH}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?:\s*(?:-|–|to)\s*\d{{1,2}}\b)?(?:,?\s*20\d\d\b)?",
    r"\b\d{1,2}:\d{2}(?::\d{2})?\s*(?:am|pm)?\b",
    r"\b\d{1,2}\s*(?:am|pm)\b",
    r"^\s*\d{1,2}[.)]\s",
    r"\b[a-z]+(?:[-_][a-z]+)*[-_]?\d+\w*(?:[-_]\w+)*",
)]
_NUM = re.compile(rf"(?<![\w.])(?P<n>\d[\d,]*(?:\.\d+)?)\s*(?P<u>{_UNIT})?(?![a-z])", re.I)


def _clean(text: str) -> str:
    text = re.sub(r"\bm(?:3|\^3)(?![\w])", "m³", text)
    text = re.sub(r"m\^?3(?=/)", "m³", text)
    for p in _STRIP[:6]:
        text = p.sub(" ", text)
    text = "\n".join(_STRIP[6].sub(" ", line) for line in text.split("\n"))
    return _STRIP[7].sub(" ", text)


def figures(text: str) -> list[dict]:
    """Every number in the text: value, decimals shown, unit and the words as written."""
    out = []
    for m in _NUM.finditer(_clean(text)):
        raw = m["n"].rstrip(",")
        out.append({"value": float(raw.replace(",", "")), "decimals": len(raw.partition(".")[2]),
                    "unit": m["u"], "text": f"{raw} {m['u']}" if m["u"] else raw})
    return out


def _is_measured(f: dict) -> bool:
    if f["unit"] is None and f["decimals"] == 0 and 2000 <= f["value"] <= 2099:
        return False  # a year
    return f["unit"] is not None or f["decimals"] > 0 or f["value"] >= 100


def as_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)


def _found(f: dict, known: list[float]) -> bool:
    half = 0.5 * 10 ** -f["decimals"] + 1e-9  # the AI may round: 771.6 may be written 772
    pct = (f["unit"] or "").lower() in ("%", "percent")
    return any(abs(f["value"] - k) <= half or (pct and k <= 1 and abs(f["value"] - k * 100) <= half) for k in known)


def readings_used(results: list[Any], now: datetime | None = None) -> dict:
    """Counts the readings in site_status and tag_history results: good and recent, or not usable."""
    good = bad = stale = 0
    for r in results:
        if not isinstance(r, dict):
            continue
        for x in r.get("latest_readings") or []:
            if x.get("value") is None or x.get("reading_quality") != "good":
                bad += 1
            elif now is not None and _older(x.get("at"), now):
                stale += 1
            else:
                good += 1
        if "readings_good" in r:
            good += r["readings_good"]
            bad += r.get("readings_bad_or_sample") or 0
    return {"good": good, "bad": bad, "stale": stale}


def _older(at: str | None, now: datetime, hours: int = 24) -> bool:
    try:
        t = datetime.strptime(at or "", "%d %b %Y %H:%M IST")
    except ValueError:
        return True
    return now.replace(tzinfo=None) - t > timedelta(hours=hours)


def check(answer: Any, results: list[Any], asked: str = "", now_ist: datetime | None = None,
          tools_failed: int = 0, raw: list[Any] | None = None) -> dict:
    """Verdict for one AI answer.
    results: what the tools returned to the model. asked: text whose numbers are allowed (the question, tool arguments).
    raw: the same results before long ones were cut, to count the readings."""
    known = [f["value"] for t in [*map(as_text, results), asked] for f in figures(t)]
    claims = {}
    for f in figures(plain(answer)):
        if _is_measured(f):
            claims.setdefault(f["text"], f)
    missing = [t for t, f in claims.items() if not _found(f, known)]
    used = readings_used(results if raw is None else raw, now_ist)
    unusable = used["bad"] + used["stale"]
    if (not results and (claims or tools_failed)) or (unusable and not used["good"]):
        verdict = "insufficient"
    elif missing:
        verdict = "check"
    elif claims:
        verdict = "verified"
    else:
        verdict = "no_figures"
    return {"verdict": verdict, "figures": len(claims), "found": len(claims) - len(missing), "not_found": missing[:12],
            "readings": used}


def plain(value: Any) -> str:
    """The words of an answer, one piece per line, without JSON punctuation or field names."""
    if isinstance(value, dict):
        return "\n".join(plain(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return "\n".join(plain(v) for v in value)
    return "" if value is None or isinstance(value, bool) else str(value)


LEVELS = ("low", "medium", "high")


def cap(level: str, verdict: str) -> str:
    """The highest confidence the evidence allows: insufficient -> low; a figure not found in the data -> medium."""
    top = {"insufficient": 0, "check": 1}.get(verdict, 2)
    return LEVELS[min(LEVELS.index(level), top)] if level in LEVELS else level


def cap_items(items: list[dict], field: str, words: tuple[str, ...], results: list[Any], asked: str, overall: str) -> int:
    """Lowers the confidence of each cause or group whose own words do not hold up. Returns how many were lowered."""
    lowered = 0
    for item in items:
        own = check([item.get(w) for w in words], results, asked)["verdict"]
        new = cap(item[field], "insufficient" if overall == "insufficient" else own)
        if new != item[field]:
            item[f"{field}_from_ai"], item[field] = item[field], new
            lowered += 1
    return lowered
