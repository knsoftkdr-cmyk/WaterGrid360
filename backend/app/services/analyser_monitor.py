"""Task 086: validity, calibration and limit status of pH, turbidity and residual chlorine analysers.

Limits and ranges are the ones already configured (IS 10500 limits used by the agent and reports, tag ranges,
quality_rule parameters). Quality bit 8 marks a suspicious reading, which every calculation already leaves out."""

from datetime import datetime, timedelta, timezone

from .agent_tools import BAD_BITS, QUALITY_LIMITS, QUALITY_PLAUSIBLE, RAW_ANALYSERS
from .lims import approved_results
from .quality import Q_RATE_SPIKE, QualityEngine

QUANTITIES = list(QUALITY_LIMITS)


def classify(quantity: str, value, bits: int, age_minutes, max_silence: float, rng, calibration: str, raw: bool):
    """(validity, limit). A limit verdict is only given for a reliable reading; otherwise it needs verification."""
    lo, hi = QUALITY_PLAUSIBLE[quantity]
    lo = rng[0] if rng[0] is not None else lo
    hi = rng[1] if rng[1] is not None else hi
    if value is None:
        return "no_data", "insufficient"
    if bits & (1 | 64) or not lo <= value <= hi:
        validity = "invalid"
    elif bits & Q_RATE_SPIKE:
        validity = "suspect"
    elif age_minutes > max_silence:
        validity = "stale"
    else:
        validity = "valid"
    low, high = QUALITY_LIMITS[quantity]
    outside = not raw and ((low is not None and value < low) or value > high)
    if validity == "valid" and calibration == "approved":
        limit = "raw" if raw else "violation" if outside else "within"
    elif outside and validity != "invalid":
        limit = "needs_verification"
    else:
        limit = "insufficient"
    return validity, limit


def flag_suspicious(engine: QualityEngine, days: int = 7) -> None:
    """Mark sudden jumps and stuck analyser values and register them in Data Quality. Confirmed readings are kept."""
    conn = engine.conn
    since = (engine.as_of - timedelta(days=days)) if engine.as_of else None
    if since is None:
        return
    keep = "not exists (select 1 from wg.reading_confirmation c where c.tag_num = o.tag_num and c.ts = o.ts)"
    spike, flat = engine.rules.get("RATE_SPIKE"), engine.rules.get("FLATLINE")
    found = []
    if spike:  # needs the analyser's configured range; without one there is no approved size of jump
        found.append(("RATE_SPIKE", conn.execute(
            f"""with x as (select o.tag_num, o.ts, o.value, lag(o.value) over (partition by o.tag_num order by o.ts) pv
                    from wg.observation o join wg.tag t on t.num = o.tag_num
                    where t.quantity = any(%s) and o.ts >= %s and o.quality & 65 = 0),
                 bad as (select o.tag_num, o.ts from x o join wg.tag t on t.num = o.tag_num
                    where abs(o.value - o.pv) > %s * (t.range_max - t.range_min) and {keep})
                update wg.observation u set quality = u.quality | {Q_RATE_SPIKE} from bad
                where u.tag_num = bad.tag_num and u.ts = bad.ts returning u.tag_num, u.ts""",
            (QUANTITIES, since, spike["params"].get("fraction_of_span", 0.5))).fetchall()))
    if flat:
        found.append(("FLATLINE", conn.execute(
            f"""with x as (select o.tag_num, o.ts, o.value, lag(o.value) over (partition by o.tag_num order by o.ts) pv
                    from wg.observation o join wg.tag t on t.num = o.tag_num
                    where t.quantity = any(%s) and o.ts >= %s and o.quality & 65 = 0),
                 g as (select *, sum(case when pv is distinct from value then 1 else 0 end)
                    over (partition by tag_num order by ts) grp from x),
                 runs as (select tag_num, grp from g group by 1, 2 having max(ts) - min(ts) >= make_interval(hours => %s)),
                 bad as (select o.tag_num, o.ts from g o join runs using (tag_num, grp) where {keep})
                update wg.observation u set quality = u.quality | {Q_RATE_SPIKE} from bad
                where u.tag_num = bad.tag_num and u.ts = bad.ts returning u.tag_num, u.ts""",
            (QUANTITIES, since, flat["params"].get("min_hours", 12))).fetchall()))
    for rule, rows in found:
        for num in {r["tag_num"] for r in rows}:
            times = [r["ts"] for r in rows if r["tag_num"] == num]
            tag = conn.execute("select id from wg.tag where num = %s", (num,)).fetchone()["id"]
            engine._issue(rule, f"{rule}|{tag}", min(times), max(times),
                          {"readings_to_verify": len(times), "note": "Excluded from compliance until verified"}, tag_id=tag)


def run(conn) -> None:
    """Called after a live import, so sensor issues appear in Data Quality without manual work."""
    engine = QualityEngine(conn)
    if engine.as_of is None:
        return
    with conn.transaction():
        engine.out_of_range()
        flag_suspicious(engine)
        engine.comm_loss()
        engine.calibration()
        conn.execute("update wg.tag_latest tl set quality = o.quality from wg.tag t, wg.observation o "
                     "where t.id = tl.tag_id and o.tag_num = t.num and o.ts = tl.ts")


def status(conn, site: str | None = None, device: str | None = None, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    rule = conn.execute("select params from wg.quality_rule where code = 'COMM_LOSS'").fetchone()
    silence = float((rule["params"] if rule else {}).get("max_silence_minutes", 60))
    rows = conn.execute(
        """select t.num, t.name as tag, t.quantity, t.unit, t.range_min, t.range_max, d.code as device,
                  d.vendor_device_id as vendor, s.code as site, l.value, l.ts, l.quality,
                  c.state as cal_state, c.valid_from, coalesce(c.valid_to, c.valid_from + d.calibration_interval_days) as until
           from wg.tag t join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id
           left join wg.tag_latest l on l.tag_id = t.id
           left join lateral (select state, valid_from, valid_to from wg.calibration c where c.device_id = d.id
                and c.state <> 'superseded' and c.valid_from <= current_date
                order by c.valid_from desc limit 1) c on true
           where t.quantity = any(%s) and (%s::text is null or s.code = %s) and (%s::text is null or d.code = %s)
           order by d.code, t.name""", (QUANTITIES, site, site, device, device)).fetchall()
    lab: dict = {}  # newest approved laboratory result of treated water per site and parameter (Task 087)
    if rows:
        for x in approved_results(conn, site or rows[0]["site"]):
            if x["water_type"] == "treated":
                lab.setdefault((x["site"], x["parameter"]), {k: x[k] for k in ("value", "collected_at", "outcome", "sample_code")})
    out = []
    for r in rows:
        state, until = r["cal_state"], r["until"]
        calibration = ("failed" if state in ("failed", "revoked")
                       else "expired" if until and until <= now.date()
                       else "approved" if state == "approved" else "not_approved")
        value = None if r["value"] is None else float(r["value"])
        age = None if r["ts"] is None else (now - r["ts"]).total_seconds() / 60
        raw = r["vendor"] in RAW_ANALYSERS
        validity, limit = classify(r["quantity"], value, r["quality"] or 0, age or 0, silence,
                                   (r["range_min"], r["range_max"]), calibration, raw)
        out.append({"num": r["num"], "tag": r["tag"], "device": r["device"], "site": r["site"], "unit": r["unit"],
                    "value": value, "at": r["ts"], "water": "raw" if raw else "treated", "validity": validity,
                    "calibration": calibration, "limit": limit,
                    "to_verify": bool((r["quality"] or 0) & Q_RATE_SPIKE),
                    "lab": None if raw else lab.get((r["site"], r["quantity"]))})
    return out


def confirm(conn, actor: str, num: int, ts: datetime, note: str) -> bool:
    """An officer confirms a flagged reading is genuine; it then counts again."""
    row = conn.execute(f"update wg.observation o set quality = o.quality & ~{Q_RATE_SPIKE} from wg.tag t "
                       "where t.num = o.tag_num and t.quantity = any(%s) and o.tag_num = %s and o.ts = %s "
                       f"and o.quality & {Q_RATE_SPIKE} <> 0 returning o.quality, t.id", (QUANTITIES, num, ts)).fetchone()
    if not row:
        return False
    conn.execute("insert into wg.reading_confirmation(tag_num, ts, confirmed_by, note) values (%s,%s,%s,%s) "
                 "on conflict do nothing", (num, ts, actor, note))
    conn.execute("update wg.tag_latest set quality = %s where tag_id = %s and ts = %s", (row["quality"], row["id"], ts))
    conn.execute("insert into wg.audit_log(actor, action, entity, entity_id) values (%s, 'reading.confirm', 'tag', %s)",
                 (actor, str(row["id"])))
    return True
