"""Annual maintenance plan, built from the existing schedules and service records. Budget, manpower and spares are
not planned: there is no verified resource or cost information yet."""

from datetime import date, timedelta

from psycopg.types.json import Jsonb

from .maintenance import today_ist


def build(year: int, schedules: list[dict], records: list[dict], today: date) -> list[dict]:
    """One activity per maintenance round. "confirmed" dates are recorded (the schedule's next due date, or a round
    already done); "projected" ones are next due plus whole intervals and may move."""
    items: dict = {}

    def add(s: dict, due: date, status: str, basis: str, record: str | None = None) -> None:
        if due.year != year:
            return
        items[(s["ref"], due)] = {
            "schedule": s["ref"], "title": s["title"], "site": s["site"], "site_name": s["site_name"],
            "device": s["device"], "asset": s["device_name"] or s["component"] or "Site in general",
            "responsible": s["assigned_to"], "due": due.isoformat(), "status": status, "basis": basis, "record": record}

    by_ref = {s["ref"]: s for s in schedules}
    for s in schedules:
        if not s["active"]:
            continue
        due, basis = s["next_due"], "confirmed"
        while due.year <= year:
            # a projected date already past is not a missed round: only the recorded next due can be overdue
            if basis == "confirmed" or due >= today:
                add(s, due, "overdue" if due < today else "pending", basis)
            due, basis = due + timedelta(days=s["interval_days"]), "projected"
    for r in records:  # recorded rounds replace whatever was derived for the same date
        s = by_ref.get(r["schedule"])
        if not s or r["due_on"] is None:
            continue
        if r["review_status"] == "approved" and r["outcome"] == "completed":
            add(s, r["due_on"], "completed", "confirmed", r["ref"])
        elif r["review_status"] == "submitted":
            add(s, r["due_on"], "pending", "confirmed", r["ref"])
    return sorted(items.values(), key=lambda i: (i["due"], i["site_name"], i["title"]))


def changes(approved: list[dict], live: list[dict]) -> int:
    """Rounds added to or missing from the plan, or given to someone else, since it was approved."""
    key = lambda items: {(i["schedule"], i["due"], i["responsible"]) for i in items}  # noqa: E731
    return len(key(approved) ^ key(live))


class PlanError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class PlanRepo:
    def __init__(self, conn):
        self.conn = conn

    def _items(self, year: int) -> list[dict]:
        schedules = self.conn.execute(
            "select m.ref, m.title, m.component, m.interval_days, m.next_due, m.assigned_to, m.active, s.code as site,"
            " s.name as site_name, d.code as device, d.name as device_name from wg.maintenance_schedule m"
            " join wg.site s on s.id = m.site_id left join wg.device d on d.id = m.device_id").fetchall()
        records = self.conn.execute(
            "select r.ref, m.ref as schedule, r.due_on, r.review_status, r.outcome from wg.maintenance_record r"
            " join wg.maintenance_schedule m on m.id = r.schedule_id where r.due_on between %s and %s",
            (date(year, 1, 1), date(year, 12, 31))).fetchall()
        return build(year, schedules, records, today_ist())

    def overview(self, year: int) -> dict:
        items = self._items(year)
        versions = self.conn.execute(
            "select id::text, version, status, submitted_by, submitted_at, reviewed_by, reviewed_at, review_note,"
            " jsonb_array_length(items) as activities from wg.maintenance_plan where year = %s order by version desc",
            (year,)).fetchall()
        approved = self.conn.execute("select items from wg.maintenance_plan where year = %s and status = 'approved'"
                                     " order by version desc limit 1", (year,)).fetchone()
        return {"year": year, "items": items, "versions": versions,
                "changed_since_approval": changes(approved["items"], items) if approved else None}

    def _audit(self, actor: str, action: str, plan_id: str, note: str | None = None) -> None:
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail) values"
                          " (%s, %s, 'maintenance_plan', %s, %s)", (actor, action, plan_id, Jsonb({"note": note})))

    def submit(self, actor: str, year: int) -> None:
        with self.conn.transaction():
            scheme = self.conn.execute("select scheme_id from wg.site order by code limit 1").fetchone()
            items = self._items(year)
            if not scheme or not items:
                raise PlanError(422, "There are no activities to submit for this year")
            row = self.conn.execute(
                "insert into wg.maintenance_plan(scheme_id, year, version, items, submitted_by)"
                " select %s, %s, coalesce(max(version), 0) + 1, %s, %s from wg.maintenance_plan"
                " where scheme_id = %s and year = %s on conflict do nothing returning id::text",
                (scheme["scheme_id"], year, Jsonb(items), actor, scheme["scheme_id"], year)).fetchone()
            if row is None:
                raise PlanError(409, "A plan for this year is already waiting for approval")
            self._audit(actor, "maintenance.plan_submitted", row["id"])

    def review(self, plan_id: str, actor: str, approve: bool, note: str | None) -> None:
        with self.conn.transaction():
            row = self.conn.execute("select status, submitted_by from wg.maintenance_plan where id::text = %s for update",
                                    (plan_id,)).fetchone()
            if row is None:
                raise PlanError(404, "Plan not found")
            if row["status"] != "submitted":
                raise PlanError(409, "This plan version was already reviewed")
            if row["submitted_by"].lower() == actor.lower():
                raise PlanError(403, "Another officer must approve a plan you submitted")
            if not approve and not note:
                raise PlanError(422, "Say why the plan is returned")
            status = "approved" if approve else "returned"
            self.conn.execute("update wg.maintenance_plan set status = %s, reviewed_by = %s, reviewed_at = now(),"
                              " review_note = %s where id::text = %s", (status, actor, note, plan_id))
            self._audit(actor, f"maintenance.plan_{status}", plan_id, note)
