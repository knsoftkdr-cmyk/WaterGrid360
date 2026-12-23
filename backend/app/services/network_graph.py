"""Task 43: water-network knowledge graph. What feeds what, so the agents can look above and below a problem.
The links are the ones drawn on the Network page (copied from the Mirrant diagram "Copy 3 of SLD 2").
Field records have not confirmed them."""

from __future__ import annotations

NOTE = "Links are copied from the Mirrant diagram and not confirmed by field records."

LINKS = [
    ("Balappakona GLBR", "Yadiki PH"), ("Balappakona GLBR", "Pedda Ekkaluru PH"),
    ("Balappakona GLBR", "RWS&S Office PH"), ("Balappakona GLBR", "Yerraguntapalli PH"),
    ("Yadiki PH", "Yadiki 40KL GLBR"), ("Yadiki PH", "Yadiki GLSR"), ("Pedda Ekkaluru PH", "Turkapalli GLBR"),
    ("RWS&S Office PH", "City OHTs"), ("Yerraguntapalli PH", "A. Kondapuram GLBR"),
    ("Turkapalli GLBR", "Kottakonda PH"), ("Kottakonda PH", "Kottakonda GLBR"),
    ("Kottakonda GLBR", "Pedda Vaduguru PH"), ("Pedda Vaduguru PH", "G. Venkatampalli GLBR"),
    ("Pedda Vaduguru PH", "Lakshmipalli GLBR"),
]


def _walk(place: str, up: bool) -> list[str]:
    """All places above (up) or below a place, nearest first."""
    found: list[str] = []
    queue = [place]
    while queue:
        here = queue.pop(0)
        for a, b in LINKS:
            end, other = (b, a) if up else (a, b)
            if end == here and other not in found and other != place:
                found.append(other)
                queue.append(other)
    return found


def network(place: str = "") -> dict:
    links = [f"{a} -> {b}" for a, b in LINKS]
    if not place.strip():
        return {"note": NOTE, "links": links}
    want = place.strip().lower()
    names = sorted({n for link in LINKS for n in link})
    hits = [n for n in names if n.lower() == want] or [n for n in names if want in n.lower()]
    if len(hits) != 1:
        return {"note": NOTE, "error": "Give one place name from the links.", "links": links}
    return {"note": NOTE, "place": hits[0], "gets_water_from": _walk(hits[0], True),
            "sends_water_to": _walk(hits[0], False)}
