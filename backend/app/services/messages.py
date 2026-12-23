"""Agent-to-agent communication (fixed rules). When two agents flag the same place, each one's finding is
sent to the other, and is added to what that agent's AI is given."""

from __future__ import annotations

TREATMENT_PLANT = "WTP 37 MLD Balappakona"  # the treatment agent's rows name a check, not the plant


def place_of(item: dict) -> str:
    return TREATMENT_PLANT if item["area"] == "Treatment" else item["name"].split(":")[0].strip()


def agent_messages(items: list[dict]) -> list[dict]:
    by_place: dict[str, list[dict]] = {}
    for i in items:
        by_place.setdefault(place_of(i), []).append(i)
    out = []
    for place, rows in sorted(by_place.items()):
        areas = sorted({r["area"] for r in rows})
        for sender in areas:
            text = "; ".join(f"{r['name']}: {r['detail']}" for r in rows if r["area"] == sender)[:300]
            out += [{"from": sender, "to": to, "place": place, "text": text} for to in areas if to != sender]
    return out
