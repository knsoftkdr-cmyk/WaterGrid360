"""Queries and actions behind the data-quality workbench (DATA-07) and entity resolution (DATA-01)."""

from datetime import datetime

ISSUE_SELECT = """
    select i.id, i.rule_code, r.name as rule_name, i.severity, i.status, i.assigned_to,
           i.started_at, i.ended_at, i.detail, i.created_at, i.updated_at, i.last_evaluated_at,
           t.code as tag_code, t.name as tag_name, t.unit,
           coalesce(d.code, d2.code) as device_code, coalesce(d.name, d2.name) as device_name,
           coalesce(d.vendor_device_id, d2.vendor_device_id) as vendor_device_id,
           s.code as site_code, s.name as site_name
    from wg.quality_issue i
    join wg.quality_rule r on r.code = i.rule_code
    left join wg.tag t on t.id = i.tag_id
    left join wg.device d on d.id = t.device_id
    left join wg.device d2 on d2.id = i.device_id
    left join wg.site s on s.id = coalesce(d.site_id, d2.site_id)
"""

ACTIONS = {
    "assign": None,          # keeps status, sets assigned_to
    "acknowledge": "acknowledged",
    "resolve": "resolved",
    "reopen": "open",
}


class QualityRepo:
    def __init__(self, conn):
        self.conn = conn

    def summary(self) -> dict:
        c = self.conn
        return {
            "by_severity": c.execute(
                "select severity, count(*) n from wg.quality_issue where status <> 'resolved' group by 1"
            ).fetchall(),
            "by_rule": c.execute(
                "select i.rule_code, r.name, i.severity, count(*) n from wg.quality_issue i "
                "join wg.quality_rule r on r.code = i.rule_code where i.status <> 'resolved' "
                "group by 1, 2, 3 order by 4 desc"
            ).fetchall(),
            "by_status": c.execute("select status, count(*) n from wg.quality_issue group by 1").fetchall(),
            "completeness": c.execute(
                "select round(avg(completeness), 1) avg, count(*) tags, "
                "count(*) filter (where completeness < 95) below_95, max(as_of) as_of from wg.tag_quality_summary"
            ).fetchone(),
            "rejected": c.execute(
                "select count(*) total, count(*) filter (where status = 'open') open from wg.rejected_row"
            ).fetchone(),
            "imports": c.execute(
                "select count(*) files, count(*) filter (where status = 'done') done, "
                "count(*) filter (where status = 'skipped') skipped, coalesce(sum(rows_read), 0) rows_read, "
                "coalesce(sum(rows_loaded), 0) rows_stored, coalesce(sum(rows_bad), 0) rows_rejected "
                "from wg.import_batch"
            ).fetchone(),
            "last_run": c.execute(
                "select at, detail from wg.audit_log where entity = 'quality' and action = 'evaluate' "
                "order by at desc limit 1"
            ).fetchone(),
        }

    def issues(self, status: str | None, severity: str | None, rule: str | None, site: str | None) -> list[dict]:
        where, args = [], []
        if status == "active":
            where.append("i.status <> 'resolved'")
        elif status:
            where.append("i.status = %s")
            args.append(status)
        if severity:
            where.append("i.severity = %s")
            args.append(severity)
        if rule:
            where.append("i.rule_code = %s")
            args.append(rule)
        if site:
            where.append("s.code = %s")
            args.append(site)
        sql = ISSUE_SELECT + (" where " + " and ".join(where) if where else "") + (
            " order by case i.severity when 'critical' then 0 when 'warning' then 1 else 2 end, i.updated_at desc"
        )
        return self.conn.execute(sql, args).fetchall()

    def issue(self, issue_id: str) -> dict | None:
        row = self.conn.execute(ISSUE_SELECT + " where i.id = %s", (issue_id,)).fetchone()
        if row:
            row["events"] = self.conn.execute(
                "select at, actor, action, note from wg.quality_issue_event where issue_id = %s order by at",
                (issue_id,),
            ).fetchall()
        return row

    def act(self, issue_id: str, action: str, actor: str, assigned_to: str | None, note: str | None) -> dict | None:
        if action not in ACTIONS:
            raise ValueError(f"unknown action {action}")
        with self.conn.transaction():
            current = self.conn.execute(
                "select status from wg.quality_issue where id = %s for update", (issue_id,)
            ).fetchone()
            if current is None:
                return None
            new_status = ACTIONS[action] or current["status"]
            if action == "assign":
                if not assigned_to:
                    raise ValueError("assigned_to is required")
                self.conn.execute(
                    "update wg.quality_issue set assigned_to = %s, updated_at = now() where id = %s",
                    (assigned_to, issue_id),
                )
            else:
                self.conn.execute(
                    "update wg.quality_issue set status = %s, updated_at = now() where id = %s", (new_status, issue_id)
                )
            label = f"{action} → {assigned_to}" if action == "assign" else action
            self.conn.execute(
                "insert into wg.quality_issue_event(issue_id, actor, action, note) values (%s, %s, %s, %s)",
                (issue_id, actor, label, note),
            )
            self.conn.execute(
                "insert into wg.audit_log(actor, action, entity, entity_id, detail) "
                "values (%s, %s, 'quality_issue', %s, jsonb_build_object('note', %s::text, 'assigned_to', %s::text))",
                (actor, action, issue_id, note, assigned_to),
            )
        return self.issue(issue_id)

    def rejected(self, status: str | None, limit: int = 500) -> list[dict]:
        sql = (
            "select r.id, r.row_no, r.raw, r.reason_code, r.status, r.corrected_ts, r.corrected_value, "
            " r.resolved_by, r.resolved_at, r.note, b.file_name, b.id as batch_id, t.code as tag_code, "
            " d.code as device_code "
            "from wg.rejected_row r join wg.import_batch b on b.id = r.batch_id "
            "left join wg.tag t on t.id = b.tag_id left join wg.device d on d.id = t.device_id "
        )
        args: list = []
        if status:
            sql += "where r.status = %s "
            args.append(status)
        sql += "order by b.file_name, r.row_no limit %s"
        args.append(limit)
        return self.conn.execute(sql, args).fetchall()

    def ignore_rejected(self, row_id: int, actor: str, note: str | None) -> bool:
        with self.conn.transaction():
            n = self.conn.execute(
                "update wg.rejected_row set status = 'ignored', resolved_by = %s, resolved_at = now(), note = %s "
                "where id = %s and status = 'open'",
                (actor, note, row_id),
            ).rowcount
            if n:
                self.conn.execute(
                    "insert into wg.audit_log(actor, action, entity, entity_id, detail) "
                    "values (%s, 'ignore', 'rejected_row', %s, jsonb_build_object('note', %s::text))",
                    (actor, str(row_id), note),
                )
        return bool(n)

    def imports(self) -> list[dict]:
        return self.conn.execute(
            "select b.id, b.file_name, b.file_sha256, b.status, b.skipped_reason, b.rows_read, b.rows_loaded, "
            " b.rows_bad, b.first_ts, b.last_ts, b.parser_version, b.schema_version, b.finished_at, "
            " t.code as tag_code, d.code as device_code, e.uri as evidence_uri "
            "from wg.import_batch b left join wg.tag t on t.id = b.tag_id "
            "left join wg.device d on d.id = t.device_id left join wg.evidence e on e.id = b.evidence_id "
            "order by b.file_name"
        ).fetchall()

    def completeness(self) -> list[dict]:
        return self.conn.execute(
            "select s.code as site_code, s.name as site_name, d.code as device_code, t.code as tag_code, t.name, "
            " q.completeness, q.gaps, q.missing_hours, q.first_ts, q.last_ts "
            "from wg.tag_quality_summary q join wg.tag t on t.id = q.tag_id "
            "join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id "
            "order by q.completeness, s.name"
        ).fetchall()

    def resolve(self, device_code: str, tag_code: str) -> dict | None:
        """DATA-01: one tag resolved through device, site, area, scheme and tenant, with refs and issues."""
        row = self.conn.execute(
            """
            select t.id as tag_id, t.code as tag_code, t.name as tag_name, t.unit, t.quantity,
                   d.id as device_id, d.code as device_code, d.name as device_name, d.vendor_device_id,
                   s.id as site_id, s.code as site_code, s.name as site_name, s.site_type, s.customer_class,
                   extensions.st_asgeojson(s.location)::jsonb as site_location,
                   a.code as area_code, a.name as area_name, a.level as area_level,
                   sc.code as scheme_code, sc.name as scheme_name, tn.code as tenant_code, tn.name as tenant_name,
                   tl.ts as last_ts, tl.value as last_value, tl.quality as last_quality
            from wg.tag t join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id
            join wg.scheme sc on sc.id = s.scheme_id join wg.tenant tn on tn.id = sc.tenant_id
            left join wg.admin_area a on a.id = s.area_id
            left join wg.tag_latest tl on tl.tag_id = t.id
            where d.code = %s and t.code = %s
            """,
            (device_code, tag_code),
        ).fetchone()
        if row is None:
            return None
        row["external_refs"] = self.conn.execute(
            "select system, ref, valid_from, valid_to from wg.external_ref "
            "where (entity = 'device' and entity_id = %s) or (entity = 'site' and entity_id = %s) "
            "or (entity = 'tag' and entity_id = %s)",
            (row["device_id"], row["site_id"], row["tag_id"]),
        ).fetchall()
        row["open_issues"] = self.conn.execute(
            "select id, rule_code, severity, status from wg.quality_issue "
            "where (tag_id = %s or device_id = %s) and status <> 'resolved'",
            (row["tag_id"], row["device_id"]),
        ).fetchall()
        row["incidents"] = []      # Phase 5 (incidents) links here
        return row

    def export_rows(self, device_code: str, tag_code: str, start: datetime, end: datetime):
        return self.conn.execute(
            "select o.ts, o.value, o.quality from wg.observation o join wg.tag t on t.num = o.tag_num "
            "join wg.device d on d.id = t.device_id where d.code = %s and t.code = %s and o.ts between %s and %s "
            "order by o.ts",
            (device_code, tag_code, start, end),
        ).fetchall()
