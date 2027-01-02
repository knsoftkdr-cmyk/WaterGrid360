"""Task 065 Spatial Risk Mapping: risks read from existing records only; nothing is entered or stored here.

An area is highlighted only from a verified service-area polygon (Task 062). No zone is ever computed.
"""

import json
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
STALE_AFTER = timedelta(hours=24)  # the same limit as the map's "No recent real data"
RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1}
ALERT_SEVERITY = {"critical": "critical", "warning": "medium", "info": "low"}
INCIDENT_TYPE = {"water_quality": "water_quality", "supply": "service_interruption", "equipment": "infrastructure",
                 "energy": "infrastructure", "data_quality": "sensor_data"}


def alert_type(rule_code: str, quantity: str | None) -> str:
    if quantity in ("chlorine", "turbidity", "ph"):
        return "water_quality"
    if rule_code in ("SUMP_LOW", "RESERVOIR_LOW"):
        return "water_shortage"
    if rule_code == "PUMP_TRIP":
        return "service_interruption"
    return "infrastructure"


def moment(at: date | datetime) -> datetime:
    """A date counts from midnight IST, so dated records and timed readings can be compared."""
    return at if isinstance(at, datetime) else datetime(at.year, at.month, at.day, tzinfo=IST)


def build_risks(now: datetime, alerts=(), incidents=(), devices=(), issues=(), assessments=(), shortages=()) -> list[dict]:
    """One risk per (site, type, status). status: confirmed | unconfirmed | sensor."""
    today = now.astimezone(IST).date()
    out: dict[tuple, dict] = {}

    def add(site, kind, status, severity, reason, evidence, at, outdated=False):
        key = (site, kind, status, outdated)
        r = out.setdefault(key, {"site_code": site, "type": kind, "status": status, "outdated": outdated,
                                 "severity": severity, "reason": reason, "evidence": [], "updated_at": at})
        if severity and RANK[severity] > RANK.get(r["severity"], 0):
            r["severity"], r["reason"] = severity, reason
        r["evidence"].append(evidence)
        if at and (r["updated_at"] is None or moment(at) > moment(r["updated_at"])):
            r["updated_at"] = at

    def old(at):
        return at is None or now - at > STALE_AFTER

    for a in alerts:
        # Reading behind the alert; daily checks have no tag, so use when the engine last evaluated them.
        at = a["reading_at"] if a["tag_id"] else a["last_evaluated_at"]
        stale = old(at)
        add(a["site_code"], alert_type(a["rule_code"], a["quantity"]), "unconfirmed" if stale else "confirmed",
            ALERT_SEVERITY[a["severity"]], a["message"],
            f"Open alert: {a['rule_name']}" + (" (no reading in the last 24 h)" if stale else ""), at, stale)

    for i in incidents:
        kind = (alert_type(i["rule_code"], i["quantity"]) if i["rule_code"] else INCIDENT_TYPE.get(i["category"]))
        if kind:  # "other" incidents cannot be classified without guessing
            add(i["site_code"], kind, "confirmed", i["severity"], i["title"],
                f"Incident {i['ref']} ({i['status'].replace('_', ' ')}): {i['title']}", i["updated_at"])

    for d in devices:
        if old(d["last_at"]):
            what = "No real reading ever received" if d["last_at"] is None else "Stale: no real reading for over 24 h"
            add(d["site_code"], "sensor_data", "sensor", None, what,
                f"{d['name']}: {what.lower()}", d["last_at"])

    for q in issues:
        add(q["site_code"], "sensor_data", "sensor", ALERT_SEVERITY[q["severity"]], q["rule_name"],
            f"Open data-quality issue: {q['rule_name']} on {q['name']}", q["updated_at"])

    for s in assessments:
        if s["risk_level"] not in ("high", "medium"):
            continue
        outdated = bool(s["valid_days"]) and (today - s["assessed_on"]).days > s["valid_days"]
        approved = s["status"] == "approved"
        add(s["site_code"], "water_shortage", "confirmed" if approved and not outdated else "unconfirmed",
            s["risk_level"], "; ".join(s["reasons"]),
            f"Source risk assessment of {s['name']}: {s['risk_level']}, "
            + ("approved" if approved else "awaiting approval"), s["assessed_on"], outdated)

    for h in shortages:
        if h["started_on"] <= today and (h["ended_on"] is None or h["ended_on"] >= today):
            add(h["site_code"], "water_shortage", "confirmed", "high", h["details"],
                f"Ongoing shortage at {h['name']} since {h['started_on']} ({h['reference']})", h["started_on"])

    for r in out.values():
        at = r["updated_at"]
        r["updated_at"] = at.isoformat() if isinstance(at, (date, datetime)) else at
    return sorted(out.values(), key=lambda r: -RANK.get(r["severity"], 0))


class SpatialRiskRepo:
    def __init__(self, conn, data_mode: str):
        self.conn, self.mode = conn, data_mode

    def _all(self, sql: str) -> list[dict]:
        return self.conn.execute(sql).fetchall()

    def risks(self) -> dict:
        # Export data is judged against its own newest reading, as the rest of the app does.
        sql = "select max(ts) t from wg.tag_latest" if self.mode == "export" else "select now() t"
        now = self.conn.execute(sql).fetchone()["t"] or datetime.now(timezone.utc)
        risks = build_risks(
            now,
            alerts=self._all("""
                select s.code as site_code, a.rule_code, r.name as rule_name, r.quantity, a.severity, a.message,
                       a.tag_id, a.last_evaluated_at, l.ts as reading_at
                from wg.alert a join wg.alert_rule r on r.code = a.rule_code
                join wg.site s on s.id = coalesce(a.site_id, (select d.site_id from wg.device d where d.id = a.device_id))
                left join wg.tag_latest l on l.tag_id = a.tag_id and l.quality & 64 = 0
                where a.status <> 'cleared'"""),
            incidents=self._all("""
                select s.code as site_code, i.ref, i.title, i.category, i.severity, i.status, i.updated_at,
                       a.rule_code, r.quantity
                from wg.incident i
                join wg.site s on s.id = coalesce(i.site_id, (select d.site_id from wg.device d where d.id = i.device_id))
                left join wg.alert a on a.id = i.alert_id left join wg.alert_rule r on r.code = a.rule_code
                where i.status <> 'closed'"""),
            devices=self._all("""
                select s.code as site_code, d.name,
                       max(l.ts) filter (where l.quality & 64 = 0) as last_at
                from wg.device d join wg.site s on s.id = d.site_id
                join wg.tag t on t.device_id = d.id left join wg.tag_latest l on l.tag_id = t.id
                where d.status <> 'inactive'
                group by s.code, d.id, d.name"""),
            issues=self._all("""
                select s.code as site_code, d.name, q.severity, r.name as rule_name, q.updated_at
                from wg.quality_issue q join wg.quality_rule r on r.code = q.rule_code
                left join wg.tag t on t.id = q.tag_id
                join wg.device d on d.id = coalesce(t.device_id, q.device_id)
                join wg.site s on s.id = d.site_id where q.status <> 'resolved'"""),
            # Latest approved result, plus a newer one still waiting for approval.
            assessments=self._all("""
                select s.code as site_code, w.name, a.risk_level, a.status, a.reasons, a.assessed_on,
                       rs.inspection_valid_days as valid_days
                from wg.water_source w join wg.site s on s.id = w.site_id
                join wg.source_assessment a on a.source_id = w.id and a.status <> 'rejected'
                left join wg.source_risk_rule_set rs on rs.id = a.rule_set_id
                where a.id = (select x.id from wg.source_assessment x where x.source_id = w.id and x.status = a.status
                              order by x.assessed_on desc, x.created_at desc limit 1)
                  and (a.status = 'approved' or not exists (select 1 from wg.source_assessment n
                       where n.source_id = w.id and n.status = 'approved'
                         and (n.assessed_on, n.created_at) > (a.assessed_on, a.created_at)))"""),
            shortages=self._all("""
                select s.code as site_code, w.name, h.started_on, h.ended_on, h.details, h.reference
                from wg.source_shortage h join wg.water_source w on w.id = h.source_id
                join wg.site s on s.id = w.site_id"""),
        )
        areas = self._all("""
            select s.code as site_code, f.code, f.name, f.villages, extensions.st_asgeojson(f.geom) as geometry
            from wg.network_feature f join wg.site s on s.id = f.site_id
            where f.kind = 'service_area' and f.status = 'verified'""")
        for a in areas:
            a["geometry"] = json.loads(a["geometry"])
        return {"risks": risks, "areas": areas}
