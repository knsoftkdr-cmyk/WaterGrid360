"""Task 43 / 069: water-network knowledge graph. What feeds what, so the agents can look above and below a problem.
Links are the Mirrant diagram connections verified by the project team (wg.network_link) plus verified pipelines
with both ends recorded (Task 062). "from" sends water to "to"."""

from __future__ import annotations

NOTE = ("Links are the team-verified diagram connections and verified pipelines. "
        "Valve positions are not recorded, and some connections may not be mapped yet.")


def combine(diagram: list[tuple[str, str]], pipes: list[dict]) -> tuple[list[dict], list[dict]]:
    """(active links without duplicates, incomplete or uncertain records that are not used for tracing)."""
    links = {(a.lower(), b.lower()): {"from": a, "to": b, "sources": ["diagram"], "pipes": []} for a, b in diagram}
    unsure = []
    for p in pipes:
        a, b = p["from_name"], p["to_name"]
        why = None
        if p["status"] != "verified":
            why = "Awaiting verification"
        elif not (a and b):
            why = "One or both ends are not recorded"
        elif (b.lower(), a.lower()) in links:
            why = "Flow direction is opposite to an existing connection"
        if why:
            unsure.append({"code": p["code"], "from": a, "to": b, "reason": why})
            continue
        link = links.setdefault((a.lower(), b.lower()), {"from": a, "to": b, "sources": [], "pipes": []})
        if "pipeline" not in link["sources"]:
            link["sources"].append("pipeline")
        link["pipes"].append(p["code"])
    return list(links.values()), unsure


def records(conn) -> tuple[list[tuple[str, str]], list[dict]]:
    diagram = conn.execute(
        "select l.from_name, l.to_name from wg.network_link l "
        "where exists (select 1 from wg.site s where s.name = l.anchor_site) order by 1, 2").fetchall()
    pipes = conn.execute(
        "select f.id::text, f.code, f.status, a.name as from_name, b.name as to_name, f.villages, f.area_id::text, "
        "extensions.st_asgeojson(f.geom) as geometry from wg.network_feature f "
        "left join wg.site a on a.id = f.from_site_id left join wg.site b on b.id = f.to_site_id "
        "where f.kind = 'pipeline' and f.status in ('pending','verified') order by f.code").fetchall()
    return [(r["from_name"], r["to_name"]) for r in diagram], pipes


def verified_links(conn) -> list[tuple[str, str]]:
    diagram, pipes = records(conn)
    return [(x["from"], x["to"]) for x in combine(diagram, pipes)[0]]


def _walk(pairs, place: str, up: bool) -> list[str]:
    """All places above (up) or below a place, nearest first."""
    found: list[str] = []
    queue = [place]
    while queue:
        here = queue.pop(0)
        for a, b in pairs:
            end, other = (b, a) if up else (a, b)
            if end.lower() == here.lower() and other not in found and other.lower() != place.lower():
                found.append(other)
                queue.append(other)
    return found


def graph(pairs: list[tuple[str, str]], place: str = "") -> dict:
    links = [f"{a} -> {b}" for a, b in pairs]
    if not place.strip():
        return {"note": NOTE, "links": links}
    want = place.strip().lower()
    names = sorted({n for link in pairs for n in link})
    hits = [n for n in names if n.lower() == want] or [n for n in names if want in n.lower()]
    if len(hits) != 1:
        return {"note": NOTE, "error": "Give one place name from the links.", "links": links}
    return {"note": NOTE, "place": hits[0], "gets_water_from": _walk(pairs, hits[0], True),
            "sends_water_to": _walk(pairs, hits[0], False)}


def network(conn, place: str = "") -> dict:
    return graph(verified_links(conn), place)
