"""Business rules (task 2). A change to a live rule is proposed, approved by a second person and applied on its date.

The live rules stay in their own tables, so the quality engine, alert engine and SLA engine need no change. A database
trigger keeps every version in wg.rule_history; published report snapshots store the versions they were made with.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from .workflow import WorkflowError, WorkflowRepo

IST = timezone(timedelta(hours=5, minutes=30))
SEVERITY = ("info", "warning", "critical")
# domain -> field -> (type, minimum). Only these can be changed here.
FIELDS: dict[str, dict[str, tuple]] = {
    "quality": {"enabled": (bool, None), "severity": (str, None), "params": (dict, None)},
    "alert": {"enabled": (bool, None), "severity": (str, None), "threshold": (float, None), "clear_at": (float, None),
              "hold_minutes": (int, 0), "auto_incident": (bool, None)},
    "sla": {"response_minutes": (int, 1), "resolution_minutes": (int, 1), "warn_minutes": (int, 0),
            "escalate_after_minutes": (int, 0), "escalate_admin_after_minutes": (int, 0)},
}
TABLE = {"quality": ("wg.quality_rule", "code = %s"), "alert": ("wg.alert_rule", "code = %s"),
         "sla": ("wg.sla_policy", "kind || ':' || level = %s")}


def _is(value, kind) -> bool:
    if kind is bool:
        return isinstance(value, bool)
    if kind in (int, float):
        return not isinstance(value, bool) and isinstance(value, int if kind is int else (int, float))
    return isinstance(value, kind)


def check_change(domain: str, live: dict, changes: dict) -> dict:
    """The fields that really change, or WorkflowError in plain words."""
    allowed, out = FIELDS[domain], {}
    for key, value in changes.items():
        if key not in allowed:
            raise WorkflowError(f"'{key}' cannot be changed here")
        kind, low = allowed[key]
        if not _is(value, kind):
            raise WorkflowError(f"'{key}' has the wrong kind of value")
        if low is not None and value < low:
            raise WorkflowError(f"'{key}' must be at least {low}")
        if key == "params":
            old = live["params"] or {}
            for k, v in value.items():
                if k not in old:
                    raise WorkflowError(f"This rule has no setting '{k}'")
                if not _is(v, float) or v <= 0:
                    raise WorkflowError(f"'{k}' must be a number above 0")
            value = {**old, **value}
        if value != live[key]:
            out[key] = value
    if not out:
        raise WorkflowError("Nothing is different from the rule in force")
    new = {**live, **out}
    if domain != "sla" and new["severity"] not in SEVERITY:
        raise WorkflowError("Severity must be info, warning or critical")
    if domain == "sla":
        if new["response_minutes"] is not None and new["response_minutes"] > new["resolution_minutes"]:
            raise WorkflowError("The response deadline cannot be later than the resolution deadline")
        if new["warn_minutes"] >= new["resolution_minutes"]:
            raise WorkflowError("The warning must come before the resolution deadline")
        if live["response_minutes"] is None and "response_minutes" in out:
            raise WorkflowError("This task has no response deadline")
    return out


class RuleRepo:
    def __init__(self, conn):
        self.conn = conn

    def _live(self, domain: str, code: str, lock: bool = False) -> dict | None:
        table, where = TABLE[domain]
        return self.conn.execute(f"select * from {table} where {where}" + (" for update" if lock else ""), (code,)).fetchone()

    def list(self) -> list[dict]:
        out = []
        versions = {(r["domain"], r["code"]): r for r in self.conn.execute(
            "select distinct on (domain, code) domain, code, version, valid_from, changed_by from wg.rule_history"
            " order by domain, code, version desc")}
        for domain, (table, _) in TABLE.items():
            for r in self.conn.execute(f"select * from {table}").fetchall():
                code = f"{r['kind']}:{r['level']}" if domain == "sla" else r["code"]
                v = versions.get((domain, code), {})
                out.append({"domain": domain, "code": code, "name": r.get("name") or code.replace(":", " / ").replace("_", " "),
                            "values": {k: r[k] for k in FIELDS[domain]}, "version": v.get("version"),
                            "since": v.get("valid_from"), "changed_by": v.get("changed_by")})
        return sorted(out, key=lambda r: (r["domain"], r["code"]))

    def history(self, domain: str, code: str) -> list[dict]:
        return self.conn.execute("select version, data, valid_from, changed_by from wg.rule_history"
                                 " where domain = %s and code = %s order by version desc limit 100", (domain, code)).fetchall()

    def changes(self) -> list[dict]:
        return self.conn.execute(
            "select r.*, w.ref as workflow_ref, w.state from wg.rule_change r join wg.workflow_instance w on w.id = r.workflow_id"
            " order by r.created_at desc limit 200").fetchall()

    def propose(self, domain: str, code: str, changes: dict, reason: str, effective_from: date, actor: str) -> dict:
        with self.conn.transaction():
            live = self._live(domain, code)
            if live is None:
                raise LookupError("Rule not found")
            changes = check_change(domain, live, changes)
            if effective_from < datetime.now(IST).date():
                raise WorkflowError("The start date cannot be in the past")
            if self.conn.execute("select 1 from wg.rule_change r join wg.workflow_instance w on w.id = r.workflow_id where r.domain = %s"
                                 " and r.code = %s and (w.finished_at is null or (w.state = 'approved' and r.applied_at is null))",
                                 (domain, code)).fetchone():
                raise WorkflowError("This rule already has a change waiting")
            flow = WorkflowRepo(self.conn).start("rule_change", f"Rule {code}: {', '.join(changes)}", f"{domain}:{code}", actor)
            return self.conn.execute(
                "insert into wg.rule_change(domain, code, changes, reason, effective_from, workflow_id, created_by)"
                " values (%s, %s, %s, %s, %s, %s, %s) returning *",
                (domain, code, Jsonb(changes), reason, effective_from, flow["id"], actor)).fetchone()

    def apply_due(self, workflow_id: str | None = None) -> int:
        """Put approved changes whose date has come into force. Safe to run again."""
        rows = self.conn.execute(
            "select r.*, (select e.actor from wg.workflow_event e where e.instance_id = w.id order by e.id desc limit 1) as approver"
            " from wg.rule_change r join wg.workflow_instance w on w.id = r.workflow_id"
            " where r.applied_at is null and r.effective_from <= %s and w.state = 'approved'"
            " and (%s::text is null or w.id::text = %s)"
            " order by r.effective_from, r.created_at for update of r skip locked",
            (datetime.now(IST).date(), workflow_id, workflow_id)).fetchall()
        for r in rows:
            live = self._live(r["domain"], r["code"], lock=True)
            table, where = TABLE[r["domain"]]
            changes = r["changes"]    # checked when proposed; applied as approved
            self.conn.execute("select set_config('wg.actor', %s, true)", (f"{r['created_by']}, approved by {r['approver']}",))
            sets = ", ".join(f"{k} = %s" for k in changes)
            self.conn.execute(f"update {table} set {sets} where {where}",
                              [*(Jsonb(v) if isinstance(v, dict) else v for v in changes.values()), r["code"]])
            self.conn.execute("select set_config('wg.actor', '', true)")
            self.conn.execute("update wg.rule_change set applied_at = now() where id = %s", (r["id"],))
            self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail) values (%s, 'rule applied', 'rule', %s, %s)",
                              (r["approver"], f"{r['domain']}:{r['code']}", Jsonb(changes)))
        return len(rows)

    def versions_in_force(self) -> dict[str, int]:
        return {f"{r['domain']}:{r['code']}": r["v"] for r in self.conn.execute(
            "select domain, code, max(version) v from wg.rule_history group by 1, 2")}
