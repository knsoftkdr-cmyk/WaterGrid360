"""Import a reviewed Mirrant export described by a manifest (file -> device and tag).

Mirrant gives the same file name to different pumps and meters, so the file name alone cannot say which tag a file
belongs to. The manifest does, and it lists the files that must not be loaded with the reason.

For every tag the new export replaces what was stored for the same period:
- sample (demo) readings of the tag are removed;
- stored readings inside the period of the new file are replaced by the file;
- if the older stored readings disagree with Mirrant at the same times, they were loaded under the wrong tag or in
  an older scale, so all of them are replaced, and their import batch is marked as superseded.

Hourly files hold the amount of each hour, not a meter reading. Their tags become kind 'hourly_total'.
The last bucket is left out when the hour or day was not finished at export time.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from .importer import _month_after, _record_evidence, _record_rejected, _refresh_latest, _schema_version, latest_allowed
from .mirrant_csv import IST, PARSER_VERSION, compress, parse_file
from .quality import Q_OUT_OF_RANGE, Q_RATE_SPIKE
from .sample_data import QUALITY_SAMPLE

SOURCE = "mirrant_live"
# The most one meter can plausibly record in one hour; more is a counter glitch (seen: 3,652,990 m3 and 804,073 kWh).
MAX_PER_HOUR = {"energy": 5000.0, "volume": 5000.0, "runtime": 1.1}
EDGE_DIFFERENCES = 2  # the last bucket of the older export was unfinished, so it may differ


def bucket_length(file_name: str) -> timedelta | None:
    if re.search(r"hourly\.csv$", file_name, re.I):
        return timedelta(hours=1)
    if re.search(r"daily\.csv$", file_name, re.I):
        return timedelta(days=1)
    return None


def exported_at(file_name: str, day: str) -> datetime:
    """Download time from the name prefix NNNN_HHMMSS__ (IST)."""
    m = re.match(r"\d+_(\d{6})__", file_name)
    if not m:
        raise ValueError(f"no download time in the name {file_name!r}")
    return datetime.strptime(f"{day} {m.group(1)}", "%Y-%m-%d %H%M%S").replace(tzinfo=IST)


def finished(rows: list[tuple[datetime, float]], length: timedelta, until: datetime) -> list[tuple[datetime, float]]:
    return [(ts, v) for ts, v in rows if ts + length <= until]


def quality_of(value: float, quantity: str, range_min: float | None, range_max: float | None,
               length: timedelta | None) -> int:
    if length is not None:
        limit = MAX_PER_HOUR.get(quantity)
        hours = length.total_seconds() / 3600
        return Q_RATE_SPIKE if value < 0 or (limit is not None and value > limit * hours) else 0
    low, high = range_min is not None and value < range_min, range_max is not None and value > range_max
    return Q_OUT_OF_RANGE if low or high else 0


def disagrees(old: list[tuple[datetime, float]], new: list[tuple[datetime, float]]) -> bool:
    """True when the stored readings are not the same series as the file."""
    if not old or not new:
        return False
    by_ts = dict(new)
    inside = [(ts, v) for ts, v in old if new[0][0] <= ts <= new[-1][0]]
    if not inside:
        return False
    same_time = [(v, by_ts[ts]) for ts, v in inside if ts in by_ts]
    different = sum(abs(a - b) > 1e-6 for a, b in same_time)
    return different > EDGE_DIFFERENCES or len(same_time) < 0.5 * len(inside)


def import_one(conn, path: Path, device: str, tag_code: str, day: str, dry_run: bool) -> dict:
    parsed = parse_file(path, latest_allowed(conn))
    length = bucket_length(path.name)
    tag = conn.execute(
        "select t.id, t.num, t.kind, t.quantity, t.range_min, t.range_max from wg.tag t "
        "join wg.device d on d.id = t.device_id where d.vendor_device_id = %s and t.code = %s", (device, tag_code)).fetchone()
    res = {"file": path.name, "device": device, "tag": tag_code, "status": "", "read": parsed.rows_read, "stored": 0,
           "flagged": 0, "replaced_all": False}
    if tag is None:
        return {**res, "status": "failed: tag is not in the registry"}
    if conn.execute("select 1 from wg.import_batch where file_sha256 = %s and file_name = %s and status = 'done'",
                    (parsed.sha256, path.name)).fetchone():
        return {**res, "status": "already imported"}
    rows = finished(parsed.rows, length, exported_at(path.name, day)) if length else compress(parsed.rows)
    if not rows:
        return {**res, "status": "no readings"}
    flagged = [(ts, v, quality_of(v, tag["quantity"], tag["range_min"], tag["range_max"], length)) for ts, v in rows]
    old = [(r["ts"], r["value"]) for r in conn.execute(
        "select ts, value from wg.observation where tag_num = %s and quality & %s = 0 order by ts",
        (tag["num"], QUALITY_SAMPLE)).fetchall()]
    full = disagrees(old, parsed.rows)
    res.update(status="would import" if dry_run else "done", stored=len(rows), replaced_all=full,
               flagged=sum(1 for r in flagged if r[2]))
    if dry_run:
        return res
    first, last = rows[0][0], rows[-1][0]
    with conn.transaction():
        conn.execute("select wg.ensure_observation_partitions(%s, %s)", (first.date(), _month_after(last.date())))
        conn.execute("delete from wg.observation where tag_num = %s and (%s or quality & %s <> 0 or ts between %s and %s)",
                     (tag["num"], full, QUALITY_SAMPLE, first, last))
        with conn.cursor().copy("copy wg.observation (tag_num, ts, value, quality) from stdin") as cp:
            for ts, v, q in flagged:
                cp.write_row((tag["num"], ts, v, q))
        if length == timedelta(hours=1) and tag["kind"] != "hourly_total":
            conn.execute("update wg.tag set kind = 'hourly_total' where id = %s", (tag["id"],))
        if full:
            conn.execute("update wg.import_batch set status = 'skipped', skipped_reason = %s "
                         "where tag_id = %s and status = 'done'",
                         (f"superseded by {SOURCE} {day}: readings did not match Mirrant for this tag", tag["id"]))
        _refresh_latest(conn, tag["id"], tag["num"])
        batch = conn.execute(
            "insert into wg.import_batch(source, file_name, file_sha256, tag_id, rows_read, rows_loaded, rows_bad, rows_duplicate, "
            " rows_conflict, first_ts, last_ts, status, finished_at, evidence_id, parser_version, schema_version) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'done', now(), %s, %s, %s) returning id",
            (SOURCE, path.name, parsed.sha256, tag["id"], parsed.rows_read, len(rows), parsed.rows_bad, parsed.duplicates,
             parsed.conflicts, first, last,
             _record_evidence(conn, path, parsed), PARSER_VERSION, _schema_version(conn))).fetchone()["id"]
        _record_rejected(conn, batch, parsed)
    return res


def import_manifest(conn, root: Path, dry_run: bool = False, log: Callable[[dict], None] = print) -> list[dict]:
    """Load every file of root/manifest.json. Each tag is one transaction, and running it again is safe."""
    m = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    tags = [(f["device"], f["tag"]) for f in m["files"]]
    if len(tags) != len(set(tags)):
        raise ValueError("the manifest maps two files to one tag")
    out = []
    for f in m["files"]:
        r = import_one(conn, root / m["folder"] / f["file"], f["device"], f["tag"], m["exported"], dry_run)
        log(r)
        out.append(r)
    if not dry_run:
        from .analyser_monitor import run as monitor_analysers

        monitor_analysers(conn)
        conn.commit()
    return out
