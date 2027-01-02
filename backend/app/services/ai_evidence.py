"""Explainable AI: stored readings and records behind a recommendation. Read-only; the AI writes none of it."""

from datetime import datetime, timedelta, timezone

BAD_BITS = 1 | 8 | 64  # out of range, sudden step, sample data (as in the other services)
STALE = timedelta(hours=24)


def limitations(tags: list[dict], until: datetime) -> list[str]:
    """Plain statements of what the data cannot support. tags: latest_at, good_24h, bad_24h, previous."""
    if not tags:
        return ["No sensor signal is registered for this device, so no reading supports this."]
    found = []
    silent = [t for t in tags if t["latest_at"] is None or until - t["latest_at"] > STALE]
    if silent:
        found.append(f"{len(silent)} of {len(tags)} signals have no good reading in the 24 hours checked.")
    bad = sum(t["bad_24h"] for t in tags)
    if bad:
        found.append(f"{bad} readings in those 24 hours were out of range, a sudden step or sample data, and are left out.")
    if any(t["good_24h"] and t["previous"] is None for t in tags):
        found.append("Some signals have no earlier 24 hours to compare with.")
    return found


def evidence(conn, devices: list[str], site: str | None, incident: str | None, until: datetime | None) -> list[dict]:
    if incident:
        row = conn.execute("select d.code as device, s.code as site from wg.incident i left join wg.device d on"
                           " d.id = i.device_id left join wg.site s on s.id = i.site_id where i.ref = %s", (incident,)).fetchone()
        if row:
            devices, site = ([row["device"]] if row["device"] else []), row["site"]
    # ask for named devices, or else the devices of one site
    found = conn.execute(
        "select d.id, d.code, d.name, s.code as site, s.name as site_name from wg.device d join wg.site s on s.id = d.site_id"
        " where d.code = any(%s) or (%s and s.code = %s) order by d.code limit 6", (devices, not devices, site)).fetchall()
    until = until or datetime.now(timezone.utc)
    out = []
    for d in found:
        tags = conn.execute(
            "select t.id::text as tag_id, t.name, t.unit,"
            " last.ts as latest_at, last.value::float as latest,"
            " count(*) filter (where o.ts > %(a)s and o.quality & %(bad)s = 0) as good_24h,"
            " count(*) filter (where o.ts > %(a)s and o.quality & %(bad)s <> 0) as bad_24h,"
            " (min(o.value) filter (where o.ts > %(a)s and o.quality & %(bad)s = 0))::float as low,"
            " (max(o.value) filter (where o.ts > %(a)s and o.quality & %(bad)s = 0))::float as high,"
            " (avg(o.value) filter (where o.ts > %(a)s and o.quality & %(bad)s = 0))::float as average,"
            " (avg(o.value) filter (where o.ts <= %(a)s and o.quality & %(bad)s = 0))::float as previous"
            " from wg.tag t left join wg.observation o on o.tag_num = t.num and o.ts > %(b)s and o.ts <= %(u)s"
            "   and o.value is not null"
            " left join lateral (select x.ts, x.value from wg.observation x where x.tag_num = t.num and x.ts <= %(u)s"
            "   and x.value is not null and x.quality & %(bad)s = 0 order by x.ts desc limit 1) last on true"
            " where t.device_id = %(d)s group by t.id, t.name, t.unit, last.ts, last.value order by t.name limit 8",
            {"a": until - timedelta(hours=24), "b": until - timedelta(hours=48), "u": until, "bad": BAD_BITS,
             "d": d["id"]}).fetchall()
        records = conn.execute(
            "select ref, title, status, confirmed_cause from wg.incident where device_id = %s"
            " order by updated_at desc limit 5", (d["id"],)).fetchall()
        out.append({"device": d["code"], "device_name": d["name"], "site": d["site"], "site_name": d["site_name"],
                    "until": until.isoformat(), "signals": tags, "limitations": limitations(tags, until),
                    # only a closed incident with a recorded cause counts as confirmed by an engineer
                    "confirmed": [r for r in records if r["status"] == "closed" and r["confirmed_cause"]],
                    "open_incidents": [r for r in records if r["status"] != "closed"]})
    return out
