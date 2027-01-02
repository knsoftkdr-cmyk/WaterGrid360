"""Water testing calendar: recurring periods worked out from targets, matched to approved test records."""

import calendar
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
MONTHS = {"monthly": 1, "quarterly": 3, "half_yearly": 6, "yearly": 12}
RANK = {"high": 0, "medium": 1, "low": 2}
REMIND_DAYS = 2
OVERDUE_DAYS = 90  # how far back unmet periods stay listed and reminded


def due_date(first_due: date, frequency: str, n: int) -> date:
    """The n-th due date; month steps count from the first one, so a 31st does not drift to the 28th."""
    if frequency not in MONTHS:
        return first_due + timedelta(days=n * (1 if frequency == "daily" else 7))
    year, month = divmod(first_due.year * 12 + first_due.month - 1 + n * MONTHS[frequency], 12)
    last = calendar.monthrange(year, month + 1)[1]
    end_of_month = first_due.day == calendar.monthrange(first_due.year, first_due.month)[1]
    return date(year, month + 1, last if end_of_month else min(first_due.day, last))


def occurrences(target: dict, until: date) -> list[dict]:
    """Periods that have started by `until`. An ended target keeps only the periods that closed before it ended."""
    out, n = [], 0
    while True:
        start = due_date(target["first_due"], target["frequency"], n - 1) + timedelta(days=1)
        due = due_date(target["first_due"], target["frequency"], n)
        if start > until or (target["ended_on"] and due >= target["ended_on"]):
            return out
        out.append({**target, "start": start, "due": due})
        n += 1


def schedule(targets: list[dict], tests: list[dict], today: date) -> dict:
    """tests: approved records only, each with id, test_type, site, water_type, day."""
    month_start = today.replace(day=1)
    month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    periods = sorted((o for t in targets for o in occurrences(t, month_end)),
                     key=lambda o: (o["due"], RANK[o["priority"]]))
    used: set = set()
    for p in periods:
        wanted = p["tests_per_period"]
        for t in sorted(tests, key=lambda t: t["day"]):
            if not wanted:
                break
            if (t["id"] not in used and (t["test_type"], t["site"], t["water_type"])
                    == (p["test_type"], p["site"], p["water_type"]) and p["start"] <= t["day"] <= p["due"]):
                used.add(t["id"])  # one record never counts twice
                wanted -= 1
        p["approved"] = p["tests_per_period"] - wanted
    current = [p for p in periods if p["due"] >= month_start and p["start"] <= month_end]
    planned = sum(p["tests_per_period"] for p in current)
    approved = sum(p["approved"] for p in current)
    missed = sum(p["tests_per_period"] - p["approved"] for p in current if p["due"] < today)
    items = [{k: p[k] for k in ("site", "site_name", "test_type", "water_type", "priority", "frequency")}
             | {"target_id": str(p["id"]), "due": p["due"].isoformat(), "start": p["start"].isoformat(),
                "planned": p["tests_per_period"], "approved": p["approved"],
                "pending": p["tests_per_period"] - p["approved"], "overdue": p["due"] < today}
             for p in periods
             if p["approved"] < p["tests_per_period"] and p["due"] >= today - timedelta(days=OVERDUE_DAYS)]
    return {"month": month_start.isoformat(),
            "summary": {"planned": planned, "approved": approved, "pending": planned - approved - missed,
                        "overdue": missed, "percent": round(100 * approved / planned, 1) if planned else None},
            "items": items}


class CalendarError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _targets(conn) -> list[dict]:
    return conn.execute(
        "select x.id, s.code as site, s.name as site_name, x.test_type, x.water_type, x.frequency, x.tests_per_period,"
        " x.priority, x.first_due, x.ended_on, x.reference, c.tenant_id from wg.test_target x"
        " join wg.site s on s.id = x.site_id join wg.scheme c on c.id = s.scheme_id"
        " where s.merged_into is null order by s.name").fetchall()


def _approved_tests(conn) -> list[dict]:
    return conn.execute(
        "select 'L' || x.id::text as id, 'laboratory' as test_type, s.code as site, x.water_type,"
        " (x.collected_at at time zone 'Asia/Kolkata')::date as day from wg.lab_sample x"
        " join wg.site s on s.id = x.site_id where x.status = 'approved'"
        " union all select 'F' || x.id::text, 'field', s.code, x.water_type,"
        " (x.captured_at at time zone 'Asia/Kolkata')::date from wg.ftk_test x"
        " join wg.site s on s.id = x.site_id where x.status = 'approved'").fetchall()


def send_reminders(conn, today: date | None = None) -> int:
    """Due-soon and overdue notices in the existing notification list. Safe to run again and again."""
    today = today or datetime.now(IST).date()
    tests, sent = _approved_tests(conn), 0
    by_tenant: dict = {}
    for t in _targets(conn):
        by_tenant.setdefault(t["tenant_id"], []).append(t)
    for tenant, targets in by_tenant.items():
        for item in schedule(targets, tests, today)["items"]:
            due = date.fromisoformat(item["due"])
            if not item["overdue"] and (due - today).days > REMIND_DAYS:
                continue
            kind = "test_overdue" if item["overdue"] else "test_due"
            title = (f"{item['test_type'].title()} testing {'overdue' if item['overdue'] else 'due'}: "
                     f"{item['site_name']}, {item['water_type']} water, {item['pending']} test(s), due {item['due']}")
            sent += len(conn.execute(
                "insert into wg.notification(username, kind, title, dedupe_key)"
                " select u.username, %s, %s, %s from wg.app_user u join wg.role_permission p on p.role = u.role"
                " and p.permission = %s where u.active and (u.tenant_id is null or u.tenant_id = %s)"
                " on conflict (username, dedupe_key) do nothing returning id",
                (kind, title, f"{kind}:{item['target_id']}:{item['due']}",
                 "lab.collect" if item["test_type"] == "laboratory" else "ftk.test", tenant)).fetchall())
    return sent


class CalendarRepo:
    def __init__(self, conn):
        self.conn = conn

    def overview(self, test_type: str) -> dict:
        targets = [t for t in _targets(self.conn) if t["test_type"] == test_type]
        return {**schedule(targets, _approved_tests(self.conn), datetime.now(IST).date()),
                "targets": [{k: t[k] for k in ("id", "site_name", "water_type", "frequency", "tests_per_period",
                                               "priority", "first_due", "reference")}
                            for t in targets if not t["ended_on"]]}

    def _audit(self, actor: str, action: str, entity_id: str) -> None:
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id) values (%s, %s, 'test_target', %s)",
                          (actor, action, entity_id))

    def add(self, actor: str, t: dict) -> None:
        with self.conn.transaction():
            site = self.conn.execute("select id from wg.site where code = %s and merged_into is null",
                                     (t["site"],)).fetchone()
            if site is None:
                raise CalendarError(422, "Choose a registered site")
            row = self.conn.execute(
                "insert into wg.test_target(site_id, test_type, water_type, frequency, tests_per_period, priority,"
                " first_due, reference, created_by) values (%s,%s,%s,%s,%s,%s,%s,%s,%s)"
                " on conflict do nothing returning id",
                (site["id"], t["test_type"], t["water_type"], t["frequency"], t["tests_per_period"], t["priority"],
                 t["first_due"], t["reference"], actor)).fetchone()
            if row is None:
                raise CalendarError(409, "An active target with this site, water and frequency already exists")
            self._audit(actor, "testing.target_added", str(row["id"]))

    def end(self, actor: str, target_id: str) -> None:
        with self.conn.transaction():
            row = self.conn.execute("update wg.test_target set ended_on = %s, ended_by = %s where id::text = %s"
                                    " and ended_on is null returning id",
                                    (datetime.now(IST).date(), actor, target_id)).fetchone()
            if row is None:
                raise CalendarError(404, "Target not found or already ended")
            self._audit(actor, "testing.target_ended", target_id)
