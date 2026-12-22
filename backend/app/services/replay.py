"""Task 69: historical scenario replay. Runs today's threshold alert rules over past readings and lists every
time they would have raised. Read-only: nothing is saved, no alert or incident is created."""

from __future__ import annotations

from datetime import timedelta

from .alerts import BAD_BITS

MAX_EPISODES = 200


def episodes(points, as_of, op: str, threshold: float, clear_at, hold: timedelta) -> list[dict]:
    """Same raise/clear rules as alerts.evaluate, but keeps every spell instead of only the latest one.
    points: (time, value) in time order; each value holds until the next; None is a bad reading."""
    below = op == "below"
    out, active, cand, rec, worst = [], None, None, None, None
    for i, (ts, v) in enumerate(points):
        end = points[i + 1][0] if i + 1 < len(points) else as_of
        if v is None:
            cand = rec = None
            continue
        breach = v < threshold if below else v > threshold
        if active is None:
            if breach:
                worst = v if cand is None else (min(worst, v) if below else max(worst, v))
                cand = cand or ts
                if end - cand >= hold:
                    active, rec = {"start": cand, "end": None, "worst": worst}, None
            else:
                cand = None
        if active is not None:
            if breach:
                active["worst"] = min(active["worst"], v) if below else max(active["worst"], v)
            back = not breach if clear_at is None else (v >= clear_at if below else v <= clear_at)
            if back:
                rec = rec or ts
                if end - rec >= hold:
                    active["end"] = rec
                    out.append(active)
                    active, cand = None, None
            else:
                rec = None
    if active is not None:
        out.append(active)
    return out


def replay(conn, mode: str, days: int) -> dict:
    as_of = conn.execute("select max(ts) t from wg.observation" if mode == "export"
                         else "select now() t").fetchone()["t"]
    start = as_of - timedelta(days=days)
    rules = conn.execute("select * from wg.alert_rule where enabled and kind in ('below', 'above', 'state_on') "
                         "order by code").fetchall()
    found, summary = [], []
    for rule in rules:
        where, args = ["true"], []
        for column, key, test in (("t.quantity", "quantity", "= %s"), ("s.site_type", "site_types", "= any(%s)"),
                                  ("t.code", "tag_pattern", "ilike %s"), ("d.vendor_device_id", "device_code", "= %s")):
            if rule.get(key):
                where.append(f"{column} {test}")
                args.append(rule[key])
        tags = {t["num"]: t for t in conn.execute(
            "select t.num, t.name, s.name site from wg.tag t join wg.device d on d.id = t.device_id "
            f"join wg.site s on s.id = d.site_id where {' and '.join(where)}", args).fetchall()}
        points: dict[int, list] = {n: [] for n in tags}
        if tags:
            for p in conn.execute(
                    "select tag_num, ts, case when quality & %s = 0 then value end as value from wg.observation "
                    "where tag_num = any(%s) and ts >= %s and ts <= %s order by ts",
                    (BAD_BITS, list(tags), start, as_of)):
                points[p["tag_num"]].append((p["ts"], p["value"]))
        if rule["kind"] == "state_on":
            op, threshold, clear_at = "above", 0.5, None
        else:
            op, threshold, clear_at = rule["kind"], rule["threshold"], rule["clear_at"]
        count = 0
        for num, tag in tags.items():
            for e in episodes(points[num], as_of, op, threshold, clear_at, timedelta(minutes=rule["hold_minutes"])):
                count += 1
                found.append({"rule": rule["name"], "severity": rule["severity"], "site": tag["site"],
                              "tag": tag["name"], "start": e["start"], "end": e["end"], "worst": e["worst"],
                              "hours": round(((e["end"] or as_of) - e["start"]).total_seconds() / 3600, 1)})
        summary.append({"rule": rule["name"], "severity": rule["severity"], "tags": len(tags), "count": count})
    found.sort(key=lambda x: x["start"], reverse=True)
    return {"days": days, "from": start, "to": as_of, "total": len(found), "rules": summary,
            "episodes": found[:MAX_EPISODES]}
