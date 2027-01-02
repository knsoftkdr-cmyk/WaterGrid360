"""Workflow engine (task 1). A template lists the states and the allowed moves; WorkflowRepo runs them.

A running item keeps the template version it started with. Every move is added to wg.workflow_event, which the database
refuses to change. A move marked second_person cannot be made by whoever created the item or last sent it.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb

CODE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")


class WorkflowError(ValueError):
    pass


class NotAllowed(WorkflowError):
    pass


# ---------------------------------------------------------------- rules, free of the database
def check_definition(d: dict, permissions: set[str]) -> list[str]:
    """Problems in a template, in plain words. An empty list means it can be used."""
    states, moves = d.get("states"), d.get("transitions")
    if not isinstance(states, list) or not isinstance(moves, list) or not states or not moves:
        return ["Add at least two states and one move"]
    if not all(isinstance(x, dict) for x in states + moves):
        return ["States and moves must be objects"]
    out: list[str] = []
    codes = [s.get("code") for s in states]
    for s in states:
        if not CODE.match(str(s.get("code") or "")) or not str(s.get("label") or "").strip():
            out.append(f"State {s.get('code')!r} needs a simple code and a label")
        hours = s.get("sla_hours")
        if hours is not None and (isinstance(hours, bool) or not isinstance(hours, (int, float)) or not 0 < hours <= 8760):
            out.append(f"State {s.get('code')!r}: the time limit must be between 0 and 8760 hours")
    if len(set(map(str, codes))) != len(codes):
        out.append("Two states have the same code")
    final = {s.get("code") for s in states if s.get("final")}
    if not final:
        out.append("Mark at least one state as final")
    if codes[0] in final:
        out.append("The first state cannot be final")
    seen = set()
    for m in moves:
        name, start = m.get("action"), m.get("from")
        if not CODE.match(str(name or "")) or not str(m.get("label") or "").strip():
            out.append(f"Move {name!r} needs a simple code and a label")
        if m.get("to") not in codes or not isinstance(start, list) or not start or any(f not in codes for f in start):
            out.append(f"Move {name!r} uses a state that does not exist")
            continue
        if any(f in final for f in start):
            out.append(f"Move {name!r} starts from a final state")
        if m.get("permission") not in permissions:
            out.append(f"Move {name!r} needs a known permission")
        for f in start:
            if (name, f) in seen:
                out.append(f"Move {name!r} is defined twice from {f!r}")
            seen.add((name, f))
    if out:
        return out
    reached, todo = {codes[0]}, [codes[0]]
    while todo:
        here = todo.pop()
        for m in moves:
            if here in m["from"] and m["to"] not in reached:
                reached.add(m["to"])
                todo.append(m["to"])
    out += [f"State {c!r} can never be reached" for c in codes if c not in reached]
    out += [f"State {c!r} has no way out" for c in codes if c not in final and not any(c in m["from"] for m in moves)]
    if not any(m.get("second_person") for m in moves):
        out.append("At least one move must need a second person")
    return out


def find_move(d: dict, state: str, action: str) -> dict:
    for m in d["transitions"]:
        if m["action"] == action and state in m["from"]:
            return m
    raise WorkflowError(f"'{action}' is not possible while the state is {state.replace('_', ' ')}")


def state_of(d: dict, code: str) -> dict:
    return next(s for s in d["states"] if s["code"] == code)


def blocked(move: dict, item: dict, username: str, can) -> str | None:
    """Why this person cannot make this move, or None."""
    if not can(move["permission"]):
        return "Your role cannot do this"
    if move.get("second_person") and username.lower() in (item["created_by"].lower(), item["submitted_by"].lower()):
        return "The person who sent this cannot approve it. A second person must"
    return None


def due_at(d: dict, state: str, now: datetime) -> datetime | None:
    hours = state_of(d, state).get("sla_hours")
    return now + timedelta(hours=hours) if hours else None


# ---------------------------------------------------------------- storage
_ITEM = """select w.*, t.code as template_code, t.version as template_version, t.name as template_name, t.definition
           from wg.workflow_instance w join wg.workflow_template t on t.id = w.template_id"""


class WorkflowRepo:
    def __init__(self, conn):
        self.conn = conn

    # ----- templates
    def permissions(self) -> set[str]:
        return {r["permission"] for r in self.conn.execute("select distinct permission from wg.role_permission")}

    def templates(self) -> list[dict]:
        return self.conn.execute("select * from wg.workflow_template order by name, version desc").fetchall()

    def add_template(self, code: str, name: str, entity_type: str, definition: dict, actor: str) -> dict:
        problems = check_definition(definition, self.permissions())
        if problems:
            raise WorkflowError(". ".join(problems))
        with self.conn.transaction():
            old = self.conn.execute("select entity_type from wg.workflow_template where code = %s limit 1", (code,)).fetchone()
            if old and old["entity_type"] != entity_type:
                raise WorkflowError("A new version must be for the same kind of item")
            row = self.conn.execute(
                "insert into wg.workflow_template(code, version, name, entity_type, definition, created_by)"
                " select %s, coalesce(max(version), 0) + 1, %s, %s, %s, %s from wg.workflow_template where code = %s"
                " returning *", (code, name, entity_type, Jsonb(definition), actor, code)).fetchone()
            self._audit(actor, "workflow drafted", row["id"], {"code": code, "version": row["version"]})
        return row

    def activate(self, template_id: str, actor: str) -> dict:
        with self.conn.transaction():
            t = self.conn.execute("select * from wg.workflow_template where id::text = %s", (template_id,)).fetchone()
            if t is None:
                raise LookupError("Workflow not found")
            if t["status"] != "draft":
                raise WorkflowError("Only a draft can be activated")
            if t["created_by"].lower() == actor.lower():
                raise NotAllowed("A second person must activate a workflow")
            self.conn.execute("update wg.workflow_template set status = 'retired' where code = %s and status = 'active'", (t["code"],))
            row = self.conn.execute("update wg.workflow_template set status = 'active', activated_by = %s, activated_at = now()"
                                    " where id = %s returning *", (actor, t["id"])).fetchone()
            self._audit(actor, "workflow activated", t["id"], {"code": t["code"], "version": t["version"]})
        return row

    # ----- items
    def start(self, code: str, title: str, entity_id: str | None, actor: str) -> dict:
        """Put something into a workflow. Call inside the caller's transaction when it stores the thing as well."""
        t = self.conn.execute("select * from wg.workflow_template where code = %s and status = 'active'", (code,)).fetchone()
        if t is None:
            raise LookupError("No active workflow with that name")
        first = t["definition"]["states"][0]["code"]
        with self.conn.transaction():
            w = self.conn.execute(
                "insert into wg.workflow_instance(template_id, entity_type, entity_id, title, state, created_by, submitted_by, due_at)"
                " values (%s, %s, %s, %s, %s, %s, %s, %s) returning *",
                (t["id"], t["entity_type"], entity_id, title[:300], first, actor, actor,
                 due_at(t["definition"], first, datetime.now(timezone.utc)))).fetchone()
            event = self._event(w["id"], actor, "start", None, first, None)
            self._audit(actor, "workflow started", w["id"], {"ref": w["ref"], "title": title})
            self._tell_next(w, t["definition"], first, actor, event)
        return w

    def list(self, open_only: bool = True, entity_type: str | None = None) -> list[dict]:
        rows = self.conn.execute(
            _ITEM + " where (not %s or w.finished_at is null) and (%s::text is null or w.entity_type = %s)"
            " order by w.finished_at is not null, w.updated_at desc limit 300", (open_only, entity_type, entity_type)).fetchall()
        return rows

    def get(self, ref: str) -> dict | None:
        row = self.conn.execute(_ITEM + " where w.ref = %s or w.id::text = %s", (ref, ref)).fetchone()
        if row:
            row["events"] = self.conn.execute(
                "select at, actor, action, from_state, to_state, note from wg.workflow_event where instance_id = %s order by id",
                (row["id"],)).fetchall()
        return row

    def view(self, row: dict, user) -> dict:
        """An item as the page needs it: state name, and what this person can do now."""
        d = row.pop("definition")
        st = state_of(d, row["state"])
        now = datetime.now(timezone.utc)
        row["state_label"], row["final"] = st["label"], bool(st.get("final"))
        row["overdue"] = bool(row["due_at"] and row["finished_at"] is None and row["due_at"] < now)
        row["moves"] = [{"action": m["action"], "label": m["label"], "note_required": bool(m.get("note_required")),
                         "blocked": blocked(m, row, user.username, user.can)}
                        for m in d["transitions"] if row["state"] in m["from"]]
        labels = {s["code"]: s["label"] for s in d["states"]}
        for e in row.get("events", []):
            e["to_label"] = labels.get(e["to_state"], e["to_state"])
        return row

    def move(self, ref: str, action: str, user, note: str | None = None) -> dict:
        note = (note or "").strip() or None
        with self.conn.transaction():
            w = self.conn.execute(_ITEM + " where w.ref = %s or w.id::text = %s for update of w", (ref, ref)).fetchone()
            if w is None:
                raise LookupError("Item not found")
            d = w["definition"]
            m = find_move(d, w["state"], action)
            why = blocked(m, w, user.username, user.can)
            if why:
                raise NotAllowed(why)
            if m.get("note_required") and not note:
                raise WorkflowError("Write the reason")
            now = datetime.now(timezone.utc)
            final = bool(state_of(d, m["to"]).get("final"))
            self._before(w, m["to"], user.username)
            self.conn.execute(
                "update wg.workflow_instance set state = %s, submitted_by = %s, due_at = %s, escalated_at = null,"
                " assigned_to = null, updated_at = now(), finished_at = %s where id = %s",
                (m["to"], user.username if m.get("submits") else w["submitted_by"],
                 None if final else due_at(d, m["to"], now), now if final else None, w["id"]))
            event = self._event(w["id"], user.username, action, w["state"], m["to"], note)
            self._audit(user.username, f"workflow {action}", w["id"], {"ref": w["ref"], "from": w["state"], "to": m["to"], "note": note})
            self._after(w, m["to"])
            if final:
                self._notify([w["created_by"]], "returned" if m.get("note_required") else "approved",
                             f"{w['ref']} {w['title']}: {state_of(d, m['to'])['label']}", w["id"], event, user.username)
            else:
                self._tell_next(w, d, m["to"], user.username, event)
        return self.get(str(w["id"]))

    def assign(self, ref: str, assigned_to: str, actor: str) -> dict:
        with self.conn.transaction():
            w = self.conn.execute("select * from wg.workflow_instance where ref = %s or id::text = %s for update", (ref, ref)).fetchone()
            if w is None:
                raise LookupError("Item not found")
            if w["finished_at"]:
                raise WorkflowError("This item is finished")
            who = self.conn.execute(
                "select username from wg.app_user where lower(username) = lower(%s) and active"
                " and (tenant_id is null or tenant_id = %s)", (assigned_to.strip(), w["tenant_id"])).fetchone()
            if who is None:
                raise WorkflowError(f"'{assigned_to}' is not an active user")
            self.conn.execute("update wg.workflow_instance set assigned_to = %s, updated_at = now() where id = %s", (who["username"], w["id"]))
            event = self._event(w["id"], actor, f"assign → {who['username']}", w["state"], w["state"], None)
            self._notify([who["username"]], "submitted", f"Assigned to you: {w['ref']} {w['title']}", w["id"], event, actor)
        return self.get(str(w["id"]))

    # ----- the scheduler's work
    def escalate_due(self) -> int:
        """Items past their time limit: told once to everyone who can act on them."""
        rows = self.conn.execute(_ITEM + " where w.finished_at is null and w.due_at < now() and w.escalated_at is null"
                                 " for update of w skip locked").fetchall()
        for w in rows:
            self.conn.execute("update wg.workflow_instance set escalated_at = now() where id = %s", (w["id"],))
            event = self._event(w["id"], "system", "escalated: time limit passed", w["state"], w["state"], None)
            self._notify(self._people(w, w["definition"], w["state"]), "overdue",
                         f"Time limit passed: {w['ref']} {w['title']}", w["id"], event, "")
        return len(rows)

    # ----- helpers
    def _before(self, w: dict, to: str, actor: str) -> None:
        if w["entity_type"] == "document" and to == "confirmed":
            left = self.conn.execute(
                "select count(*) filter (where f.status = 'proposed') waiting, count(*) filter (where f.status in ('confirmed', 'corrected')) ok"
                " from wg.document_field f join wg.document d on d.id = f.document_id where d.workflow_id = %s", (w["id"],)).fetchone()
            if left["waiting"]:
                raise WorkflowError(f"Check the {left['waiting']} remaining value(s) first")
            if not left["ok"]:
                raise WorkflowError("Confirm at least one value first")

    def _after(self, w: dict, to: str) -> None:
        if w["entity_type"] == "rule_change" and to == "approved":
            from .rules import RuleRepo
            RuleRepo(self.conn).apply_due(str(w["id"]))

    def _event(self, instance_id, actor: str, action: str, from_state: str | None, to_state: str, note: str | None) -> int:
        return self.conn.execute(
            "insert into wg.workflow_event(instance_id, actor, action, from_state, to_state, note)"
            " values (%s, %s, %s, %s, %s, %s) returning id", (instance_id, actor, action, from_state, to_state, note)).fetchone()["id"]

    def _audit(self, actor: str, action: str, entity_id, detail: dict) -> None:
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail) values (%s, %s, 'workflow', %s, %s)",
                          (actor, action, str(entity_id), Jsonb(detail)))

    def _people(self, w: dict, d: dict, state: str) -> list[str]:
        """Who can make the next move, leaving out people the second-person rule stops."""
        out: set[str] = set()
        for m in d["transitions"]:
            if state not in m["from"]:
                continue
            for r in self.conn.execute(
                    "select u.username from wg.app_user u join wg.role_permission p on p.role = u.role"
                    " where u.active and p.permission = %s and (u.tenant_id is null or u.tenant_id = %s)",
                    (m["permission"], w["tenant_id"])).fetchall():
                if blocked(m, w, r["username"], lambda _p: True) is None:
                    out.add(r["username"])
        return sorted(out)

    def _tell_next(self, w: dict, d: dict, state: str, actor: str, event: int) -> None:
        self._notify(self._people(w, d, state), "submitted", f"{w['ref']} {w['title']}: {state_of(d, state)['label']}", w["id"], event, actor)

    def _notify(self, usernames: list[str], kind: str, title: str, instance_id, event: int, skip: str) -> None:
        for name in usernames:
            if name.lower() == skip.lower():
                continue
            self.conn.execute(
                "insert into wg.notification(username, kind, title, dedupe_key) select username, %s, %s, %s from wg.app_user"
                " where lower(username) = lower(%s) and active on conflict (username, dedupe_key) do nothing",
                (kind, title[:500], f"workflow:{instance_id}:{event}", name))
