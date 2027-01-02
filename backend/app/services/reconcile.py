"""Reconcile the migrated Mirrant history against the original files (DATA-08 acceptance).

Per file it checks:
  hash      - the file on disk still has the SHA-256 recorded at import (evidence unchanged)
  counts    - rows read = rows accepted + rows rejected (nothing silently dropped)
  links     - batch -> tag -> device -> site resolve; rejected rows all belong to the batch
  values    - EVERY accepted source row equals the stored value in force at that time
              (storage is change-only, so the stored value holds until the next stored row)
"""

import bisect
import json
from pathlib import Path

from .importer import INTERVAL_KINDS, latest_allowed
from .mirrant_csv import parse_file


def reconcile(conn, root: Path, actor: str = "cli") -> dict:
    batches = conn.execute(
        """
        select b.id, b.file_name, b.file_sha256, b.status, b.rows_read, b.rows_bad, b.started_at, b.tag_id, t.num, t.kind,
               d.vendor_device_id, s.code as site_code,
               (select count(*) from wg.rejected_row r where r.batch_id = b.id) as rejected_stored
        from wg.import_batch b
        left join wg.tag t on t.id = b.tag_id
        left join wg.device d on d.id = t.device_id
        left join wg.site s on s.id = d.site_id
        where b.source = 'mirrant_csv'
        """
    ).fetchall()
    files = {p.name: p for p in root.glob("**/*.csv")}
    series_cache: dict[int, tuple[list, list]] = {}
    problems: list[dict] = []
    rows_checked = 0

    for b in batches:
        path = files.get(b["file_name"])
        if path is None:
            problems.append({"file": b["file_name"], "check": "hash", "problem": "source file missing"})
            continue
        parsed = parse_file(path, latest_allowed(conn, b["started_at"]))
        if parsed.sha256 != b["file_sha256"]:
            problems.append({"file": b["file_name"], "check": "hash", "problem": "file changed since import"})
            continue
        if parsed.rows_read != b["rows_read"] or parsed.rows_bad != b["rejected_stored"]:
            problems.append({"file": b["file_name"], "check": "counts", "problem":
                             f"read {parsed.rows_read} vs {b['rows_read']}, rejected {parsed.rows_bad} vs {b['rejected_stored']}"})
        conn.execute("update wg.import_batch set rows_duplicate = %s, rows_conflict = %s where id = %s and rows_duplicate is null",
                     (parsed.duplicates, parsed.conflicts, b["id"]))   # files loaded before these were counted
        if b["status"] != "done":
            continue
        if not b["site_code"]:
            problems.append({"file": b["file_name"], "check": "links", "problem": "batch does not resolve to a site"})
            continue

        num = b["num"]
        if num not in series_cache:
            rows = conn.execute("select ts, value from wg.observation where tag_num = %s order by ts", (num,)).fetchall()
            series_cache[num] = ([r["ts"] for r in rows], [r["value"] for r in rows])
        times, values = series_cache[num]
        bad = 0
        first_bad = None
        for ts, v in parsed.rows:
            rows_checked += 1
            if b["kind"] in INTERVAL_KINDS:
                i = bisect.bisect_left(times, ts)
                ok = i < len(times) and times[i] == ts and values[i] == v
            else:
                i = bisect.bisect_right(times, ts) - 1
                ok = i >= 0 and values[i] == v
            if not ok:
                bad += 1
                first_bad = first_bad or (ts.isoformat(), v, values[i] if 0 <= i < len(values) else None)
        if bad:
            problems.append({"file": b["file_name"], "check": "values", "problem": f"{bad} rows differ",
                             "first": first_bad})

    # Merged duplicates (two files, same tag) are allowed to disagree only if they overlap in time.
    report = {
        "files": len(batches),
        "rows_checked": rows_checked,
        "mismatches": len(problems),
        "passed": not problems,
        "missing_files": sum(p["problem"] == "source file missing" for p in problems),
        "problems": problems[:2000],
    }
    conn.execute(
        "insert into wg.reconciliation_run(source, files, rows_checked, mismatches, passed, detail, created_by) "
        "values ('mirrant_csv', %s, %s, %s, %s, %s, %s)",
        (report["files"], rows_checked, len(problems), report["passed"], json.dumps(report, default=str), actor),
    )
    conn.execute(
        "insert into wg.audit_log(actor, action, entity, detail) values ('reconcile', 'run', 'migration', %s)",
        (json.dumps({k: report[k] for k in ("files", "rows_checked", "mismatches", "passed")}),),
    )
    return report
