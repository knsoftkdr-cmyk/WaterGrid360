"""Task 069: what may be affected downstream of an incident's site. Read-only; nothing is inferred from distance."""

import json

from .network_graph import _walk, combine, records

_POINT = "extensions.st_y(location::extensions.geometry) as lat, extensions.st_x(location::extensions.geometry) as lon"


def overview(conn) -> dict:
    links, unsure = combine(*records(conn))
    return {"links": links, "incomplete": unsure}


def impact(conn, ref: str) -> dict | None:
    inc = conn.execute("select i.ref, i.status, i.category, s.name as site from wg.incident i "
                       "left join wg.site s on s.id = i.site_id where i.ref = %s", (ref,)).fetchone()
    if not inc:
        return None
    diagram, pipes = records(conn)
    links, unsure = combine(diagram, pipes)
    origin = inc["site"]
    pairs = [(x["from"], x["to"]) for x in links]
    downstream = _walk(pairs, origin, False) if origin else []
    hit = {n.lower() for n in ([origin] if origin else []) + downstream}
    registry = {s["name"].lower(): s for s in conn.execute(f"select name, location_source, {_POINT} from wg.site").fetchall()}

    def place(name: str) -> dict:
        s = registry.get(name.lower()) or {}
        return {"name": name, "registered": bool(s), "lat": s.get("lat"), "lon": s.get("lon"),
                "approximate": s.get("location_source") == "approximate",
                # another feed from outside the affected part means it may still get water
                "other_supply": sorted(a for a, b in pairs if b.lower() == name.lower() and a.lower() not in hit)}

    used = [p for p in pipes if p["status"] == "verified" and p["code"] not in {u["code"] for u in unsure if u["to"]}
            and ((p["from_name"] or "").lower() in hit or (p["to_name"] or "").lower() in {d.lower() for d in downstream})]
    areas = conn.execute(
        "select f.id::text, f.code, f.villages, s.name as served_by, extensions.st_asgeojson(f.geom) as geometry "
        "from wg.network_feature f left join wg.site s on s.id = f.site_id "
        "where f.kind = 'service_area' and f.status = 'verified'").fetchall()
    linked = {p["area_id"] for p in used}
    areas = [a for a in areas if a["id"] in linked or (a["served_by"] or "").lower() in hit]
    valves = conn.execute("select code from wg.network_feature where kind = 'valve' and status = 'verified' "
                          "and pipe_id::text = any(%s) order by code", ([p["id"] for p in used],)).fetchall()
    return {
        "incident": inc["ref"], "open": inc["status"] != "closed", "category": inc["category"],
        "origin": place(origin) if origin else None,
        "downstream": [place(n) for n in downstream],
        "villages": sorted({v for r in used + areas for v in r["villages"]}),
        "valves": [v["code"] for v in valves],
        "incomplete": [u for u in unsure if {(u["from"] or "").lower(), (u["to"] or "").lower()} & hit],
        "geometry": [{"label": f"Pipeline {p['code']}", "shape": json.loads(p["geometry"])} for p in used]
                    + [{"label": f"Service area {a['code']}", "shape": json.loads(a["geometry"])} for a in areas],
    }
