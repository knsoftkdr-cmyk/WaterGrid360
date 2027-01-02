"""Data lineage (task 5): from a report value back to the stored readings, the source file and the row in it."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from psycopg.types.json import Jsonb

from .mirrant_csv import _parse_time
from .rules import RuleRepo
from .workflow import WorkflowRepo

IST = timezone(timedelta(hours=5, minutes=30))
MAX_ROWS = 500
QUALITY = {1: "out of range", 8: "spike", 64: "sample", 128: "corrected by a person"}
METHODS = [("sum(value * held)", "flow rate held until the next reading, at most 15 minutes, then added up"),
           ("sum(value)", "sum"), ("avg(value)", "average"), ("max(value)", "highest"), ("min(value)", "lowest")]


class TracingConn:
    """Wraps a connection and remembers which tags' readings a report asked for, and how they were added up."""

    def __init__(self, conn):
        self._conn = conn
        self.tags: dict[int, set[str]] = {}
        self.all_readings = False

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def execute(self, sql, params=None, **kw):
        if isinstance(sql, str) and "wg.observation" in sql:
            self._note(sql, params)
        return self._conn.execute(sql, params, **kw)

    def _note(self, sql: str, params) -> None:
        values = list(params.values()) if isinstance(params, dict) else list(params or [])
        nums = [n for v in values if isinstance(v, (list, tuple)) for n in v if type(n) is int]
        single = re.search(r"tag_num\s*=\s*%s", sql)
        if single and not isinstance(params, dict):
            v = values[sql[:single.start()].count("%s")]
            nums += [v] if type(v) is int else []
        if not nums:
            self.all_readings = True   # a query over every reading in the period
            return
        flat = " ".join(sql.split())
        how = [label for key, label in METHODS if key in flat]
        for n in nums:
            self.tags.setdefault(n, set()).update(how[:1] or ["readings as stored"])


_FILES = """select b.id, b.tag_id, b.source, b.file_name, b.file_sha256, b.rows_read, b.rows_loaded, b.rows_bad, b.first_ts, b.last_ts,
                   b.parser_version, b.finished_at
            from wg.import_batch b where b.status = 'done' and b.tag_id = any(%s) and b.first_ts < %s and b.last_ts >= %s
            order by b.finished_at desc"""


def report_lineage(conn, trace: TracingConn, start: date, end: date) -> dict:
    """What stands behind one report run: tags, calculation, source files and the rule versions in force."""
    t0, t1 = datetime.combine(start, time(0), IST), datetime.combine(end + timedelta(days=1), time(0), IST)
    tags = conn.execute(
        """select t.id, t.num, t.code, t.name, t.unit, d.code as device_code, d.name as device_name, s.code as site_code, s.name as site_name
           from wg.tag t join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id
           where t.num = any(%s) order by s.name, d.code, t.code""", (list(trace.tags),)).fetchall()
    files: dict = {}
    for f in conn.execute(_FILES, ([t["id"] for t in tags], t1, t0)).fetchall():
        files.setdefault(f["tag_id"], []).append({"file": f["file_name"], "sha256": f["file_sha256"], "source": f["source"],
                                                  "parser": f["parser_version"]})
    out = [{"device": t["device_code"], "device_name": t["device_name"], "site": t["site_code"], "site_name": t["site_name"],
            "tag": t["code"], "tag_name": t["name"], "unit": t["unit"], "method": sorted(trace.tags[t["num"]]),
            "files": files.get(t["id"], [])} for t in tags]
    return {"tags": out, "all_readings": trace.all_readings, "from": t0.isoformat(), "to": t1.isoformat(),
            "rules": RuleRepo(conn).versions_in_force()}


def source_line(path: Path, sha256: str, at: datetime) -> dict:
    """The row of the original file that carries this time, if the file is still on the server and unchanged."""
    try:
        data = path.read_bytes()
    except OSError:
        return {"found": False, "why": "The original file is not on this server"}
    if hashlib.sha256(data).hexdigest() != sha256:
        return {"found": False, "why": "The file on the server is not the one that was imported"}
    lines = data.decode("utf-8-sig", "replace").splitlines()
    sep = ";" if lines and lines[0].count(";") > lines[0].count(",") else ","
    hit = None
    for no, line in enumerate(lines[1:], 2):
        cells = line.split(sep)
        try:
            ts = _parse_time(cells[0].strip('"'), cells[1].strip('"') if len(cells) >= 3 else None)
        except (ValueError, IndexError):
            continue
        if ts == at:
            hit = {"found": True, "row": no, "text": line[:300]}   # the last one counts, as in the importer
    return hit or {"found": False, "why": "No row with this time: the value came from another file or a correction"}


class LineageRepo:
    def __init__(self, conn):
        self.conn = conn

    def _tag(self, device: str, tag: str) -> dict | None:
        return self.conn.execute(
            """select t.id, t.num, t.code, t.name, t.unit, t.kind, d.code as device_code, d.name as device_name, s.name as site_name
               from wg.tag t join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id
               where d.code = %s and t.code = %s""", (device, tag)).fetchone()

    def day(self, device: str, tag: str, start: date, end: date) -> dict | None:
        """Every stored reading of one tag in a period, with the files that cover it."""
        t = self._tag(device, tag)
        if t is None:
            return None
        t0, t1 = datetime.combine(start, time(0), IST), datetime.combine(end + timedelta(days=1), time(0), IST)
        rows = self.conn.execute("select ts, value, quality from wg.observation where tag_num = %s and ts >= %s and ts < %s order by ts limit %s",
                                 (t["num"], t0, t1, MAX_ROWS + 1)).fetchall()
        s = self.conn.execute(
            "select count(*) n, count(*) filter (where quality & 73 = 0) used, sum(value) filter (where quality & 73 = 0) total,"
            " avg(value) filter (where quality & 73 = 0) mean, min(value) filter (where quality & 73 = 0) low,"
            " max(value) filter (where quality & 73 = 0) high from wg.observation where tag_num = %s and ts >= %s and ts < %s",
            (t["num"], t0, t1)).fetchone()
        files = self.conn.execute(_FILES, ([t["id"]], t1, t0)).fetchall()
        rejected = self.conn.execute("select count(*) n from wg.rejected_row where batch_id = any(%s)", ([f["id"] for f in files],)).fetchone()["n"]
        t.pop("id"), t.pop("num")
        for f in files:
            f.pop("tag_id")
        return {"tag": t, "summary": s, "files": files, "rejected_rows": rejected, "cut": len(rows) > MAX_ROWS,
                "rows": [{**r, "flags": [w for bit, w in QUALITY.items() if (r["quality"] or 0) & bit]} for r in rows[:MAX_ROWS]]}

    def reading(self, device: str, tag: str, at: datetime) -> dict | None:
        """One stored reading and the row of the source file it came from."""
        t = self._tag(device, tag)
        if t is None:
            return None
        row = self.conn.execute("select ts, value, quality from wg.observation where tag_num = %s and ts <= %s order by ts desc limit 1",
                                (t["num"], at)).fetchone()
        if row is None:
            return None
        files = self.conn.execute(
            """select b.file_name, b.file_sha256, b.parser_version, b.finished_at, e.uri from wg.import_batch b
               left join wg.evidence e on e.id = b.evidence_id
               where b.tag_id = %s and b.status = 'done' and b.first_ts <= %s and b.last_ts >= %s order by b.finished_at desc""",
            (t["id"], row["ts"], row["ts"])).fetchall()
        out = []
        for f in files:
            uri = f.pop("uri")
            out.append({**f, "source_row": source_line(Path(uri), f["file_sha256"], row["ts"]) if uri else {"found": False, "why": "No file recorded"}})
        fix = self.conn.execute(
            """select r.raw, r.reason_code, r.resolved_by, r.resolved_at, r.note from wg.rejected_row r join wg.import_batch b on b.id = r.batch_id
               where b.tag_id = %s and r.status = 'corrected' and r.corrected_ts = %s""", (t["id"], row["ts"])).fetchone()
        return {"ts": row["ts"], "value": row["value"], "unit": t["unit"],
                "flags": [w for bit, w in QUALITY.items() if (row["quality"] or 0) & bit], "files": out, "correction": fix}


class SnapshotRepo:
    """A report frozen as it was shown. It counts as published once a second person approves it."""

    def __init__(self, conn):
        self.conn = conn

    def create(self, report_id: str, params: dict, result: dict, lineage: dict, actor: str) -> dict:
        content = json.dumps(result, default=str, ensure_ascii=False, sort_keys=True)
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        title = f"{report_id} {result['title']}, {result['period']['label']}"[:300]
        with self.conn.transaction():
            flow = WorkflowRepo(self.conn).start("report_publication", title, report_id, actor)
            return self.conn.execute(
                "insert into wg.report_snapshot(report_id, title, params, content, sha256, lineage, workflow_id, created_by)"
                " values (%s, %s, %s, %s, %s, %s, %s, %s) returning id, ref, title, sha256, created_by, created_at",
                (report_id, title, Jsonb(json.loads(json.dumps(params, default=str))), content, digest,
                 Jsonb(json.loads(json.dumps(lineage, default=str))), flow["id"], actor)).fetchone()

    def list(self) -> list[dict]:
        return self.conn.execute(
            "select r.ref, r.report_id, r.title, r.sha256, r.created_by, r.created_at, w.ref as workflow_ref, w.state from wg.report_snapshot r"
            " join wg.workflow_instance w on w.id = r.workflow_id order by r.created_at desc limit 200").fetchall()

    def get(self, ref: str) -> dict | None:
        r = self.conn.execute(
            "select r.*, w.ref as workflow_ref, w.state from wg.report_snapshot r join wg.workflow_instance w on w.id = r.workflow_id"
            " where r.ref = %s", (ref,)).fetchone()
        if r is None:
            return None
        content = r.pop("content")
        r["intact"] = hashlib.sha256(content.encode("utf-8")).hexdigest() == r["sha256"]
        r["result"] = json.loads(content)
        return r
