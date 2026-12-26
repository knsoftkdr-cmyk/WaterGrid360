"""Incident escalation hierarchy (Operator -> Supervisor -> Operations Manager), part of the WG-032 SLA engine.

Timers, for an incident that is open, assigned or in progress:
* not acknowledged: the starting level has the SLA response time; a higher level has the rule's level 2 window.
  When it runs out the incident moves up one level;
* acknowledged: once the SLA resolution deadline (plus the policy's grace) has passed it moves up one level, and again
  every "then ... after" interval of the policy while it stays unresolved.
Sending the fix for approval, or closing, stops the timers. Sending it back starts them again.
Each step is written once to wg.sla_escalation (unique per incident, level and reopen cycle), so it cannot repeat.
Nothing here operates field equipment.
"""
import re
from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb

SEVERITIES = ("critical", "high", "medium", "low")
STOPPED = ("pending_approval", "closed")
TOP_LEVEL = 3

# A work order that tells someone to operate plant needs approval, even if the box was not ticked. A safety net only:
# it reads English imperatives, so the tick box stays the main control.
_VERB = (r"(?:start|stop|restart|re-start|open|close|switch|turn\s+(?:on|off)|shut(?:\s*down)?|isolate|reset|bypass|"
         r"energi[sz]e|de-?energi[sz]e|increase|decrease|reduce|raise|lower|adjust|change|trip|drain|flush)")
_PLANT = (r"(?:pumps?|motors?|valves?|gates?|sluices?|dos(?:e|ing|er)|chlorinat\w*|chlorine|breakers?|starters?|"
          r"power|mcc|vfd|blowers?|compressors?|supply|intake)")
_EQUIPMENT = re.compile(rf"\b{_VERB}\b[^.;\n]{{0,40}}?\b{_PLANT}\b|\b{_PLANT}\s+(?:on|off)\b", re.I)


class EscalationError(ValueError):
    pass


def is_equipment_control(text: str | None) -> bool:
    return bool(_EQUIPMENT.search(text or ""))


def next_step(inc: dict, policy: dict, rule: dict, level_reason: str | None = None) -> tuple[datetime, str] | None:
    """When the incident next moves up, and why. None when no timer is running.

    level_reason is the reason of the step that brought the incident to its current level.
    """
    if inc["status"] in STOPPED or inc["escalation_level"] >= rule["max_level"]:
        return None
    since = inc["level_since"]
    if inc["acknowledged_at"] is None:
        minutes = (policy["response_minutes"] if inc["escalation_level"] <= rule["start_level"]
                   else rule["level2_ack_minutes"])
        return since + timedelta(minutes=minutes), "response"
    if level_reason == "resolution":
        return since + timedelta(minutes=policy["escalate_admin_after_minutes"]), "resolution"
    due = inc["created_at"] + timedelta(minutes=policy["resolution_minutes"])
    return max(due, inc["acknowledged_at"], since) + timedelta(minutes=policy["escalate_after_minutes"]), "resolution"


_INCIDENT = """
    select i.id, i.ref, i.title, i.severity, i.status, i.site_id, i.assigned_to, i.created_at,
           i.escalation_level, i.level_since, i.escalation_cycle, i.acknowledged_at, i.acknowledged_by,
           (select c.tenant_id from wg.site s join wg.scheme c on c.id = s.scheme_id where s.id = i.site_id) tenant_id
    from wg.incident i
"""


class EscalationRepo:
    def __init__(self, conn):
        self.conn = conn

    def _audit(self, actor: str, action: str, entity_id, detail: dict) -> None:
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail) values (%s, %s, 'escalation', %s, %s)",
                          (actor, action, str(entity_id), Jsonb(detail)))

    # ----- settings
    def levels(self) -> list[dict]:
        return self.conn.execute("select level, name, role, fallback_role, updated_by, updated_at"
                                 " from wg.escalation_level order by level").fetchall()

    def rules(self) -> list[dict]:
        """Severity rules, with the incident time limits from the SLA policy beside them."""
        return self.conn.execute(
            "select r.severity, r.start_level, r.max_level, r.level2_ack_minutes, r.notify_next_level, r.updated_by,"
            " r.updated_at, p.response_minutes, p.resolution_minutes, p.escalate_after_minutes,"
            " p.escalate_admin_after_minutes from wg.escalation_rule r"
            " join wg.sla_policy p on p.kind = 'incident' and p.level = r.severity"
            " order by array_position(array['critical','high','medium','low'], r.severity)").fetchall()

    def set_level(self, level: int, actor: str, v: dict) -> dict | None:
        with self.conn.transaction():
            cur = self.conn.execute("select name, role, fallback_role from wg.escalation_level where level = %s",
                                    (level,)).fetchone()
            if cur is None:
                return None
            known = {r["code"] for r in self.conn.execute("select code from wg.app_role")}
            for key in ("role", "fallback_role"):
                if v[key] not in known:
                    raise EscalationError(f"Unknown role '{v[key]}'")
                # A level whose people cannot acknowledge would escalate every time.
                if not self.conn.execute("select 1 from wg.role_permission where role = %s and permission = 'incident.work'",
                                         (v[key],)).fetchone():
                    raise EscalationError(f"The role '{v[key]}' cannot work on incidents, so it cannot acknowledge them")
            self.conn.execute("update wg.escalation_level set name = %s, role = %s, fallback_role = %s, updated_by = %s,"
                              " updated_at = now() where level = %s",
                              (v["name"].strip(), v["role"], v["fallback_role"], actor, level))
            self._audit(actor, "level changed", f"level:{level}", {"from": dict(cur), "to": v})
        return next(x for x in self.levels() if x["level"] == level)

    def set_rule(self, severity: str, actor: str, v: dict) -> dict | None:
        if v["start_level"] > v["max_level"]:
            raise EscalationError("The starting level cannot be above the highest level")
        with self.conn.transaction():
            cur = self.conn.execute("select start_level, max_level, level2_ack_minutes, notify_next_level"
                                    " from wg.escalation_rule where severity = %s", (severity,)).fetchone()
            if cur is None:
                return None
            self.conn.execute(
                "update wg.escalation_rule set start_level = %s, max_level = %s, level2_ack_minutes = %s,"
                " notify_next_level = %s, updated_by = %s, updated_at = now() where severity = %s",
                (v["start_level"], v["max_level"], v["level2_ack_minutes"], v["notify_next_level"], actor, severity))
            self._audit(actor, "rule changed", f"rule:{severity}", {"from": dict(cur), "to": v})
        return next(x for x in self.rules() if x["severity"] == severity)

    # ----- reading
    def history(self, incident_id) -> list[dict]:
        return self.conn.execute(
            "select id, level, level_name, reason, cycle, escalated_by, owner, note, notified, created_at"
            " from wg.sla_escalation where item_kind = 'incident' and item_id = %s order by created_at, id",
            (incident_id,)).fetchall()

    def _policy_rule(self, severity: str) -> tuple[dict, dict]:
        policy = self.conn.execute("select * from wg.sla_policy where kind = 'incident' and level = %s", (severity,)).fetchone()
        rule = self.conn.execute("select * from wg.escalation_rule where severity = %s", (severity,)).fetchone()
        return policy, rule

    def _level_reason(self, inc: dict) -> str | None:
        row = self.conn.execute(
            "select reason from wg.sla_escalation where item_kind = 'incident' and item_id = %s and level = %s"
            " and cycle = %s", (inc["id"], inc["escalation_level"], inc["escalation_cycle"])).fetchone()
        return row["reason"] if row else None

    def state(self, incident_id) -> dict | None:
        """Where an incident stands: its level, who that is, and when it next moves up."""
        inc = self.conn.execute(_INCIDENT + " where i.id = %s", (incident_id,)).fetchone()
        if inc is None:
            return None
        policy, rule = self._policy_rule(inc["severity"])
        names = {x["level"]: x["name"] for x in self.levels()}
        step = next_step(inc, policy, rule, self._level_reason(inc))
        level = inc["escalation_level"]
        return {"level": level, "level_name": names[level], "stopped": inc["status"] in STOPPED,
                "next_level_name": names.get(level + 1), "next_at": step[0] if step else None,
                "next_reason": step[1] if step else None, "can_escalate": inc["status"] not in STOPPED and level < TOP_LEVEL}

    # ----- people and notices
    def _users(self, tenant, *, role: str | None = None, permission: str | None = None, exclude: str | None = None) -> list[str]:
        sql = ("select u.username from wg.app_user u where u.active and lower(u.username) <> lower(%s)"
               " and (%s::uuid is null or u.tenant_id is null or u.tenant_id = %s)")
        args: list = [exclude or "", tenant, tenant]
        if role:
            sql += " and u.role = %s"
            args.append(role)
        if permission:
            sql += " and exists (select 1 from wg.role_permission p where p.role = u.role and p.permission = %s)"
            args.append(permission)
        return [r["username"] for r in self.conn.execute(sql + " order by u.username", args).fetchall()]

    def recipients(self, tenant, level: int, exclude: str | None = None) -> list[str]:
        """The level's role, else its fallback role, else whoever is above, else an administrator."""
        for x in self.levels():
            if x["level"] < level:
                continue
            for role in (x["role"], x["fallback_role"]):
                found = self._users(tenant, role=role, exclude=exclude)
                if found:
                    return found
        return self._users(tenant, role="admin", exclude=exclude)

    def notify(self, usernames: list[str], kind: str, title: str, incident_id, key: str) -> None:
        for name in usernames:
            self.conn.execute(
                "insert into wg.notification(username, kind, title, incident_id, dedupe_key)"
                " select u.username, %s, %s, %s, %s from wg.app_user u where lower(u.username) = lower(%s) and u.active"
                " on conflict (username, dedupe_key) do nothing", (kind, title[:500], incident_id, key, name))

    def approvers(self, incident_id, exclude: str) -> list[str]:
        inc = self.conn.execute(_INCIDENT + " where i.id = %s", (incident_id,)).fetchone()
        return self._users(inc["tenant_id"], permission="equipment.authorize", exclude=exclude)

    # ----- the life of an incident
    def start(self, incident_id) -> None:
        """A new (or reopened) incident: put it on its severity's starting level and tell that level."""
        inc = self.conn.execute(_INCIDENT + " where i.id = %s", (incident_id,)).fetchone()
        policy, rule = self._policy_rule(inc["severity"])
        level = rule["start_level"]
        self.conn.execute("update wg.incident set escalation_level = %s, level_since = now() where id = %s",
                          (level, inc["id"]))
        key = f"incident_new:incident:{inc['id']}:{inc['escalation_cycle']}"
        # An owner is told directly; otherwise everyone on the starting level.
        who = [inc["assigned_to"]] if inc["assigned_to"] and level == 1 else self.recipients(inc["tenant_id"], level)
        if inc["assigned_to"] and inc["assigned_to"] not in who:
            who.append(inc["assigned_to"])
        self.notify(who, "incident_new",
                    f"New {inc['severity']} incident {inc['ref']}: {inc['title']}. Acknowledge within"
                    f" {policy['response_minutes']} min", inc["id"], key)
        if rule["notify_next_level"] and level < rule["max_level"]:
            above = [u for u in self.recipients(inc["tenant_id"], level + 1) if u not in who]
            self.notify(above, "incident_new", f"For information: {inc['severity']} incident {inc['ref']}: {inc['title']}",
                        inc["id"], key)

    def stop(self, incident_id) -> None:
        """Resolved: clear the unread reminders (and with them any e-mail not sent yet)."""
        self.conn.execute(
            "update wg.notification set read_at = now() where incident_id = %s and read_at is null"
            " and dedupe_key like %s", (incident_id, f"%:incident:{incident_id}:%"))

    def _escalate(self, inc: dict, reason: str, actor: str | None, note: str | None) -> bool:
        """Move one level up. Must run inside a transaction holding the incident row."""
        level = inc["escalation_level"] + 1
        _, rule = self._policy_rule(inc["severity"])
        name = next(x["name"] for x in self.levels() if x["level"] == level)
        who = self.recipients(inc["tenant_id"], level, exclude=actor or inc["assigned_to"])
        row = self.conn.execute(
            "insert into wg.sla_escalation(item_kind, item_id, item_ref, title, level, reason, site_id, notified,"
            " cycle, level_name, escalated_by, owner, note) values ('incident',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
            " on conflict (item_kind, item_id, level, cycle) do nothing returning id",
            (inc["id"], inc["ref"], inc["title"][:200], level, reason, inc["site_id"], who, inc["escalation_cycle"],
             name, actor, inc["assigned_to"], note)).fetchone()
        # Move even if this step is already recorded, so the timer cannot stick on it.
        self.conn.execute("update wg.incident set escalation_level = %s, level_since = now(), updated_at = now()"
                          " where id = %s", (level, inc["id"]))
        if row is None:
            return False
        why = {"response": "not acknowledged in time", "resolution": "past its resolution SLA",
               "manual": f"escalated by {actor}"}[reason]
        text = (f"Escalated to {name}: {inc['ref']} {inc['title']} ({inc['severity']}) {why}"
                + (f"; assigned to {inc['assigned_to']}" if inc["assigned_to"] else "; unassigned"))
        key = f"escalated:incident:{inc['id']}:{inc['escalation_cycle']}:{level}"
        self.notify(who, "escalated", text, inc["id"], key)
        if rule["notify_next_level"] and level < rule["max_level"]:
            above = [u for u in self.recipients(inc["tenant_id"], level + 1) if u not in who]
            self.notify(above, "escalated", f"For information: {text}", inc["id"], key)
        self.conn.execute(
            "insert into wg.incident_event(incident_id, actor, action, from_status, to_status, note)"
            " values (%s, %s, %s, %s, %s, %s)",
            (inc["id"], actor or "scheduler", f"escalated to {name}", inc["status"], inc["status"],
             f"{why.capitalize()}. Told: {', '.join(who) or 'nobody available'}" + (f". {note}" if note else "")))
        self._audit(actor or "scheduler", f"escalated level {level}", inc["id"],
                    {"ref": inc["ref"], "reason": reason, "to": who, "note": note})
        return True

    def manual(self, incident_id: str, actor: str, from_level: int, note: str) -> bool:
        """from_level is the level the person saw, so a double click or a race cannot escalate twice."""
        with self.conn.transaction():
            inc = self.conn.execute(_INCIDENT + " where i.id::text = %s or i.ref = %s for update of i",
                                    (incident_id, incident_id)).fetchone()
            if inc is None:
                return False
            if inc["status"] in STOPPED:
                raise EscalationError("A resolved incident cannot be escalated")
            if inc["escalation_level"] != from_level:
                raise EscalationError("This incident has already been escalated. Reload and check its level")
            if from_level >= TOP_LEVEL:
                raise EscalationError("This incident is already at the highest level")
            if not self._escalate(inc, "manual", actor, note):
                raise EscalationError("That escalation step is already recorded")
        return True

    def run(self, now: datetime | None = None) -> int:
        """Apply the timers. Safe to run as often as you like, and from several servers."""
        now = now or datetime.now(timezone.utc)
        ids = [r["id"] for r in self.conn.execute(
            "select i.id from wg.incident i join wg.escalation_rule r on r.severity = i.severity"
            " where i.status not in ('pending_approval', 'closed') and i.escalation_level < r.max_level"
            " order by i.created_at").fetchall()]
        done = 0
        for incident_id in ids:
            with self.conn.transaction():
                # Read again under a row lock: it may have been acknowledged or resolved since the list was made.
                inc = self.conn.execute(_INCIDENT + " where i.id = %s for update of i skip locked",
                                        (incident_id,)).fetchone()
                if inc is None:
                    continue
                policy, rule = self._policy_rule(inc["severity"])
                step = next_step(inc, policy, rule, self._level_reason(inc))
                if step and now >= step[0]:
                    done += self._escalate(inc, step[1], None, None)
        return done
