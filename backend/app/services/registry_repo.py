"""Read queries for the asset registry."""


class RegistryRepo:
    def __init__(self, conn):
        self.conn = conn

    def list_sites(self) -> list[dict]:
        return self.conn.execute(
            """
            select s.code, s.name, s.name_te, s.site_type, s.status,
                   count(distinct d.id) as device_count,
                   count(t.id) as tag_count,
                   max(tl.ts) as last_data_at
            from wg.site s
            left join wg.device d on d.site_id = s.id
            left join wg.tag t on t.device_id = d.id
            left join wg.tag_latest tl on tl.tag_id = t.id
            group by s.id
            order by s.site_type, s.name
            """
        ).fetchall()

    def map_sites(self) -> list[dict]:
        """Every site with its position (if known), how far the position can be trusted, and its current state."""
        return self.conn.execute(
            """
            select s.code, s.name, s.site_type, s.status,
                   extensions.st_y(s.location::extensions.geometry) as lat,
                   extensions.st_x(s.location::extensions.geometry) as lon,
                   s.location_source, s.location_note, s.location_updated_by, s.location_updated_at,
                   wg.location_status(s.id) as verification,
                   (select count(*) from wg.device d where d.site_id = s.id) as device_count,
                   (select max(tl.ts) from wg.device d join wg.tag t on t.device_id = d.id
                      join wg.tag_latest tl on tl.tag_id = t.id where d.site_id = s.id and tl.quality & 64 = 0) as last_data_at,
                   (select count(*) from wg.alert a where a.site_id = s.id and a.status <> 'cleared') as open_alerts,
                   (select max(case a.severity when 'critical' then 3 when 'warning' then 2 else 1 end)
                      from wg.alert a where a.site_id = s.id and a.status <> 'cleared') as alert_level,
                   (select count(*) from wg.incident i where i.site_id = s.id and i.status <> 'closed') as open_incidents
            from wg.site s
            order by s.site_type, s.name
            """
        ).fetchall()

    def set_location(self, code: str, lat: float, lon: float, source: str, note: str | None, actor: str) -> dict | None:
        with self.conn.transaction():
            before = self.conn.execute(
                "select extensions.st_y(location::extensions.geometry) lat, extensions.st_x(location::extensions.geometry) lon,"
                " location_source from wg.site where code = %s for update", (code,)).fetchone()
            if before is None:
                return None
            self.conn.execute(
                "update wg.site set location = extensions.st_setsrid(extensions.st_makepoint(%s, %s), 4326)::extensions.geography,"
                " location_source = %s, location_note = %s, location_updated_by = %s, location_updated_at = now() where code = %s",
                (lon, lat, source, note, actor, code))
            from psycopg.types.json import Jsonb
            self.conn.execute(
                "insert into wg.audit_log(actor, action, entity, entity_id, detail) values (%s, 'set location', 'site', %s, %s)",
                (actor, code, Jsonb({"before": before, "after": {"lat": lat, "lon": lon, "location_source": source}})))
        return next(s for s in self.map_sites() if s["code"] == code)

    def get_site(self, code: str) -> dict | None:
        site = self.conn.execute(
            "select s.id, s.code, s.name, s.name_te, s.site_type, s.status, s.notes, "
            " extensions.st_y(s.location::extensions.geometry) as lat, "
            " extensions.st_x(s.location::extensions.geometry) as lon "
            "from wg.site s where s.code = %s",
            (code,),
        ).fetchone()
        if site is None:
            return None
        site["aliases"] = [
            r["alias"] for r in self.conn.execute("select alias from wg.site_alias where site_id = %s", (site["id"],))
        ]
        site["devices"] = self.conn.execute(
            "select d.code, d.name, d.vendor_device_id, d.vendor_device_type, d.status, d.last_calibration_on, d.notes,"
            " (select count(*) from wg.tag t where t.device_id = d.id) as tag_count "
            "from wg.device d where d.site_id = %s order by d.name",
            (site["id"],),
        ).fetchall()
        del site["id"]
        return site

    def list_tags(self, device_code: str) -> list[dict]:
        from .telemetry_repo import TelemetryRepo
        shown = {r["tag_code"]: r for r in TelemetryRepo(self.conn).latest() if r["device_code"] == device_code}
        rows = self.conn.execute(
            """
            select t.code, t.name, t.quantity, t.unit, t.kind, t.range_min, t.range_max,
                   tl.ts as last_ts, tl.value as last_value, tl.quality as last_quality
            from wg.tag t
            join wg.device d on d.id = t.device_id
            left join wg.tag_latest tl on tl.tag_id = t.id
            where d.code = %s
            order by t.code
            """,
            (device_code,),
        ).fetchall()
        for r in rows:  # same values as the dashboards: day and month totals, pump state from D45-D48
            if x := shown.get(r["code"]):
                r.update(last_ts=x["ts"], last_value=x["value"], last_quality=x["quality"])
        return rows

    def summary(self) -> dict:
        return self.conn.execute(
            """
            select (select count(*) from wg.site)   as sites,
                   (select count(*) from wg.device) as devices,
                   (select count(*) from wg.tag)    as tags,
                   (select count(*) from wg.device where status = 'stale') as stale_devices,
                   (select count(*) from wg.quality_issue where status <> 'resolved') as open_quality_issues,
                   (select max(ts) from wg.tag_latest) as as_of
            """
        ).fetchone()

    def _table_exists(self, table: str) -> bool:
        return bool(self.conn.execute("select to_regclass(%s) is not null as ok", (f"wg.{table}",)).fetchone()["ok"])

    def usage(self) -> dict:
        """How much of WaterGrid is in use, for the Usage card. Read only. None = not tracked yet / table not created."""
        c = self.conn
        devices = c.execute("select count(*) as n from wg.device").fetchone()["n"]
        rules = None
        if self._table_exists("alert_rule"):
            r = c.execute("select count(*) as n, count(*) filter (where enabled) as on_n from wg.alert_rule").fetchone()
            rules = {"total": r["n"], "enabled": r["on_n"]}
        reports = None
        if self._table_exists("report_run"):
            reports = c.execute("select count(*) as n from wg.report_run where status = 'done'").fetchone()["n"]
        return {"devices": devices, "alert_rules": rules, "reports": reports,
                "contacts": None, "sms": None, "email": None, "widgets": None}

    DEVICE_SELECT = """
        select d.code, d.name, d.vendor_device_id, d.vendor_device_type, d.status, d.last_calibration_on, d.notes,
               s.code as site_code, s.name as site_name, s.site_type,
               count(t.id) as tag_count,
               count(tl.tag_id) as tags_with_data,
               max(tl.ts) as last_data_at,
               coalesce(bool_or((tl.quality & 64) <> 0), false) as has_sample,
               coalesce(bool_and((tl.quality & 64) <> 0), false) as all_sample,
               (select count(*) from wg.quality_issue i
                 where i.status <> 'resolved' and i.severity <> 'info'
                   and (i.device_id = d.id or i.tag_id in (select id from wg.tag where device_id = d.id))) as open_issues
        from wg.device d
        join wg.site s on s.id = d.site_id
        left join wg.tag t on t.device_id = d.id
        left join wg.tag_latest tl on tl.tag_id = t.id
    """

    def list_devices(self) -> list[dict]:
        return self.conn.execute(self.DEVICE_SELECT + " group by d.id, s.id order by d.name").fetchall()

    def get_device(self, code: str) -> dict | None:
        return self.conn.execute(self.DEVICE_SELECT + " where d.code = %s group by d.id, s.id", (code,)).fetchone()
