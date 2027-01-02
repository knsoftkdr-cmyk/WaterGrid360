"""Dynamic forms (task 3): the form is data, so a new survey needs no new code."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from .workflow import WorkflowError, WorkflowRepo

CODE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
TYPES = ("text", "number", "date", "yes_no", "choice", "photo")


class FormError(ValueError):
    pass


def check_fields(fields: list) -> list[str]:
    if not fields:
        return ["Add at least one question"]
    if len(fields) > 80:
        return ["A form can have at most 80 questions"]
    out, seen = [], set()
    for f in fields:
        code = str(f.get("code") or "")
        label = str(f.get("label") or "").strip()
        if not CODE.match(code) or not label or len(label) > 200:
            out.append(f"Question {code or label!r} needs a simple code and a label")
        if code in seen:
            out.append(f"Two questions have the code {code!r}")
        seen.add(code)
        kind = f.get("type")
        if kind not in TYPES:
            out.append(f"Question {code!r} has an unknown type")
        options = f.get("options")
        if kind == "choice" and (not isinstance(options, list) or len(options) < 2 or len(set(map(str, options))) != len(options)
                                 or not all(isinstance(o, str) and o.strip() for o in options)):
            out.append(f"Question {code!r} needs at least two different choices")
        low, high = f.get("min"), f.get("max")
        for v in (low, high):
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
                out.append(f"Question {code!r}: the limits must be numbers")
                break
        else:
            if low is not None and high is not None and low > high:
                out.append(f"Question {code!r}: the lowest value is above the highest")
    return out


def check_answers(fields: list[dict], answers: dict, photos: set[str]) -> dict:
    """Validated answers. Raises FormError listing everything that is wrong."""
    wrong, out = [], {}
    known = {f["code"] for f in fields if f["type"] != "photo"}
    wrong += [f"Unknown question {k!r}" for k in answers if k not in known]
    for f in fields:
        code, label, kind = f["code"], f["label"], f["type"]
        if kind == "photo":
            if f.get("required") and code not in photos:
                wrong.append(f"{label}: add a photo")
            continue
        v = answers.get(code)
        if isinstance(v, str):
            v = v.strip()
        if v is None or v == "":
            if f.get("required"):
                wrong.append(f"{label}: answer needed")
            continue
        if kind == "number":
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                wrong.append(f"{label}: write a number")
                continue
            if (f.get("min") is not None and v < f["min"]) or (f.get("max") is not None and v > f["max"]):
                wrong.append(f"{label}: outside {f.get('min', 'any')} to {f.get('max', 'any')}")
                continue
        elif kind == "date":
            try:
                date.fromisoformat(v)
            except (TypeError, ValueError):
                wrong.append(f"{label}: write a date")
                continue
        elif kind == "yes_no" and not isinstance(v, bool):
            wrong.append(f"{label}: choose yes or no")
            continue
        elif kind == "choice" and v not in f["options"]:
            wrong.append(f"{label}: choose one of the options")
            continue
        elif kind == "text" and (not isinstance(v, str) or len(v) > 4000):
            wrong.append(f"{label}: write up to 4000 letters")
            continue
        out[code] = v
    if wrong:
        raise FormError(". ".join(wrong))
    return out


class FormRepo:
    def __init__(self, conn):
        self.conn = conn

    def templates(self) -> list[dict]:
        return self.conn.execute("select * from wg.form_template order by name, version desc").fetchall()

    def add_template(self, code: str, name: str, asset: str, gps_required: bool, fields: list[dict], actor: str) -> dict:
        problems = check_fields(fields)
        if not CODE.match(code):
            problems.insert(0, "The form code can use small letters, numbers and _")
        if problems:
            raise FormError(". ".join(problems))
        with self.conn.transaction():
            row = self.conn.execute(
                "insert into wg.form_template(code, version, name, asset, gps_required, fields, created_by)"
                " select %s, coalesce(max(version), 0) + 1, %s, %s, %s, %s, %s from wg.form_template where code = %s returning *",
                (code, name, asset, gps_required, Jsonb(fields), actor, code)).fetchone()
            self._audit(actor, "form drafted", row["id"], {"code": code, "version": row["version"]})
        return row

    def publish(self, template_id: str, actor: str) -> dict:
        with self.conn.transaction():
            t = self.conn.execute("select * from wg.form_template where id::text = %s", (template_id,)).fetchone()
            if t is None:
                raise LookupError("Form not found")
            if t["status"] != "draft":
                raise FormError("Only a draft can be published")
            self.conn.execute("update wg.form_template set status = 'retired' where code = %s and status = 'published'", (t["code"],))
            row = self.conn.execute("update wg.form_template set status = 'published', published_by = %s, published_at = now()"
                                    " where id = %s returning *", (actor, t["id"])).fetchone()
            self._audit(actor, "form published", t["id"], {"code": t["code"], "version": t["version"]})
        return row

    def submit(self, body: dict, photos: list[dict], actor: str) -> dict:
        """Store one filled form. A repeated send with the same client_id returns the first one."""
        old = self._by_client(body["client_id"], actor)
        if old:
            return old
        t = self.conn.execute("select * from wg.form_template where id::text = %s", (body["template_id"],)).fetchone()
        if t is None:
            raise LookupError("Form not found")
        if t["status"] == "draft":
            raise FormError("This form is not published yet")
        photo_codes = {f["code"] for f in t["fields"] if f["type"] == "photo"}
        if any(p["field"] not in photo_codes for p in photos):
            raise FormError("A photo was sent for a question that does not take one")
        answers = check_answers(t["fields"], body["answers"], {p["field"] for p in photos})
        if t["gps_required"] and body.get("latitude") is None:
            raise FormError("This form needs the GPS location")
        if body["captured_at"] > datetime.now(timezone.utc) + timedelta(minutes=10):
            raise FormError("The capture time is in the future. Check the phone's clock")
        site_id = device_id = None
        place = ""
        if t["asset"] == "site":
            s = self.conn.execute("select id, name from wg.site where code = %s", (body.get("site_code"),)).fetchone()
            if s is None:
                raise FormError("Choose the site")
            site_id, place = s["id"], s["name"]
        elif t["asset"] == "device":
            d = self.conn.execute("select id, site_id, name from wg.device where code = %s", (body.get("device_code"),)).fetchone()
            if d is None:
                raise FormError("Choose the device")
            device_id, site_id, place = d["id"], d["site_id"], d["name"]
        with self.conn.transaction():
            flow = WorkflowRepo(self.conn).start("form_verification", " - ".join(x for x in (t["name"], place) if x), str(body["client_id"]), actor)
            row = self.conn.execute(
                "insert into wg.form_submission(client_id, template_id, site_id, device_id, answers, latitude, longitude, accuracy_m,"
                " captured_at, workflow_id, created_by) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id",
                (body["client_id"], t["id"], site_id, device_id, Jsonb(answers), body.get("latitude"), body.get("longitude"),
                 body.get("accuracy_m"), body["captured_at"], flow["id"], actor)).fetchone()
            for p in photos:
                self.conn.execute(
                    "insert into wg.form_file(submission_id, field, filename, content_type, size_bytes, sha256, scan_status, data, created_by)"
                    " values (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (row["id"], p["field"], p["filename"], p["content_type"], len(p["data"]), p["sha256"], p["scan_status"], p["data"], actor))
            self._audit(actor, "form submitted", row["id"], {"form": t["code"], "version": t["version"]})
        return self.get(str(row["id"]))

    def _by_client(self, client_id, actor: str) -> dict | None:
        row = self.conn.execute("select id, created_by from wg.form_submission where client_id = %s", (client_id,)).fetchone()
        if row is None:
            return None
        if row["created_by"].lower() != actor.lower():
            raise FormError("This form was already sent by someone else")
        return self.get(str(row["id"]))

    _SELECT = """select f.id, f.ref, f.created_by, f.created_at, f.captured_at, f.latitude, f.longitude, f.accuracy_m, f.answers,
                        t.name as form_name, t.code as form_code, t.version, t.fields, s.name as site_name, d.name as device_name,
                        w.ref as workflow_ref, w.state
                 from wg.form_submission f join wg.form_template t on t.id = f.template_id
                 join wg.workflow_instance w on w.id = f.workflow_id
                 left join wg.site s on s.id = f.site_id left join wg.device d on d.id = f.device_id"""

    def submissions(self) -> list[dict]:
        rows = self.conn.execute(self._SELECT + " order by f.created_at desc limit 200").fetchall()
        for r in rows:
            r.pop("answers"), r.pop("fields")
        return rows

    def get(self, ref: str) -> dict | None:
        row = self.conn.execute(self._SELECT + " where f.ref = %s or f.id::text = %s", (ref, ref)).fetchone()
        if row:
            row["files"] = self.conn.execute("select id, field, filename, content_type, size_bytes, sha256, scan_status from wg.form_file"
                                             " where submission_id = %s order by created_at", (row["id"],)).fetchall()
        return row

    def file(self, file_id: str) -> dict | None:
        return self.conn.execute("select filename, content_type, sha256, data from wg.form_file where id::text = %s", (file_id,)).fetchone()

    def _audit(self, actor: str, action: str, entity_id, detail: dict) -> None:
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail) values (%s, %s, 'form', %s, %s)",
                          (actor, action, str(entity_id), Jsonb(detail)))


__all__ = ["FormError", "FormRepo", "WorkflowError", "check_answers", "check_fields"]
