"""Load Mirrant CSV exports into wg.observation with lineage. Re-running is safe.

Every file gets an import_batch (content hash, parser and schema version, row counts) and an
evidence record pointing at the original file. Rows that cannot be parsed are kept verbatim in
wg.rejected_row so they can be triaged, corrected and replayed (DATA-07).

Use an autocommit connection: each file is then one real transaction.
"""

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .mirrant_csv import PARSER_VERSION, compress, map_file, parse_file

INTERVAL_KINDS = {"hourly_total", "daily_total"}   # already aggregated; keep every row
QUALITY_CORRECTED = 128                            # observation.quality bit: value came from a replayed correction


FUTURE_TOLERANCE = timedelta(minutes=10)            # clocks differ a little; anything later is not a reading


def latest_allowed(conn, at: datetime | None = None) -> datetime:
    """The latest time a source row may carry. The allowance is the FUTURE_TIMESTAMP rule's setting."""
    row = conn.execute("select params from wg.quality_rule where code = 'FUTURE_TIMESTAMP'").fetchone()
    minutes = (row["params"] or {}).get("tolerance_minutes") if row else None
    return (at or datetime.now(timezone.utc)) + (timedelta(minutes=minutes) if minutes else FUTURE_TOLERANCE)


def _month_after(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def _schema_version(conn) -> str:
    return conn.execute("select max(name) as v from wg.schema_migrations").fetchone()["v"]


def _record_evidence(conn, path: Path, parsed) -> str:
    return conn.execute(
        "insert into wg.evidence(entity, entity_id, kind, uri, sha256, bytes, media_type) "
        "values ('import_file', %s, 'source_file', %s, %s, %s, 'text/csv') returning id",
        (path.name, str(path.resolve()), parsed.sha256, parsed.size),
    ).fetchone()["id"]


def _record_rejected(conn, batch_id, parsed) -> None:
    if not parsed.rejected:
        return
    with conn.cursor().copy("copy wg.rejected_row (batch_id, row_no, raw, reason_code) from stdin") as cp:
        for line_no, raw, reason in parsed.rejected:
            cp.write_row((batch_id, line_no, raw, reason))


def _backfill_lineage(conn, batch_id, path: Path, parsed) -> None:
    """Older batches (before evidence / rejected rows existed) get them added once."""
    row = conn.execute(
        "select evidence_id, (select count(*) from wg.rejected_row where batch_id = b.id) as n "
        "from wg.import_batch b where id = %s",
        (batch_id,),
    ).fetchone()
    with conn.transaction():
        if row["evidence_id"] is None:
            conn.execute(
                "update wg.import_batch set evidence_id = %s, parser_version = coalesce(parser_version, %s) where id = %s",
                (_record_evidence(conn, path, parsed), PARSER_VERSION, batch_id),
            )
        if row["n"] == 0:
            _record_rejected(conn, batch_id, parsed)


def import_file(conn, path: Path) -> dict:
    mapping = map_file(path)
    result = {"file": path.name, "tag": mapping.tag_code, "status": "", "rows_read": 0, "rows_loaded": 0}
    parsed = parse_file(path, latest_allowed(conn))

    existing = conn.execute(
        "select id, status from wg.import_batch where file_sha256 = %s and file_name = %s", (parsed.sha256, path.name)
    ).fetchone()
    if existing and existing["status"] in ("done", "skipped"):
        _backfill_lineage(conn, existing["id"], path, parsed)
        result["status"] = "already imported"
        return result

    tag = None
    if mapping.tag_code:
        tag = conn.execute(
            "select t.id, t.num, t.kind from wg.tag t join wg.device d on d.id = t.device_id "
            "where d.vendor_device_id = %s and t.code = %s",
            (mapping.vendor_device_id, mapping.tag_code),
        ).fetchone()
    reason = mapping.reason or (None if tag else f"tag {mapping.tag_code} not in registry for {mapping.vendor_device_id}")
    schema_version = _schema_version(conn)

    with conn.transaction():
        conn.execute(
            "delete from wg.import_batch where file_sha256 = %s and file_name = %s", (parsed.sha256, path.name)
        )  # failed retry
        evidence_id = _record_evidence(conn, path, parsed)
        if reason:
            conn.execute(
                "insert into wg.import_batch(source, file_name, file_sha256, rows_read, rows_loaded, rows_bad, rows_duplicate, rows_conflict, "
                " status, skipped_reason, finished_at, evidence_id, parser_version, schema_version) "
                "values ('mirrant_csv', %s, %s, %s, 0, %s, %s, %s, 'skipped', %s, now(), %s, %s, %s)",
                (path.name, parsed.sha256, parsed.rows_read, parsed.rows_bad, parsed.duplicates, parsed.conflicts, reason, evidence_id,
                 PARSER_VERSION, schema_version),
            )
            result.update(status=f"skipped: {reason}", rows_read=parsed.rows_read)
            return result

        rows = parsed.rows if tag["kind"] in INTERVAL_KINDS else compress(parsed.rows)
        loaded = 0
        if rows:
            first, last = rows[0][0].date(), rows[-1][0].date()
            conn.execute("select wg.ensure_observation_partitions(%s, %s)", (first, _month_after(last)))
            conn.execute(
                "create temp table if not exists obs_load (ts timestamptz, value double precision) on commit drop"
            )
            conn.execute("truncate obs_load")
            with conn.cursor().copy("copy obs_load (ts, value) from stdin") as cp:
                for ts, v in rows:
                    cp.write_row((ts, v))
            loaded = conn.execute(
                "insert into wg.observation(tag_num, ts, value) select %s, ts, value from obs_load "
                "on conflict (tag_num, ts) do nothing",
                (tag["num"],),
            ).rowcount
            _refresh_latest(conn, tag["id"], tag["num"])
        batch_id = conn.execute(
            "insert into wg.import_batch(source, file_name, file_sha256, tag_id, rows_read, rows_loaded, rows_bad, rows_duplicate, rows_conflict, "
            " first_ts, last_ts, status, finished_at, evidence_id, parser_version, schema_version) "
            "values ('mirrant_csv', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'done', now(), %s, %s, %s) returning id",
            (
                path.name, parsed.sha256, tag["id"], parsed.rows_read, loaded, parsed.rows_bad, parsed.duplicates, parsed.conflicts,
                rows[0][0] if rows else None, rows[-1][0] if rows else None,
                evidence_id, PARSER_VERSION, schema_version,
            ),
        ).fetchone()["id"]
        _record_rejected(conn, batch_id, parsed)
    result.update(status="done", rows_read=parsed.rows_read, rows_loaded=loaded)
    return result


def _refresh_latest(conn, tag_id, tag_num) -> None:
    conn.execute(
        "insert into wg.tag_latest(tag_id, ts, value, quality) "
        "select %s, ts, value, quality from wg.observation where tag_num = %s order by ts desc limit 1 "
        "on conflict (tag_id) do update set ts = excluded.ts, value = excluded.value, "
        " quality = excluded.quality, updated_at = now()",
        (tag_id, tag_num),
    )


def replay_rejected(conn, row_id: int, ts: datetime, value: float, actor: str, note: str | None = None) -> dict:
    """Load a corrected value for a rejected row. The raw row stays as evidence; the observation
    is flagged CORRECTED so trusted analytics can tell it apart from a direct reading."""
    with conn.transaction():
        row = conn.execute(
            "select r.id, r.status, b.tag_id, t.num from wg.rejected_row r "
            "join wg.import_batch b on b.id = r.batch_id left join wg.tag t on t.id = b.tag_id "
            "where r.id = %s for update of r",
            (row_id,),
        ).fetchone()
        if row is None:
            raise LookupError(f"rejected row {row_id} not found")
        if row["tag_id"] is None:
            raise ValueError("this row's file was not mapped to a tag; fix the mapping first")
        if row["status"] != "open":
            raise ValueError(f"row is already {row['status']}")
        conn.execute("select wg.ensure_observation_partitions(%s, %s)", (ts.date(), _month_after(ts.date())))
        conn.execute(
            "insert into wg.observation(tag_num, ts, value, quality) values (%s, %s, %s, %s) "
            "on conflict (tag_num, ts) do update set value = excluded.value, quality = excluded.quality",
            (row["num"], ts, value, QUALITY_CORRECTED),
        )
        _refresh_latest(conn, row["tag_id"], row["num"])
        conn.execute(
            "update wg.rejected_row set status = 'corrected', corrected_ts = %s, corrected_value = %s, "
            " resolved_by = %s, resolved_at = now(), note = %s where id = %s",
            (ts, value, actor, note, row_id),
        )
        conn.execute(
            "insert into wg.audit_log(actor, action, entity, entity_id, detail) "
            "values (%s, 'replay', 'rejected_row', %s, jsonb_build_object('ts', %s::text, 'value', %s::float8))",
            (actor, str(row_id), ts.isoformat(), value),
        )
    return {"id": row_id, "status": "corrected"}


def import_directory(conn, root: Path, log: Callable[[dict], None] = print) -> list[dict]:
    files = sorted(p for p in root.glob("*/*.csv") if p.parent.name.upper() != "TEST")
    results = []
    for path in files:
        r = import_file(conn, path)
        log(r)
        results.append(r)
    return results
