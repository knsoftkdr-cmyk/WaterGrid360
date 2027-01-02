"""Master data (task 4): state, district, mandal, gram panchayat, village and habitation, with their LGD codes."""

from __future__ import annotations

import csv
import io
import re

from psycopg.types.json import Jsonb

LEVELS = ("state", "district", "mandal", "gram_panchayat", "village", "habitation")
COLUMNS = ("level", "code", "name", "name_te", "lgd_code", "parent_code")
MAX_ROWS = 20_000


class MasterError(ValueError):
    pass


def read_csv(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    head = [h.strip().lower() for h in reader.fieldnames or []]
    missing = [c for c in ("level", "code", "name") if c not in head]
    if missing:
        raise MasterError(f"The file has no column {', '.join(missing)}. Expected: {', '.join(COLUMNS)}")
    reader.fieldnames = head
    rows = []
    for rec in reader:
        row = {c: (rec.get(c) or "").strip() or None for c in COLUMNS}
        if any(row.values()):
            rows.append({**row, "row": reader.line_num})
        if len(rows) > MAX_ROWS:
            raise MasterError(f"At most {MAX_ROWS} rows in one file")
    if not rows:
        raise MasterError("The file has no rows")
    return rows


def check_rows(rows: list[dict], existing: dict[str, dict]) -> list[dict]:
    """Problems per row. `existing` is code -> {level, lgd_code}. Parents may be in the file or already stored."""
    out: list[dict] = []
    level_of = {code: a["level"] for code, a in existing.items()}
    lgd = {(a["level"], a["lgd_code"]): code for code, a in existing.items() if a["lgd_code"]}
    seen: dict[str, int] = {}
    for r in rows:
        if r["level"] in LEVELS and r["code"]:
            level_of.setdefault(r["code"], r["level"])

    def bad(r, why):
        out.append({"row": r["row"], "code": r["code"], "problem": why})

    for r in rows:
        if r["level"] not in LEVELS:
            bad(r, f"level must be one of {', '.join(LEVELS)}")
            continue
        if not r["code"] or not r["name"]:
            bad(r, "code and name are needed")
            continue
        if r["code"] in seen:
            bad(r, f"same code as row {seen[r['code']]}")
            continue
        seen[r["code"]] = r["row"]
        old = existing.get(r["code"])
        if old and old["level"] != r["level"]:
            bad(r, f"this code is already a {old['level']}")
        if r["lgd_code"]:
            if not re.fullmatch(r"\d{1,10}", r["lgd_code"]):
                bad(r, "LGD code must be digits only")
            elif lgd.setdefault((r["level"], r["lgd_code"]), r["code"]) != r["code"]:
                bad(r, f"LGD code {r['lgd_code']} already belongs to {lgd[(r['level'], r['lgd_code'])]}")
        if r["level"] == "state":
            if r["parent_code"]:
                bad(r, "a state has no parent")
        elif not r["parent_code"]:
            bad(r, "parent_code is needed")
        elif r["parent_code"] not in level_of:
            bad(r, f"parent {r['parent_code']} not found")
        elif LEVELS.index(level_of[r["parent_code"]]) >= LEVELS.index(r["level"]):
            bad(r, f"a {r['level']} cannot be under a {level_of[r['parent_code']]}")
    return out


class MasterRepo:
    def __init__(self, conn):
        self.conn = conn

    def areas(self) -> list[dict]:
        return self.conn.execute(
            """select a.id, a.level, a.code, a.name, a.name_te, a.lgd_code, p.code as parent_code, p.name as parent_name, a.updated_by, a.updated_at,
                      (select count(*) from wg.site s where s.area_id = a.id) as sites
               from wg.admin_area a left join wg.admin_area p on p.id = a.parent_id
               order by array_position(array['state','district','mandal','gram_panchayat','village','habitation'], a.level), a.name""").fetchall()

    def load(self, rows: list[dict], actor: str, dry_run: bool) -> dict:
        """All rows or none. A code already stored is updated, never duplicated."""
        existing = {r["code"]: r for r in self.conn.execute("select code, level, name, name_te, lgd_code from wg.admin_area").fetchall()}
        problems = check_rows(rows, existing)
        new = sum(r["code"] not in existing for r in rows)
        res = {"rows": len(rows), "new": new, "updated": len(rows) - new, "problems": problems[:200], "problem_count": len(problems), "saved": False}
        if problems or dry_run:
            return res
        with self.conn.transaction():
            for r in sorted(rows, key=lambda r: LEVELS.index(r["level"])):
                self.conn.execute(
                    """insert into wg.admin_area(level, code, name, name_te, lgd_code, parent_id, updated_by)
                       values (%s, %s, %s, %s, %s, (select id from wg.admin_area where code = %s), %s)
                       on conflict (code) do update set name = excluded.name, name_te = coalesce(excluded.name_te, wg.admin_area.name_te),
                         lgd_code = coalesce(excluded.lgd_code, wg.admin_area.lgd_code), parent_id = excluded.parent_id,
                         updated_by = excluded.updated_by, updated_at = now()""",
                    (r["level"], r["code"], r["name"], r["name_te"], r["lgd_code"], r["parent_code"], actor))
            self._audit(actor, "areas saved", None, {"rows": len(rows), "new": new})
        return {**res, "saved": True}

    def link_site(self, site_code: str, area_code: str | None, actor: str) -> bool:
        with self.conn.transaction():
            area = None
            if area_code:
                area = self.conn.execute("select id from wg.admin_area where code = %s", (area_code,)).fetchone()
                if area is None:
                    raise MasterError("Area not found")
            done = self.conn.execute("update wg.site set area_id = %s where code = %s", (area and area["id"], site_code)).rowcount
            if done:
                self._audit(actor, "site area set", site_code, {"area": area_code})
        return bool(done)

    def gaps(self) -> dict:
        """What is still missing from the master, so it can be asked for."""
        return {
            "sites": self.conn.execute(
                "select s.code, s.name, s.site_type, a.code as area_code, a.name as area_name from wg.site s"
                " left join wg.admin_area a on a.id = s.area_id where s.merged_into is null order by s.name").fetchall(),
            "without_lgd": self.conn.execute("select count(*) n from wg.admin_area where lgd_code is null").fetchone()["n"]}

    def _audit(self, actor: str, action: str, entity_id, detail: dict) -> None:
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail) values (%s, %s, 'admin_area', %s, %s)",
                          (actor, action, entity_id, Jsonb(detail)))
