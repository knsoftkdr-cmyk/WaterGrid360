"""Downloadable reports, modelled on Mirrant Cloud's Generate / View Generated Reports.

Three kinds:
* readings          - chosen tags over a period, raw or averaged per 15 min / hour / day, one column per tag (CSV/Excel)
* operations        - the Operations analytics workbook (energy per m3, pumping hours, bulk supply, levels)
* alerts_incidents  - alerts and incidents raised in a period, with who handled them

Every run is stored (settings, who, when, file) so it can be downloaded again from the history.
Times are IST. Bad readings (out of range, spike, sample) are left out unless asked for, and then marked.
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timedelta, timezone

from psycopg.types.json import Jsonb

from .analytics import AnalyticsRepo

IST = timezone(timedelta(hours=5, minutes=30))
BAD_BITS = 1 | 8 | 64
INTERVALS = {"raw": None, "15min": 15, "hour": 60, "day": 1440}
AGGS = ("avg", "min", "max", "last")
MAX_DAYS = 92
MAX_TAGS = 60
MAX_ROWS = 200_000
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class ReportError(ValueError):
    pass


def _ist(ts: datetime | None) -> str:
    return ts.astimezone(IST).strftime("%Y-%m-%d %H:%M") if ts else ""


def _num(v):
    return None if v is None else round(float(v), 4)


def _period(start: date, end: date) -> tuple[datetime, datetime]:
    if end < start:
        raise ReportError("The end date is before the start date")
    if (end - start).days + 1 > MAX_DAYS:
        raise ReportError(f"Choose at most {MAX_DAYS} days")
    return datetime.combine(start, time(0), IST), datetime.combine(end + timedelta(days=1), time(0), IST)


# ---------------------------------------------------------------------------------------------- builders
def readings_table(conn, tag_ids: list[str], start: date, end: date, interval: str, agg: str,
                   include_bad: bool) -> tuple[list[str], list[list], list[dict]]:
    """Header, rows (one per time) and the tag list for a readings report."""
    if not tag_ids:
        raise ReportError("Choose at least one tag")
    if len(tag_ids) > MAX_TAGS:
        raise ReportError(f"Choose at most {MAX_TAGS} tags")
    t0, t1 = _period(start, end)
    return readings_between(conn, tag_ids, t0, t1, interval, agg, include_bad)


def readings_between(conn, tag_ids: list[str], t0: datetime, t1: datetime, interval: str, agg: str,
                     include_bad: bool) -> tuple[list[str], list[list], list[dict]]:
    if not tag_ids:
        raise ReportError("Choose at least one tag")
    if interval not in INTERVALS or agg not in AGGS:
        raise ReportError("Unknown interval or calculation")
    tags = conn.execute(
        """select t.id::text id, t.num, t.code, t.name, t.unit, d.code device, s.code site, s.name site_name
           from wg.tag t join wg.device d on d.id = t.device_id left join wg.site s on s.id = d.site_id
           where t.id::text = any(%s) order by s.name, d.code, t.code""", (tag_ids,)).fetchall()
    if not tags:
        raise ReportError("None of the chosen tags exist")
    nums = [t["num"] for t in tags]
    good = "" if include_bad else f"and quality & {BAD_BITS} = 0"
    minutes = INTERVALS[interval]
    if minutes is None:
        rows = conn.execute(
            f"""select ts b, tag_num, value v, quality q from wg.observation
                where tag_num = any(%s) and ts >= %s and ts < %s {good} order by ts limit %s""",
            (nums, t0, t1, MAX_ROWS + 1)).fetchall()
    else:
        fn = {"avg": "avg(value)", "min": "min(value)", "max": "max(value)",
              "last": "(array_agg(value order by ts desc))[1]"}[agg]
        # day buckets start at IST midnight; shorter ones on the IST clock too
        rows = conn.execute(
            f"""select date_bin(make_interval(mins => %s), ts, %s) b, tag_num, {fn} v, bit_or(quality) q
                from wg.observation where tag_num = any(%s) and ts >= %s and ts < %s {good}
                group by 1, 2 order by 1 limit %s""",
            (minutes, datetime.combine(t0.astimezone(IST).date(), time(0), IST), nums, t0, t1, MAX_ROWS + 1)).fetchall()
    if len(rows) > MAX_ROWS:
        raise ReportError("Too many readings: choose fewer tags, a shorter period or a longer interval")
    col = {t["num"]: i for i, t in enumerate(tags)}
    wide: dict[datetime, list] = {}
    for r in rows:
        line = wide.setdefault(r["b"], [None] * len(tags))
        v = _num(r["v"])
        if include_bad and r["q"] and r["q"] & BAD_BITS and v is not None:
            v = f"{v} (bad)"
        line[col[r["tag_num"]]] = v
    header = ["Time (IST)"] + [f"{t['site_name'] or t['site']} · {t['name']}" + (f" ({t['unit']})" if t["unit"] else "")
                               for t in tags]
    body = [[_ist(ts)] + vals for ts, vals in sorted(wide.items())]
    return header, body, tags


def alerts_incidents_tables(conn, start: date, end: date) -> dict[str, tuple[list[str], list[list]]]:
    t0, t1 = _period(start, end)
    alerts = conn.execute(
        """select a.raised_at, a.rule_code, a.severity, a.status, s.name site, a.message, a.value, a.worst_value,
                  a.acknowledged_by, a.acknowledged_at, a.cleared_at, i.ref
           from wg.alert a left join wg.site s on s.id = a.site_id left join wg.incident i on i.id = a.incident_id
           where a.raised_at >= %s and a.raised_at < %s order by a.raised_at""", (t0, t1)).fetchall()
    incidents = conn.execute(
        """select i.ref, i.created_at, i.title, i.category, i.severity, i.status, s.name site, i.reported_by,
                  i.assigned_to, i.resolution, i.resolved_by, i.approved_by, i.closed_at,
                  (select count(*) from wg.work_order w where w.incident_id = i.id) wos
           from wg.incident i left join wg.site s on s.id = i.site_id
           where i.created_at >= %s and i.created_at < %s order by i.created_at""", (t0, t1)).fetchall()
    return {
        "Alerts": (["Raised (IST)", "Rule", "Severity", "Status", "Site", "Message", "Value", "Worst value",
                    "Acknowledged by", "Acknowledged (IST)", "Cleared (IST)", "Incident"],
                   [[_ist(a["raised_at"]), a["rule_code"], a["severity"], a["status"], a["site"], a["message"],
                     _num(a["value"]), _num(a["worst_value"]), a["acknowledged_by"], _ist(a["acknowledged_at"]),
                     _ist(a["cleared_at"]), a["ref"]] for a in alerts]),
        "Incidents": (["Ref", "Raised (IST)", "Title", "Category", "Severity", "Status", "Site", "Raised by",
                       "Assigned to", "Resolution", "Resolved by", "Approved by", "Closed (IST)", "Work orders"],
                      [[i["ref"], _ist(i["created_at"]), i["title"], i["category"], i["severity"], i["status"],
                        i["site"], i["reported_by"], i["assigned_to"], i["resolution"], i["resolved_by"],
                        i["approved_by"], _ist(i["closed_at"]), i["wos"]] for i in incidents]),
    }


# ---------------------------------------------------------------------------------------------- file writers
def to_csv(header: list[str], rows: list[list]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM so Excel opens Telugu / ³ correctly


def to_xlsx(sheets: dict[str, tuple[list[str], list[list]]], about: list[tuple[str, str]]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    head = PatternFill("solid", fgColor="0F2A44")
    first = True
    for name, (header, rows) in sheets.items():
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = name[:31]
        ws.append(header)
        for c in ws[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), head
            c.alignment = Alignment(wrap_text=True, vertical="top")
        for r in rows:
            ws.append(r)
        ws.freeze_panes = "B2"
        for i, h in enumerate(header, 1):
            ws.column_dimensions[get_column_letter(i)].width = max(12, min(42, len(str(h)) + 2))
    ws = wb.create_sheet("About")
    for k, v in about:
        ws.append([k, v])
        ws.cell(ws.max_row, 1).font = Font(bold=True)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 22, 90
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ---------------------------------------------------------------------------------------------- runs
class ReportRepo:
    def __init__(self, conn, mode: str = "export"):
        self.conn = conn
        self.mode = mode

    def catalog(self) -> list[dict]:
        """Sites → devices → tags for the report picker (only tags that have readings)."""
        return self.conn.execute(
            """select s.code site, s.name site_name, s.site_type, d.code device, d.name device_name,
                      t.id::text tag_id, t.code tag, t.name, t.unit, t.quantity
               from wg.tag t join wg.device d on d.id = t.device_id left join wg.site s on s.id = d.site_id
               where exists (select 1 from wg.tag_latest tl where tl.tag_id = t.id)
               order by s.name, d.code, t.name""").fetchall()

    def data_range(self) -> dict:
        # from the import log (Mirrant files loaded), which is tiny, instead of scanning the readings
        r = self.conn.execute("select min(first_ts) a, max(last_ts) b from wg.import_batch "
                              "where status = 'done' and first_ts is not null").fetchone()
        return {"first_day": r["a"].astimezone(IST).date().isoformat() if r["a"] else None,
                "last_day": r["b"].astimezone(IST).date().isoformat() if r["b"] else None}

    def generate(self, p: dict, user) -> dict:
        kind, fmt = p["kind"], p.get("format", "xlsx")
        start, end = p.get("start"), p.get("end")
        made_at = datetime.now(IST).strftime("%d %b %Y %H:%M IST")
        about = [("Report", ""), ("Scheme", "JC Nagi Reddy RWS Scheme, Tadipatri"), ("Generated by", user.full_name),
                 ("Generated at", made_at), ("Source", "WaterGrid 360, from Mirrant field data")]
        try:
            if kind == "readings":
                header, rows, tags = readings_table(self.conn, p["tag_ids"], start, end, p.get("interval", "hour"),
                                                    p.get("agg", "avg"), bool(p.get("include_bad")))
                interval = {"raw": "every reading (change-only)", "15min": "15 minutes", "hour": "hourly",
                            "day": "daily"}[p.get("interval", "hour")]
                title = p.get("title") or f"Readings {start} to {end} {p.get('interval', 'hour')}"
                about[0] = ("Report", title)
                about += [("Period", f"{start} to {end} (IST)"), ("Interval", interval),
                          ("Calculation", "-" if p.get("interval") == "raw" else p.get("agg", "avg")),
                          ("Bad readings", "included and marked (bad)" if p.get("include_bad") else
                           "left out (out of range, spike, sample)"),
                          ("Tags", ", ".join(f"{t['site']}/{t['device']}/{t['code']}" for t in tags)),
                          ("Note", "Mirrant stores a value only when it changes, so raw rows are uneven in time.")]
                n = len(rows)
                data = to_csv(header, rows) if fmt == "csv" else to_xlsx({"Readings": (header, rows)}, about)
            elif kind == "operations":
                from .report import operations_workbook
                days = max(1, min(int(p.get("days", 7)), 31))
                ops = AnalyticsRepo(self.conn).operations(days, self.mode)
                title = p.get("title") or f"Operations {ops['window']['first_day']} to {ops['window']['last_day']}"
                data, n, fmt = operations_workbook(ops, user.full_name, made_at), days, "xlsx"
            elif kind == "alerts_incidents":
                sheets = alerts_incidents_tables(self.conn, start, end)
                title = p.get("title") or f"Alerts and incidents {start} to {end}"
                about[0] = ("Report", title)
                about.append(("Period", f"{start} to {end} (IST)"))
                n = sum(len(r) for _, r in sheets.values())
                if fmt == "csv":
                    h, r = sheets["Incidents"] if p.get("sheet") == "incidents" else sheets["Alerts"]
                    data = to_csv(h, r)
                else:
                    data = to_xlsx(sheets, about)
            else:
                raise ReportError("Unknown report type")
        except ReportError as exc:
            self._store(p, user, kind, p.get("title") or kind, error=str(exc))
            raise
        safe = "_".join("".join(ch if ch.isalnum() or ch == "-" else " " for ch in title).split())[:80]
        name = f"WaterGrid360_{safe}.{fmt}"
        ctype = "text/csv; charset=utf-8" if fmt == "csv" else XLSX
        return self._store(p, user, kind, title, rows=n, name=name, ctype=ctype, data=data)

    def _store(self, p, user, kind, title, rows=None, name=None, ctype=None, data=None, error=None) -> dict:
        params = {k: (v.isoformat() if isinstance(v, date) else v) for k, v in p.items()}
        r = self.conn.execute(
            """insert into wg.report_run(kind, title, params, status, error, rows, file_name, content_type,
                   size_bytes, data, created_by) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               returning id, kind, title, params, status, error, rows, file_name, size_bytes, created_by, created_at""",
            (kind, title[:200], Jsonb(params), "failed" if error else "done", error, rows, name, ctype,
             len(data) if data else None, data, user.username)).fetchone()
        self.conn.execute("delete from wg.report_run where created_at < now() - interval '90 days'")
        self.conn.commit()
        return r

    def history(self, mine_only: bool, username: str) -> list[dict]:
        where = "where created_by = %s" if mine_only else ""
        return self.conn.execute(
            f"""select id, kind, title, params, status, error, rows, file_name, size_bytes, created_by, created_at
                from wg.report_run {where} order by created_at desc limit 200""",
            (username,) if mine_only else ()).fetchall()

    def file(self, run_id: str) -> dict | None:
        return self.conn.execute(
            "select file_name, content_type, data from wg.report_run where id::text = %s and status = 'done'",
            (run_id,)).fetchone()


def device_export(conn, mode: str, device_code: str, tag_codes: list[str], hours: float, interval: str,
                  agg: str, fmt: str, include_bad: bool, user_name: str,
                  end_at: datetime | None = None) -> tuple[bytes, str, str]:
    """The device page's trend download: chosen tags (or all) for the last N hours, as Excel or CSV."""
    dev = conn.execute(
        """select d.id, d.code, d.name, s.name site from wg.device d left join wg.site s on s.id = d.site_id
           where upper(d.code) = upper(%s)""", (device_code,)).fetchone()
    if dev is None:
        raise ReportError("Device not found")
    q = "select t.id::text id from wg.tag t where t.device_id = %s"
    args: list = [dev["id"]]
    if tag_codes:
        q += " and t.code = any(%s)"
        args.append(tag_codes)
    ids = [r["id"] for r in conn.execute(q, args).fetchall()]
    end = end_at or conn.execute("select coalesce(max(ts), now()) t from wg.tag_latest" if mode == "export"
                                 else "select now() t").fetchone()["t"]
    t0 = end - timedelta(hours=hours)
    header, rows, tags = readings_between(conn, ids[:MAX_TAGS], t0, end, interval, agg, include_bad)
    span = f"{int(hours)}h" if hours < 48 else f"{int(hours // 24)}d"
    label = {"raw": "every reading (change-only)", "15min": "15 minutes", "hour": "hourly", "day": "daily"}[interval]
    about = [("Report", f"{dev['site'] or ''} {dev['name']} readings, {_ist(t0)} to {_ist(end)}"),
             ("Scheme", "JC Nagi Reddy RWS Scheme, Tadipatri"), ("Device", f"{dev['code']} · {dev['name']}"),
             ("Site", dev["site"] or ""), ("Period", f"{_ist(t0)} to {_ist(end)} IST"), ("Interval", label),
             ("Calculation", "-" if interval == "raw" else agg),
             ("Bad readings", "included and marked (bad)" if include_bad else "left out (out of range, spike, sample)"),
             ("Tags", ", ".join(t["name"] for t in tags)), ("Generated by", user_name),
             ("Generated at", datetime.now(IST).strftime("%d %b %Y %H:%M IST")),
             ("Source", "WaterGrid 360, from Mirrant field data")]
    name = f"{dev['code']}_{t0.astimezone(IST):%Y%m%d-%H%M}_to_{end.astimezone(IST):%Y%m%d-%H%M}_{interval}.{fmt}"
    if fmt == "csv":
        return to_csv(header, rows), name, "text/csv; charset=utf-8"
    return to_xlsx({"Readings": (header, rows)}, about), name, XLSX
