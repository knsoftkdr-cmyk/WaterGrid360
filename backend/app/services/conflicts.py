"""Conflict-resolution engine (fixed rules, no AI). Two agents conflict when, at one place, one points to
more water and another to less. It only advises what to check first; an engineer decides."""

from __future__ import annotations

import re

_WHAT = r"\b[^.;]{0,40}?\b(?:pump|pumps|pumping|supply|flow|inflow|outflow|pressure|valve|valves)\b"
MORE = re.compile(r"\b(?:increase|start|open|raise|boost)" + _WHAT, re.I)
LESS = re.compile(r"\b(?:reduce|stop|close|lower|decrease|throttle|shut)" + _WHAT, re.I)
NEGATED = re.compile(r"\b(?:do not|don't|never|avoid)\b", re.I)
# Which side is looked at first: water safety, then supply to people, then saving water or power.
RANK = {"Water quality": 1, "Treatment": 1, "Tanks": 2, "Distribution": 2, "Pressure": 2, "Leakage": 3, "Energy": 3}


def direction(text: str) -> str | None:
    if NEGATED.search(text):
        return None
    more, less = bool(MORE.search(text)), bool(LESS.search(text))
    return "more" if more and not less else "less" if less and not more else None


def _flag_direction(area: str, detail: str) -> str | None:
    if area in ("Tanks", "Pressure") and detail.startswith("low"):
        return "more"
    if (area == "Tanks" and detail.startswith("overflow")) or (area == "Pressure" and detail.startswith("high")) \
            or area in ("Leakage", "Energy"):
        return "less"
    return None


def find_conflicts(items: list[dict], advice: dict[str, list[dict]]) -> list[dict]:
    """items: the supervisor's flagged rows. advice: area -> the actions of that agent's latest AI advice."""
    places = {i["name"].split(":")[0].strip() for i in items}
    found: dict[str, dict[str, list]] = {}

    def add(place: str, side: str, area: str, text: str) -> None:
        sides = found.setdefault(place, {"more": [], "less": []})
        sides[side].append((area, text))

    for i in items:
        side = _flag_direction(i["area"], i["detail"])
        if side:
            add(i["name"].split(":")[0].strip(), side, i["area"], f"{i['area']} flag: {i['detail']}")
    for area, actions in advice.items():
        for a in actions:
            text = str(a.get("action", ""))
            side = direction(text)
            if not side:
                continue
            where = " ".join(str(v) for v in a.values()).lower()
            for place in places:
                if place.lower() in where:
                    add(place, side, area, f"{area} AI: {text}")
    out = []
    for place, sides in sorted(found.items()):
        if not sides["more"] or not sides["less"]:
            continue
        first = min(sides["more"] + sides["less"], key=lambda x: RANK.get(x[0], 9))[0]
        out.append({"place": place, "more": [t for _, t in sides["more"]], "less": [t for _, t in sides["less"]],
                    "check_first": first})
    return out
