"""Task 088: field testing kit results. Values are only what the officer read from the kit."""

from datetime import date, datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from .lims import LabError, approved_results, outcome
from .nonconformance import record

IST = timezone(timedelta(hours=5, minutes=30))
# A test is judged against the records on the day it was made, not the day it was uploaded.
FLAGS_SQL = """
    (select k.valid_until from wg.ftk_kit k where k.scheme_id = s.scheme_id and k.code = x.kit_code) as kit_until,
    exists (select 1 from wg.ftk_training t where t.scheme_id = s.scheme_id and lower(t.username) = lower(x.tested_by)
            and (x.captured_at at time zone 'Asia/Kolkata')::date between t.trained_on and t.valid_until) as trained
"""


def flags(tested_on: date, kit_until: date | None, reagent_expiry: date, trained: bool) -> list[str]:
    found = []
    if kit_until is None:
        found.append("Kit not registered")
    elif kit_until < tested_on:
        found.append("Kit expired")
    if reagent_expiry < tested_on:
        found.append("Reagent expired")
    if not trained:
        found.append("Operator not verified")
    return found


def submission_problem(day: date, kit_until: date | None, reagent_expiry: date,
                       training: list[tuple[date, date]]) -> str | None:
    """Why a test made on `day` may not be submitted, or None. `training`: (trained_on, valid_until) of the officer."""
    problems = []
    if not any(start <= day <= end for start, end in training):
        problems.append("Training expired. Please renew your training." if any(end < day for _, end in training)
                        else "Training required. Contact your administrator.")
    if kit_until is None:
        problems.append("This kit is not registered. Choose a registered kit.")
    elif kit_until < day:
        problems.append("This kit had expired on the test date. Choose a valid kit.")
    if reagent_expiry < day:
        problems.append("The reagent had expired on the test date. Use an unexpired reagent.")
    return " ".join(problems) or None


def water_quality_results(conn, site: str | None = None) -> list[dict]:
    """Verified laboratory and field results together, each labelled: the source for Task 322 reports."""
    lab = [{**r, "source": "laboratory"} for r in approved_results(conn, site)]
    field = conn.execute(
        "select s.code as site, x.test_code as sample_code, x.water_type, x.captured_at as collected_at, x.reviewed_at,"
        " r.parameter, r.value::float as value, r.unit, 'Field testing kit' as method, r.outcome, 'field kit' as source"
        " from wg.ftk_result r join wg.ftk_test x on x.id = r.test_id join wg.site s on s.id = x.site_id"
        " where x.status = 'approved' and (%s::text is null or s.code = %s)", (site, site)).fetchall()
    return sorted([*lab, *field], key=lambda r: r["collected_at"], reverse=True)


class FtkRepo:
    def __init__(self, conn):
        self.conn = conn

    def _audit(self, actor: str, action: str, entity_id: str, detail: dict) -> None:
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail)"
                          " values (%s, %s, 'ftk', %s, %s)", (actor, action, entity_id, Jsonb(detail)))

    def overview(self) -> dict:
        tests = self.conn.execute(
            "select x.id::text, x.test_code, x.status, x.water_type, s.code as site, s.name as site_name, x.kit_code,"
            " x.reagent_lot, x.reagent_expiry, x.lat, x.lon, x.accuracy_m, x.captured_at, x.received_at, x.tested_by,"
            " (select i.ref from wg.wq_failure f join wg.incident i on i.id = f.incident_id where f.sample_id = x.id and not f.passed limit 1) as incident_ref,"
            " x.note, x.reviewed_by, x.reviewed_at, x.review_note," + FLAGS_SQL + ","
            " array(select p.id::text from wg.ftk_photo p where p.test_id = x.id) as photo_ids,"
            " (select coalesce(json_agg(json_build_object('name', l.name, 'value', r.value, 'unit', r.unit,"
            "   'outcome', r.outcome) order by l.name), '[]') from wg.ftk_result r"
            "   join wg.lab_limit l using (parameter) where r.test_id = x.id) as results"
            " from wg.ftk_test x join wg.site s on s.id = x.site_id order by x.captured_at desc limit 300").fetchall()
        for t in tests:
            day = t["captured_at"].astimezone(IST).date()
            kit_until, trained = t.pop("kit_until"), t.pop("trained")
            t["flags"] = [] if t["status"] == "approved" else flags(day, kit_until, t["reagent_expiry"], trained)
        return {
            "tests": tests,
            "sites": self.conn.execute("select code, name from wg.site where merged_into is null"
                                       " and status <> 'inactive' order by name").fetchall(),
            "parameters": self.conn.execute("select parameter, name, unit from wg.lab_limit order by name").fetchall(),
            "kits": self.conn.execute("select code, valid_until from wg.ftk_kit order by code").fetchall(),
            "training": self.conn.execute("select username, trained_on, valid_until, reference from wg.ftk_training"
                                          " order by trained_on desc").fetchall(),
        }

    def submit(self, actor: str, body: dict, photos: list[bytes]) -> str:
        with self.conn.transaction():
            old = self.conn.execute("select test_code, tested_by from wg.ftk_test where client_id = %s",
                                    (body["client_id"],)).fetchone()
            if old:
                if old["tested_by"] != actor:
                    raise LabError(409, "This capture was already sent by another user")
                return old["test_code"]
            site = self.conn.execute("select id, scheme_id from wg.site where code = %s and merged_into is null",
                                     (body["site"],)).fetchone()
            if site is None:
                raise LabError(422, "Choose a registered site")
            # judged on the day of the test, so a test made offline while everything was valid still arrives
            kit = self.conn.execute("select valid_until from wg.ftk_kit where scheme_id = %s and code = %s",
                                    (site["scheme_id"], body["kit_code"])).fetchone()
            training = self.conn.execute(
                "select trained_on, valid_until from wg.ftk_training where scheme_id = %s and lower(username) = lower(%s)",
                (site["scheme_id"], actor)).fetchall()
            problem = submission_problem(body["captured_at"].astimezone(IST).date(), kit and kit["valid_until"],
                                         body["reagent_expiry"], [(t["trained_on"], t["valid_until"]) for t in training])
            if problem:
                raise LabError(422, problem)
            limits = {r["parameter"]: r for r in self.conn.execute("select * from wg.lab_limit").fetchall()}
            results = body["results"]
            if len({r["parameter"] for r in results}) != len(results) or any(r["parameter"] not in limits for r in results):
                raise LabError(422, "Give each known parameter once")
            new = self.conn.execute(
                "insert into wg.ftk_test(client_id, site_id, water_type, kit_code, reagent_lot, reagent_expiry, lat, lon,"
                " accuracy_m, captured_at, tested_by, note) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
                " on conflict (client_id) do nothing returning id, test_code",
                (body["client_id"], site["id"], body["water_type"], body["kit_code"], body["reagent_lot"],
                 body["reagent_expiry"], body["lat"], body["lon"], body["accuracy_m"], body["captured_at"], actor,
                 body["note"])).fetchone()
            if new is None:
                raise LabError(503, "Already being saved; try again")
            for r in results:
                lim = limits[r["parameter"]]
                self.conn.execute(
                    "insert into wg.ftk_result(test_id, parameter, value, unit, min_value, max_value, outcome)"
                    " values (%s,%s,%s,%s,%s,%s,%s)",
                    (new["id"], r["parameter"], r["value"], lim["unit"], lim["min_value"], lim["max_value"],
                     outcome(r["value"], lim["min_value"], lim["max_value"], bool(lim["approved_by"]), body["water_type"])))
            for data in photos:
                self.conn.execute("insert into wg.ftk_photo(test_id, data) values (%s, %s)", (new["id"], data))
            self._audit(actor, "ftk.submit", new["test_code"], {"site": body["site"], "kit": body["kit_code"]})
        return new["test_code"]

    def review(self, test_id: str, actor: str, approve: bool, note: str | None) -> None:
        with self.conn.transaction():
            row = self.conn.execute(
                "select x.test_code, x.status, x.tested_by, x.captured_at, x.reagent_expiry," + FLAGS_SQL +
                " from wg.ftk_test x join wg.site s on s.id = x.site_id where x.id::text = %s for update of x",
                (test_id,)).fetchone()
            if row is None:
                raise LabError(404, "Test not found")
            if row["status"] != "pending":
                raise LabError(409, "This test was already reviewed")
            if row["tested_by"].lower() == actor.lower():
                raise LabError(403, "Another officer must review your own test")
            problems = flags(row["captured_at"].astimezone(IST).date(), row["kit_until"], row["reagent_expiry"],
                             row["trained"])
            if approve and problems:
                raise LabError(409, f"Cannot approve: {', '.join(problems)}")
            status = "approved" if approve else "rejected"
            self.conn.execute("update wg.ftk_test set status = %s, reviewed_by = %s, reviewed_at = now(),"
                              " review_note = %s where id::text = %s", (status, actor, note, test_id))
            self._audit(actor, f"ftk.{status}", row["test_code"], {"reason": note, "flags": problems})
            if approve:
                record(self.conn, "field", test_id, actor)

    def _scheme(self):
        row = self.conn.execute("select scheme_id from wg.site order by code limit 1").fetchone()
        if row is None:
            raise LabError(409, "No scheme is registered")
        return row["scheme_id"]

    def save_kit(self, actor: str, code: str, valid_until: date) -> None:
        with self.conn.transaction():
            self.conn.execute(
                "insert into wg.ftk_kit(scheme_id, code, valid_until, registered_by) values (%s,%s,%s,%s)"
                " on conflict (scheme_id, code) do update set valid_until = excluded.valid_until,"
                " registered_by = excluded.registered_by", (self._scheme(), code, valid_until, actor))
            self._audit(actor, "ftk.kit", code, {"valid_until": valid_until.isoformat()})

    def save_training(self, actor: str, username: str, trained_on: date, valid_until: date, reference: str) -> None:
        if username.lower() == actor.lower():
            raise LabError(403, "Another officer must record your training")
        if valid_until < trained_on:
            raise LabError(422, "The validity ends before the training date")
        with self.conn.transaction():
            self.conn.execute(
                "insert into wg.ftk_training(scheme_id, username, trained_on, valid_until, reference, recorded_by)"
                " values (%s,%s,%s,%s,%s,%s) on conflict (scheme_id, username, trained_on) do update set"
                " valid_until = excluded.valid_until, reference = excluded.reference, recorded_by = excluded.recorded_by",
                (self._scheme(), username, trained_on, valid_until, reference, actor))
            self._audit(actor, "ftk.training", username, {"valid_until": valid_until.isoformat(), "reference": reference})

    def photo(self, photo_id: str) -> bytes | None:
        row = self.conn.execute("select data from wg.ftk_photo where id::text = %s", (photo_id,)).fetchone()
        return bytes(row["data"]) if row else None
