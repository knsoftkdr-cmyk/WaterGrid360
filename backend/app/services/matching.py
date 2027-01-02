"""Reconciliation with other sources (task 7): a field register or a government portal export against our daily values.

The file is CSV with the columns date, device_code, tag_code, value. Nothing is changed in either side; the result is stored.
"""

from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
BAD_BITS = 1 | 8 | 64
MAX_ROWS = 20_000
COLUMNS = ("date", "device_code", "tag_code", "value")


class MatchError(ValueError):
    pass


def read_rows(text: str) -> tuple[list[dict], list[dict]]:
    """Good rows, and the rows that could not be read with the reason."""
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    head = [h.strip().lower() for h in reader.fieldnames or []]
    if missing := [c for c in COLUMNS if c not in head]:
        raise MatchError(f"The file has no column {', '.join(missing)}")
    reader.fieldnames = head
    good, bad, seen = [], [], set()
    for rec in reader:
        raw = {c: (rec.get(c) or "").strip() for c in COLUMNS}
        if not any(raw.values()):
            continue
        if len(good) + len(bad) >= MAX_ROWS:
            raise MatchError(f"At most {MAX_ROWS} rows in one file")
        row = {"row": reader.line_num, "device": raw["device_code"], "tag": raw["tag_code"]}
        try:
            row["day"] = date.fromisoformat(raw["date"])
        except ValueError:
            bad.append({**row, "problem": f"date {raw['date']!r} is not YYYY-MM-DD"})
            continue
        try:
            row["value"] = float(raw["value"].replace(",", ""))
            if row["value"] != row["value"] or abs(row["value"]) == float("inf"):
                raise ValueError
        except ValueError:
            bad.append({**row, "day": row["day"], "problem": f"value {raw['value']!r} is not a number"})
            continue
        key = (row["device"], row["tag"], row["day"])
        if key in seen:
            bad.append({**row, "problem": "the same day, device and tag appears twice"})
            continue
        seen.add(key)
        good.append(row)
    if not good and not bad:
        raise MatchError("The file has no rows")
    return good, bad


def compare(rows: list[dict], ours: dict[tuple, float], tolerance_pct: float) -> dict:
    out = {"matched": 0, "different": [], "not_with_us": []}
    for r in rows:
        mine = ours.get((r["device"], r["tag"], r["day"]))
        if mine is None:
            out["not_with_us"].append(r)
            continue
        gap = abs(mine - r["value"])
        if gap <= max(abs(r["value"]), abs(mine)) * tolerance_pct / 100 + 1e-9:
            out["matched"] += 1
        else:
            out["different"].append({**r, "ours": round(mine, 3), "gap": round(mine - r["value"], 3)})
    return out


def our_daily(conn, rows: list[dict]) -> dict[tuple, float]:
    """Our value per device, tag and IST day: total for amounts, rise for meter registers, average for the rest."""
    if not rows:
        return {}
    first, last = min(r["day"] for r in rows), max(r["day"] for r in rows)
    if (last - first).days > 400:
        raise MatchError("The file covers more than 400 days. Split it")
    want = defaultdict(set)
    for r in rows:
        want[r["device"]].add(r["tag"])
    tags = {t["num"]: t for t in conn.execute(
        "select t.num, t.code, t.kind, d.code device from wg.tag t join wg.device d on d.id = t.device_id where d.code = any(%s)",
        (list(want),)).fetchall() if t["code"] in want[t["device"]]}
    out = {}
    for r in conn.execute(
            """select tag_num, (ts at time zone 'Asia/Kolkata')::date d, sum(value) total, avg(value) mean, max(value) - min(value) rise,
                      max(value) high from wg.observation
               where tag_num = any(%s) and ts >= %s and ts < %s and quality & %s = 0 group by 1, 2""",
            (list(tags), datetime.combine(first, time(0), IST), datetime.combine(last + timedelta(days=1), time(0), IST), BAD_BITS)).fetchall():
        t = tags[r["tag_num"]]
        pick = {"hourly_total": "total", "daily_total": "total", "counter": "rise", "monthly_counter": "rise", "daily_counter": "high"}
        out[(t["device"], t["code"], r["d"])] = float(r[pick.get(t["kind"], "mean")])
    return out


def match(conn, text: str, source: str, tolerance_pct: float, actor: str) -> dict:
    good, bad = read_rows(text)
    res = compare(good, our_daily(conn, good), tolerance_pct)
    detail = {"tolerance_pct": tolerance_pct, "matched": res["matched"], "different": res["different"][:500],
              "not_with_us": res["not_with_us"][:500], "unreadable": bad[:500],
              "counts": {"rows": len(good) + len(bad), "matched": res["matched"], "different": len(res["different"]),
                         "not_with_us": len(res["not_with_us"]), "unreadable": len(bad)}}
    wrong = len(res["different"]) + len(res["not_with_us"]) + len(bad)
    detail = json.loads(json.dumps(detail, default=str))
    row = conn.execute(
        "insert into wg.reconciliation_run(source, files, rows_checked, mismatches, passed, detail, tenant_id, created_by)"
        " values (%s, 1, %s, %s, %s, %s, wg.request_tenant(), %s) returning id, at", (source, len(good) + len(bad), wrong, wrong == 0,
                                                                                     json.dumps(detail), actor)).fetchone()
    return {"id": row["id"], "at": row["at"], "source": source, "passed": wrong == 0, **detail}


class ReconRepo:
    def __init__(self, conn):
        self.conn = conn

    def runs(self) -> list[dict]:
        return self.conn.execute("select id, at, source, files, rows_checked, mismatches, passed, created_by from wg.reconciliation_run"
                                 " order by at desc, id desc limit 50").fetchall()

    def run(self, run_id: int) -> dict | None:
        return self.conn.execute("select * from wg.reconciliation_run where id = %s", (run_id,)).fetchone()

    def balance(self) -> dict:
        """Does every row read end up somewhere? read = accepted + repeated + rejected."""
        return self.conn.execute(
            """select count(*) files, count(*) filter (where status = 'done') loaded_files, count(*) filter (where status = 'skipped') skipped_files,
                      count(*) filter (where status = 'failed') failed_files,
                      coalesce(sum(rows_read), 0) rows_read, coalesce(sum(rows_bad), 0) rows_bad, coalesce(sum(rows_duplicate), 0) rows_duplicate,
                      coalesce(sum(rows_conflict), 0) rows_conflict, count(*) filter (where rows_duplicate is null) not_counted,
                      coalesce(sum(rows_loaded), 0) rows_stored,
                      (select count(*) from wg.rejected_row) quarantined,
                      count(*) filter (where rows_bad <> (select count(*) from wg.rejected_row r where r.batch_id = b.id)) quarantine_differs
               from wg.import_batch b""").fetchone()
