"""Chlorination control evidence. It reads existing records and stores what people did. It never doses,
suggests a quantity or commands equipment."""

from datetime import date, datetime, timedelta, timezone

from .agent_tools import BAD_BITS
from .analyser_monitor import status as analyser_status
from .incident_repo import IncidentRepo

IST = timezone(timedelta(hours=5, minutes=30))
NORMAL, ATTENTION, PENDING, NO_DATA, INVALID = "normal", "attention", "pending", "no_data", "invalid"


# view: (bucket, default days shown, longest range in days)
VIEWS = {"hourly": ("hour", 7, 31), "daily": ("day", 90, 366), "monthly": ("month", 730, 3660)}


class ChlorinationError(ValueError):
    pass


def _card(state: str, text: str) -> dict:
    return {"state": state, "text": text}


def reading_state(a: dict | None) -> dict:
    if not a or a["validity"] == "no_data":
        return _card(NO_DATA, "No chlorine analyser reading")
    shown = f"{a['value']:g} mg/L"
    if a["validity"] == "invalid":
        return _card(INVALID, f"{shown} is not a usable reading")
    if a["validity"] == "stale":
        return _card(NO_DATA, f"Last reading {shown} is out of date")
    if a["validity"] == "suspect" or a["limit"] == "needs_verification" or a["calibration"] != "approved":
        why = "suspicious reading" if a["validity"] == "suspect" else "analyser calibration not approved"
        return _card(PENDING, f"{shown}: {why}; verify with an FRC test")
    return _card(ATTENTION if a["limit"] == "violation" else NORMAL, shown)


def equipment_state(units: list[dict], checks: list[dict]) -> dict:
    if not units:
        return _card(NO_DATA, "No chlorination equipment on record")
    worst = []
    for u in units:
        last = next((c for c in checks if c["unit_id"] == u["id"] and c["verified_by"]), None)
        if not u["approved_by"]:
            worst.append(_card(PENDING, f"{u['name']}: installation not approved"))
        elif not last:
            worst.append(_card(PENDING, f"{u['name']}: working status not verified"))
        elif not last["working"]:
            worst.append(_card(ATTENTION, f"{u['name']}: verified not working"))
        else:
            worst.append(_card(NORMAL, f"{len(units)} unit(s) verified working"))
    return min(worst, key=lambda c: [ATTENTION, PENDING, NORMAL].index(c["state"]))


def frc_state(units: list[dict], tests: list[dict], waiting: int, now: datetime) -> dict:
    if not tests:
        return _card(PENDING, f"{waiting} test(s) awaiting approval") if waiting else _card(NO_DATA, "No approved FRC test")
    t = tests[0]
    shown = f"{t['value']:g} mg/L on {t['collected_at'].astimezone(IST):%d %b %H:%M}"
    if t["outcome"] == "fail":
        return _card(ATTENTION, f"Failed: {shown}")
    hours = min((u["frc_interval_hours"] for u in units if u["frc_interval_hours"] and u["approved_by"]), default=None)
    if hours is None:
        return _card(PENDING, f"{shown}; no approved test frequency set")
    if now - t["collected_at"] > timedelta(hours=hours):
        return _card(ATTENTION, f"Test overdue (every {hours} h); last {shown}")
    return _card(NORMAL, shown)


class ChlorinationRepo:
    def __init__(self, conn):
        self.conn = conn

    def _all(self, sql, args=()):
        return self.conn.execute(sql, args).fetchall()

    def _one(self, sql, args=()):
        return self.conn.execute(sql, args).fetchone()

    def _site(self, code: str):
        row = self._one("select id from wg.site where code = %s", (code,))
        if not row:
            raise LookupError("Site not found")
        return row["id"]

    def _audit(self, actor, action, entity_id):
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id) values (%s,%s,'chlorination',%s)",
                          (actor, action, str(entity_id)))

    def overview(self, code: str, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        site = self._site(code)
        units = self._all(
            "select u.id::text, u.name, u.serial_no, u.installation_ref, u.installed_on, u.approved_by, u.created_by, "
            "u.frc_interval_hours, u.frc_interval_ref, m.ref as schedule_ref, m.next_due, m.last_done_on, "
            "exists (select 1 from wg.maintenance_record r where r.schedule_id = m.id and r.review_status = 'submitted') as waiting, "
            "exists (select 1 from wg.maintenance_record r where r.schedule_id = m.id and r.review_status = 'approved') as done "
            "from wg.chlorination_unit u left join wg.maintenance_schedule m on m.id = u.schedule_id "
            "where u.site_id = %s order by u.name", (site,))
        records = self._all(
            "select r.id::text, r.unit_id::text, r.kind, r.happened_at, r.working, r.quantity::float8 as quantity, r.quantity_unit, "
            "r.chemical, r.note, r.recorded_by, r.verified_by, p.title || ' (' || p.reference || ')' as sop, i.ref as incident "
            "from wg.chlorination_record r left join wg.treatment_sop p on p.id = r.sop_id left join wg.incident i on i.id = r.incident_id "
            "where r.site_id = %s order by r.happened_at desc limit 200", (site,))
        tests = self._all(
            "select * from (select s.sample_code as code, 'laboratory' as source, s.collected_at, r.value::float8 as value, r.outcome "
            "  from wg.lab_result r join wg.lab_sample s on s.id = r.sample_id "
            "  where s.site_id = %s and s.status = 'approved' and s.water_type = 'treated' and r.parameter = 'chlorine' "
            " union all select x.test_code, 'field kit', x.captured_at, r.value::float8, r.outcome from wg.ftk_result r "
            "  join wg.ftk_test x on x.id = r.test_id "
            "  where x.site_id = %s and x.status = 'approved' and x.water_type = 'treated' and r.parameter = 'chlorine') t "
            "order by collected_at desc limit 50", (site, site))
        waiting = self._one(
            "select (select count(*) from wg.lab_sample s where s.site_id = %s and s.status = 'tested') + "
            "(select count(*) from wg.ftk_test x where x.site_id = %s and x.status not in ('approved','rejected')) as n",
            (site, site))["n"]
        limit = self._one("select min_value::float8 as min, max_value::float8 as max, standard from wg.lab_limit where parameter = 'chlorine'")
        analyser = self._analyser(code, now)
        today = now.astimezone(IST).date()
        if not any(u["schedule_ref"] for u in units):
            maintenance = _card(NO_DATA, "No maintenance schedule linked")
        elif any(u["next_due"] and u["next_due"] < today for u in units):
            maintenance = _card(ATTENTION, "Maintenance overdue: " + ", ".join(u["schedule_ref"] for u in units if u["next_due"] and u["next_due"] < today))
        elif any(u["waiting"] or (u["schedule_ref"] and not u["done"]) for u in units) or any(not u["schedule_ref"] for u in units):
            maintenance = _card(PENDING, "Maintenance evidence incomplete or awaiting approval")
        else:
            maintenance = _card(NORMAL, "Next due " + min(u["next_due"] for u in units).strftime("%d %b %Y"))
        cards = {"equipment": equipment_state(units, [r for r in records if r["kind"] == "function_check"]),
                 "reading": reading_state(analyser), "maintenance": maintenance,
                 "frc": frc_state(units, tests, waiting, now)}
        for r in records:  # the retest is the first approved FRC result collected after the action
            if r["kind"] == "corrective":
                after = [t for t in tests if t["collected_at"] > r["happened_at"]]
                r["retest"] = after[-1] if after else None
        incidents = self._all("select ref, title, status from wg.incident where site_id = %s and status <> 'closed' "
                              "and (category = 'water_quality' or id in (select incident_id from wg.chlorination_incident where site_id = %s)) "
                              "order by created_at desc", (site, site))
        linked = {r["issue"]: r["ref"] for r in self._all(
            "select c.issue, i.ref from wg.chlorination_incident c join wg.incident i on i.id = c.incident_id "
            "where c.site_id = %s and i.status <> 'closed'", (site,))}
        actions = [{"issue": key, "text": c["text"], "state": c["state"], "incident": linked.get(key)}
                   for key, c in cards.items() if c["state"] != NORMAL]
        actions += [{"issue": "retest", "text": f"Corrective action of {r['happened_at'].astimezone(IST):%d %b %H:%M} has no approved retest",
                     "state": PENDING, "incident": r["incident"]} for r in records if r["kind"] == "corrective" and not r["retest"]]
        return {"cards": cards, "analyser": analyser, "limit": limit, "units": units, "records": records,
                "tests": tests, "incidents": incidents, "actions": actions,
                "sops": self._all("select id::text, title, reference, created_by, approved_by from wg.treatment_sop where site_id = %s order by title", (site,)),
                "schedules": self._all("select id::text, ref, title from wg.maintenance_schedule where site_id = %s and active order by ref", (site,))}

    def _analyser(self, code: str, now: datetime) -> dict | None:
        rows = [a for a in analyser_status(self.conn, site=code, now=now) if a["water"] == "treated" and self._is_chlorine(a["num"])]
        return max(rows, key=lambda a: a["at"] or datetime.min.replace(tzinfo=timezone.utc), default=None)

    def trend(self, code: str, view: str, start: date | None, end: date | None) -> dict:
        """Buckets of the analyser's actual readings in IST. Empty buckets are returned so gaps stay visible."""
        self._site(code)
        unit, days, longest = VIEWS[view]
        analyser = self._analyser(code, datetime.now(timezone.utc))
        last = analyser and analyser["at"]
        end = end or (last.astimezone(IST).date() if last else datetime.now(IST).date())
        start = start or end - timedelta(days=days - 1)
        if unit == "month":
            start = start.replace(day=1)
        if not 0 <= (end - start).days < longest:
            raise ChlorinationError(f"Choose a {view} range of 1 to {longest} days")
        points = []
        if analyser:
            points = self._all(
                f"""with b as (select generate_series(date_trunc('{unit}', %(start)s::timestamp),
                        date_trunc('{unit}', %(end)s::date + time '23:59'), interval '1 {unit}') as at),
                    r as (select date_trunc('{unit}', ts at time zone 'Asia/Kolkata') as at,
                        avg(value) filter (where quality & %(bad)s = 0) as value,
                        min(value) filter (where quality & %(bad)s = 0) as low,
                        max(value) filter (where quality & %(bad)s = 0) as high,
                        count(*) filter (where quality & %(bad)s = 0) as reliable,
                        count(*) filter (where quality & %(bad)s <> 0) as unreliable
                        from wg.observation where tag_num = %(num)s and value is not null
                        and ts >= %(start)s::timestamp at time zone 'Asia/Kolkata'
                        and ts < (%(end)s::date + 1)::timestamp at time zone 'Asia/Kolkata' group by 1)
                    select to_char(b.at, 'YYYY-MM-DD"T"HH24:MI:SS"+05:30"') as at, r.value::float8 as value,
                        r.low::float8 as low, r.high::float8 as high, coalesce(r.reliable, 0) as reliable,
                        coalesce(r.unreliable, 0) as unreliable
                    from b left join r using (at) order by b.at""",
                {"start": start, "end": end, "num": analyser["num"], "bad": BAD_BITS})
        return {"view": view, "start": start, "end": end, "points": points}

    def _is_chlorine(self, num: int) -> bool:
        return bool(self._one("select 1 from wg.tag where num = %s and quantity = 'chlorine'", (num,)))

    def add_unit(self, actor: str, code: str, b: dict) -> None:
        site = self._site(code)
        if b["schedule_id"] and not self._one("select 1 from wg.maintenance_schedule where id = %s and site_id = %s", (b["schedule_id"], site)):
            raise ChlorinationError("That maintenance schedule is for another site")
        if b["frc_interval_hours"] and not b["frc_interval_ref"]:
            raise ChlorinationError("Give the approved order that sets the test frequency")
        if self._one("select 1 from wg.chlorination_unit where site_id = %s and lower(name) = lower(%s)", (site, b["name"])):
            raise ChlorinationError("This equipment is already on record")
        row = self._one("insert into wg.chlorination_unit(site_id, name, serial_no, installation_ref, installed_on, schedule_id, "
                        "frc_interval_hours, frc_interval_ref, created_by) values (%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id",
                        (site, b["name"], b["serial_no"], b["installation_ref"], b["installed_on"], b["schedule_id"],
                         b["frc_interval_hours"], b["frc_interval_ref"], actor))
        self._audit(actor, "chlorination.unit", row["id"])

    def add_sop(self, actor: str, code: str, title: str, reference: str) -> None:
        row = self._one("insert into wg.treatment_sop(site_id, title, reference, created_by) values (%s,%s,%s,%s) returning id",
                        (self._site(code), title, reference, actor))
        self._audit(actor, "chlorination.sop", row["id"])

    def approve(self, actor: str, what: str, item_id: str) -> None:
        table, author, col = {"unit": ("chlorination_unit", "created_by", "approved"), "sop": ("treatment_sop", "created_by", "approved"),
                              "check": ("chlorination_record", "recorded_by", "verified")}[what]
        row = self._one(f"select {author} as author, {col}_by as done from wg.{table} where id = %s for update", (item_id,))
        if not row:
            raise LookupError("Not found")
        if row["done"]:
            raise ChlorinationError("Already approved")
        if row["author"].lower() == actor.lower():
            raise ChlorinationError("Another officer must approve what you entered")
        self.conn.execute(f"update wg.{table} set {col}_by = %s, {col}_at = now() where id = %s", (actor, item_id))
        self._audit(actor, f"chlorination.approve.{what}", item_id)

    def record(self, actor: str, code: str, b: dict) -> None:
        site = self._site(code)
        if b["unit_id"] and not self._one("select 1 from wg.chlorination_unit where id = %s and site_id = %s", (b["unit_id"], site)):
            raise ChlorinationError("That equipment is at another site")
        if b["kind"] == "function_check" and not (b["unit_id"] and b["working"] is not None):
            raise ChlorinationError("Choose the equipment and whether it is working")
        if b["kind"] == "dosing" and not (b["quantity"] and b["quantity_unit"] and b["chemical"]):
            raise ChlorinationError("Enter the chemical and the quantity actually dosed")
        if b["sop_id"] and not self._one("select 1 from wg.treatment_sop where id = %s and site_id = %s and approved_by is not null", (b["sop_id"], site)):
            raise ChlorinationError("Only an approved SOP of this site can be referenced")
        incident = None
        if b["incident_ref"]:
            incident = self._one("select id from wg.incident where ref = %s and site_id = %s", (b["incident_ref"], site))
            if not incident:
                raise ChlorinationError("That incident is not at this site")
        row = self._one("insert into wg.chlorination_record(site_id, unit_id, kind, happened_at, working, quantity, quantity_unit, chemical, "
                        "note, sop_id, incident_id, recorded_by) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id",
                        (site, b["unit_id"], b["kind"], b["happened_at"], b["working"], b["quantity"], b["quantity_unit"], b["chemical"],
                         b["note"], b["sop_id"], incident and incident["id"], actor))
        self._audit(actor, f"chlorination.{b['kind']}", row["id"])

    def raise_incident(self, actor: str, code: str, issue: str) -> str:
        """An officer's click. An open incident for the same issue is returned instead of a second one."""
        site = self._site(code)
        self.conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"cl:{site}:{issue}",))
        action = next((a for a in self.overview(code)["actions"] if a["issue"] == issue), None)
        if not action:
            raise ChlorinationError("There is no pending issue of this kind")
        if action["incident"]:
            return action["incident"]
        made = IncidentRepo(self.conn).create(title=f"Chlorination: {action['text']}"[:200], severity="high" if action["state"] == ATTENTION else "medium",
                                              category="water_quality" if issue in ("reading", "frc", "retest") else "equipment",
                                              actor=actor, description="Raised from chlorination control evidence. Verify on site.", site_code=code)
        ref = made["ref"]
        self.conn.execute("insert into wg.chlorination_incident(site_id, issue, incident_id) "
                          "select %s, %s, id from wg.incident where ref = %s", (site, issue, ref))
        return ref


def notify(conn) -> int:
    """Tell operators once per site, issue and day. Runs with the maintenance scheduler."""
    sites = conn.execute("select distinct s.code, sc.tenant_id from wg.chlorination_unit u join wg.site s on s.id = u.site_id "
                         "join wg.scheme sc on sc.id = s.scheme_id").fetchall()
    day = datetime.now(IST).date()
    told = 0
    for s in sites:
        for a in ChlorinationRepo(conn).overview(s["code"])["actions"]:
            told += len(conn.execute(
                "insert into wg.notification(username, kind, title, dedupe_key) select u.username, %s, %s, %s from wg.app_user u "
                "join wg.role_permission p on p.role = u.role and p.permission = 'chlorination.record' "
                "where u.active and (u.tenant_id is null or u.tenant_id = %s) on conflict (username, dedupe_key) do nothing returning id",
                ("overdue" if a["state"] == ATTENTION else "due", f"Chlorination {s['code']}: {a['text']}"[:500],
                 f"cl:{s['code']}:{a['issue']}:{day}", s["tenant_id"])).fetchall())
    return told
