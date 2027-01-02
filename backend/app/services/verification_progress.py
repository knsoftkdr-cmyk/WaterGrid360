"""Task 067: verification counters, computed from the verification history. Read-only; nothing is stored.

Sites, devices and pipeline kilometres are three separate totals and are never added together.
"""

from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
STATES = ("verified", "pending", "rejected", "untagged")


def asset_counts(ids: list, records: list[dict], end: datetime, month_start: datetime) -> dict:
    """records: asset_id, submitted_at, reviewed_at, status. The newest submission before `end` decides."""
    history: dict = {}
    for r in sorted(records, key=lambda r: r["submitted_at"]):
        if r["submitted_at"] < end:
            history.setdefault(r["asset_id"], []).append(r)
    counts = dict.fromkeys(STATES, 0)
    new = 0
    for asset in ids:
        rows = history.get(asset)
        if not rows:
            counts["untagged"] += 1
            continue
        new += rows[0]["submitted_at"] >= month_start
        last = rows[-1]
        reviewed = last["reviewed_at"] is not None and last["reviewed_at"] < end
        counts[last["status"] if reviewed else "pending"] += 1
    total = len(ids)
    return {"total": total, "new": new, **counts,
            "percent": round(100 * counts["verified"] / total, 1) if total else None}


def pipeline_counts(rows: list[dict], end: datetime) -> dict:
    """rows: scheme_id, code, status, length_m, created_at, reviewed_at. One row per pipeline code counts."""
    # Retiring overwrites the earlier review, so a date before a retirement cannot be rebuilt.
    reliable = not any(r["status"] == "retired" and r["created_at"] < end and r["reviewed_at"] >= end for r in rows)
    chosen: dict = {}
    # a live (pending or verified) record wins over an old rejected one with the same code
    for r in sorted(rows, key=lambda r: (r["status"] != "rejected", r["created_at"])):
        if r["status"] != "retired" and r["created_at"] < end:
            chosen[(r["scheme_id"], r["code"])] = r
    km = dict.fromkeys(("verified", "pending", "rejected"), 0.0)
    for r in chosen.values():
        reviewed = r["reviewed_at"] is not None and r["reviewed_at"] < end
        km[r["status"] if reviewed else "pending"] += (r["length_m"] or 0) / 1000
    total = sum(km.values())
    return {"total_km": round(total, 2), **{f"{k}_km": round(v, 2) for k, v in km.items()}, "reliable": reliable,
            "percent": round(100 * km["verified"] / total, 1) if reliable and total else None}


class VerificationProgressRepo:
    def __init__(self, conn):
        self.conn = conn

    def _all(self, sql: str, *params) -> list[dict]:
        return self.conn.execute(sql, params or None).fetchall()

    def progress(self, cutoff: date | None) -> dict:
        today = datetime.now(IST).date()
        day = cutoff or today
        end = datetime.combine(day + timedelta(days=1), time(), IST)
        month_start = datetime.combine(day.replace(day=1), time(), IST)
        out = {"cutoff": day.isoformat()}
        for key, table, records in (
            ("sites", "wg.site", "select site_id as asset_id, received_at as submitted_at, reviewed_at, status"
                                 " from wg.location_verification"),
            ("devices", "wg.device", "select device_id as asset_id, submitted_at, reviewed_at, status"
                                     " from wg.device_verification"),
        ):
            # merged records are duplicates of another one and are never counted
            ids = [r["id"] for r in self._all(
                f"select id from {table} where merged_into is null and created_at < %s", end)]
            out[key] = asset_counts(ids, self._all(records), end, month_start)
        if day == today:
            # as on the site page: a position edited by hand after approval is no longer verified
            stale = self.conn.execute(
                "select count(*) as n from wg.site s where s.merged_into is null"
                " and wg.location_status(s.id) = 'not_verified'"
                " and exists (select 1 from wg.location_verification v where v.site_id = s.id)").fetchone()["n"]
            sites = out["sites"]
            sites["verified"] -= stale
            sites["untagged"] += stale
            sites["percent"] = round(100 * sites["verified"] / sites["total"], 1) if sites["total"] else None
        out["pipelines"] = pipeline_counts(self._all(
            "select scheme_id, code, status, length_m, created_at, reviewed_at from wg.network_feature"
            " where kind = 'pipeline'"), end)
        return out
