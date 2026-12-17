"""Read queries for telemetry: latest values and chart series."""

from datetime import datetime, timedelta, timezone

MAX_RAW_POINTS = 4000
TARGET_BUCKETS = 500


class TelemetryRepo:
    def __init__(self, conn):
        self.conn = conn

    def at(self, when) -> list[dict]:
        """Value of every tag as it stood at a past moment (the last reading at or before it, within 2 days)."""
        return self.conn.execute(
            """
            select s.code as site_code, s.site_type, d.code as device_code, d.vendor_device_id,
                   t.code as tag_code, t.name, t.quantity, t.unit, t.kind, t.range_min, t.range_max,
                   o.ts, o.value, o.quality
            from wg.tag t
            join wg.device d on d.id = t.device_id
            join wg.site s on s.id = d.site_id
            left join lateral (select ts, value, quality from wg.observation
                               where tag_num = t.num and ts <= %s and ts > %s - interval '2 days'
                               order by ts desc limit 1) o on true
            order by s.code, d.code, t.code
            """, (when, when)).fetchall()

    def latest(self) -> list[dict]:
        """Latest value of every tag, with its site and device, for dashboards."""
        return self.conn.execute(
            """
            select s.code as site_code, s.site_type, d.code as device_code, d.vendor_device_id,
                   t.code as tag_code, t.name, t.quantity, t.unit, t.kind, t.range_min, t.range_max,
                   tl.ts, tl.value, tl.quality
            from wg.tag t
            join wg.device d on d.id = t.device_id
            join wg.site s on s.id = d.site_id
            left join wg.tag_latest tl on tl.tag_id = t.id
            order by s.code, d.code, t.code
            """
        ).fetchall()

    def data_end(self, mode: str) -> datetime:
        """End of the data window: the last stored reading in export mode, the wall clock in live mode."""
        now = datetime.now(timezone.utc)
        if mode != "export":
            return now
        row = self.conn.execute("select max(ts) as ts from wg.tag_latest").fetchone()
        return min(row["ts"], now) if row and row["ts"] else now

    def series(self, device_code: str, tag_code: str, hours: float, end: datetime | None = None) -> dict | None:
        tag = self.conn.execute(
            "select t.num, t.code, t.name, t.unit, t.kind, t.quantity, t.range_min, t.range_max, tl.ts as last_ts "
            "from wg.tag t join wg.device d on d.id = t.device_id "
            "left join wg.tag_latest tl on tl.tag_id = t.id "
            "where d.code = %s and t.code = %s",
            (device_code, tag_code),
        ).fetchone()
        if tag is None:
            return None
        num = tag.pop("num")
        end = end or datetime.now(timezone.utc)
        start = end - timedelta(hours=hours)

        # Value holding at the window start (storage is change-only).
        before = self.conn.execute(
            "select value from wg.observation where tag_num = %s and ts < %s order by ts desc limit 1",
            (num, start),
        ).fetchone()
        count = self.conn.execute(
            "select count(*) as n from wg.observation where tag_num = %s and ts >= %s and ts <= %s",
            (num, start, end),
        ).fetchone()["n"]

        if count <= MAX_RAW_POINTS:
            rows = self.conn.execute(
                "select ts as t, value as v from wg.observation "
                "where tag_num = %s and ts >= %s and ts <= %s order by ts",
                (num, start, end),
            ).fetchall()
            bucket = None
        else:
            bucket = timedelta(seconds=max(60, int((end - start).total_seconds() / TARGET_BUCKETS)))
            rows = self.conn.execute(
                """
                select date_bin(%s, ts, %s) as t,
                       (array_agg(value order by ts desc))[1] as v,
                       min(value) as min, max(value) as max
                from wg.observation
                where tag_num = %s and ts >= %s and ts <= %s
                group by 1 order by 1
                """,
                (bucket, start, num, start, end),
            ).fetchall()

        if before and before["value"] is not None and (not rows or rows[0]["t"] > start):
            rows.insert(0, {"t": start, "v": before["value"]})
        return {
            "tag": tag,
            "start": start,
            "end": end,
            "bucket_seconds": int(bucket.total_seconds()) if bucket else None,
            "points": rows,
        }
