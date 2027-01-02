"""Seasonal assessments: scheduling, sensor or manual readings, review, and pre/post-monsoon comparison."""

from datetime import date, datetime, timedelta, timezone

from .source_risk import SourceError, SourceRepo

IST = timezone(timedelta(hours=5, minutes=30))
SYSTEM = "WaterGrid (automatic)"  # has spaces and brackets, so it is never a sign-in name
BAD_BITS = 1 | 8 | 64  # out of range, spike, sample data (as in analytics)
TANK_SITES = ("glbr", "glsr", "sump")
_COLS = ("id::text, season, year, window_start, window_end, due_date, status, data_source, level, level_unit, level_basis, "
         "measured_at, availability_mld, availability_ref, observations, filename, official_level, official_mld, official_ref, "
         "decision_note, submitted_by, decided_by, tag_id::text")


def today() -> date:
    return datetime.now(IST).date()


def state(row: dict, on: date) -> str:
    if row["status"] == "verified":
        return "completed"
    if on < row["window_start"]:
        return "upcoming"
    return "overdue" if on > row["due_date"] else "pending"


def final(row: dict, recorded: str, official: str):
    """The reconciled value: the official register figure when one was entered, else the recorded one."""
    return row[official] if row[official] is not None else row[recorded]


def compare(rows: list[dict]) -> list[dict]:
    done = {(r["year"], r["season"]): r for r in rows if r["status"] == "verified"}
    out = []
    for year in sorted({y for y, _ in done}, reverse=True):
        pre, post = done.get((year, "pre_monsoon")), done.get((year, "post_monsoon"))
        if not (pre and post):
            continue
        a, b = final(pre, "availability_mld", "official_mld"), final(post, "availability_mld", "official_mld")
        c = {"year": year, "pre_mld": a, "post_mld": b, "change_mld": None, "change_pct": None, "level_change": None}
        if a is not None and b is not None:
            c["change_mld"] = round(b - a, 3)
            c["change_pct"] = round((b - a) / a * 100, 1) if a else None
        x, y = final(pre, "level", "official_level"), final(post, "level", "official_level")
        same = all(pre[k] == post[k] for k in ("data_source", "tag_id", "level_basis", "level_unit"))
        c.update(pre_level=x, post_level=y, pre_unit=pre["level_unit"], post_unit=post["level_unit"],
                 level_basis=post["level_basis"])  # level_change stays None unless the two are comparable
        if x is None or y is None:
            c["level_note"] = "Water level missing for one season"
        elif not same:
            c["level_note"] = "Levels not comparable: different sensor, method or unit"
        else:
            diff = round(y - x, 3)
            c["level_change"] = diff
            more = diff > 0 if pre["level_basis"] == "height" else diff < 0
            c["level_note"] = "No change" if diff == 0 else f"{'More' if more else 'Less'} water after monsoon ({diff:+g} {pre['level_unit']})"
        out.append(c)
    return out


class SeasonalRepo(SourceRepo):
    def _source(self, source_id: str) -> dict:
        row = self._one("select scheme_id::text, site_id::text, source_type from wg.water_source where id = %s", (source_id,))
        if row is None:
            raise LookupError("Source not found")
        return row

    def eligible_sensors(self, source_id: str) -> list[dict]:
        """Level sensors at the source's linked site or at an intake. Tank sites only for a summer storage tank's own site."""
        src = self._source(source_id)
        return self._all(
            """select t.id::text, s.name || ' / ' || d.name || ' / ' || t.name as label, t.unit
               from wg.tag t join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id
               where t.quantity = 'level' and t.unit is not null and s.scheme_id = %s
                 and (s.site_type = 'intake' and s.id is distinct from %s::uuid
                      or s.id = %s::uuid and (not s.site_type = any(%s) or %s = 'summer_storage_tank'))
                 and not exists (select 1 from wg.source_level_sensor m where m.tag_id = t.id and m.source_id <> %s)
               order by label""",
            (src["scheme_id"], src["site_id"], src["site_id"], list(TANK_SITES), src["source_type"], source_id))

    def mapping(self, source_id: str) -> dict | None:
        return self._one(
            """select m.tag_id::text, m.basis, m.note, m.mapped_by, t.num, t.unit, s.name || ' / ' || d.name || ' / ' || t.name as label
               from wg.source_level_sensor m join wg.tag t on t.id = m.tag_id join wg.device d on d.id = t.device_id
               join wg.site s on s.id = d.site_id where m.source_id = %s""", (source_id,))

    def map_sensor(self, actor: str, source_id: str, b: dict) -> dict:
        if b["tag_id"] not in {s["id"] for s in self.eligible_sensors(source_id)}:
            raise SourceError("This sensor cannot be used for this source")
        return self._write(actor, "source.sensor.map", source_id,
                           """insert into wg.source_level_sensor(source_id, tag_id, basis, note, mapped_by) values (%s,%s,%s,%s,%s)
                              on conflict (source_id) do update set tag_id = excluded.tag_id, basis = excluded.basis,
                              note = excluded.note, mapped_by = excluded.mapped_by, mapped_at = now() returning source_id::text as id""",
                           (source_id, b["tag_id"], b["basis"], b["note"], actor))

    def reading(self, mapping: dict | None, start: date, end: date) -> dict | None:
        """The latest reliable reading of the mapped sensor inside the window; None when there is none."""
        if not mapping:
            return None
        return self._one(
            "select value, ts from wg.observation where tag_num = %s and ts >= %s and ts < %s and value is not null "
            "and quality & %s = 0 order by ts desc limit 1",
            (mapping["num"], datetime.combine(start, datetime.min.time(), IST),
             datetime.combine(end + timedelta(days=1), datetime.min.time(), IST), BAD_BITS))

    def _sensor_reading(self, row: dict) -> tuple[dict | None, dict | None]:
        """A reviewer's rejection of a sensor submission marks that sensor unreliable for this assessment."""
        if row["status"] == "rejected" and row["data_source"] == "sensor":
            return None, None
        m = self.mapping(row["source_id"])
        return m, self.reading(m, row["window_start"], row["window_end"])

    def overview(self, source_id: str) -> dict:
        self._source(source_id)
        rows = self._all(f"select {_COLS}, source_id::text from wg.source_seasonal where source_id = %s "
                         "order by year desc, window_start desc", (source_id,))
        now = today()
        for r in rows:
            r["state"] = state(r, now)
            r["sensor_reading"] = None
            if r["status"] in ("scheduled", "rejected"):
                m, found = self._sensor_reading(r)
                if found:
                    r["sensor_reading"] = {**found, "unit": m["unit"], "label": m["label"]}
        mapped = self.mapping(source_id)
        return {"assessments": rows, "comparisons": compare(rows), "sensor": mapped, "eligible_sensors": self.eligible_sensors(source_id)}

    def schedule(self, actor: str, source_id: str, b: dict) -> dict:
        self._source(source_id)
        year = b["window_start"].year
        if self._one("select 1 from wg.source_seasonal where source_id = %s and season = %s and year = %s", (source_id, b["season"], year)):
            raise SourceError("This season is already scheduled for that year")
        return self._write(actor, "source.seasonal.schedule", source_id,
                           "insert into wg.source_seasonal(source_id, season, year, window_start, window_end, due_date, scheduled_by) "
                           "values (%s,%s,%s,%s,%s,%s,%s) returning id::text",
                           (source_id, b["season"], year, b["window_start"], b["window_end"], b["due_date"], actor))

    def submit(self, actor: str, seasonal_id: str, b: dict, file: dict | None) -> dict:
        row = self._one("select source_id::text, status, data_source, window_start, window_end from wg.source_seasonal "
                        "where id = %s for update", (seasonal_id,))
        if row is None:
            raise LookupError("Seasonal assessment not found")
        if row["status"] not in ("scheduled", "rejected"):
            raise SourceError("Readings are already submitted or verified")
        mapped, found = self._sensor_reading(row)
        if found:
            if b["level"] is not None:
                raise SourceError("A reliable sensor reading exists, so the level cannot be typed in")
            level, unit, basis, at, tag, how = found["value"], mapped["unit"], mapped["basis"], found["ts"], mapped["tag_id"], "sensor"
        else:
            on = b["measured_on"]
            if on is None or not row["window_start"] <= on <= min(row["window_end"], today()):
                raise SourceError("Give a measurement date inside the assessment window, not in the future")
            if b["level"] is None and b["availability_mld"] is None:
                raise SourceError("Enter the water level or the water availability")
            if b["level"] is not None and not (b["level_unit"] and b["level_basis"]):
                raise SourceError("Give the unit and type of the water level")
            if file is None:
                raise SourceError("A manual reading needs a photo or PDF as evidence")
            level, at, tag, how = b["level"], datetime.combine(on, datetime.min.time(), IST), None, "manual"
            unit, basis = (b["level_unit"], b["level_basis"]) if level is not None else (None, None)
        if b["availability_mld"] is not None and len(b["availability_ref"] or "") < 3:
            raise SourceError("Give the record the availability figure comes from")
        f = file or {}
        return self._write(actor, "source.seasonal.submit", row["source_id"],
                           """update wg.source_seasonal set status = 'submitted', data_source = %s, tag_id = %s, level = %s,
                              level_unit = %s, level_basis = %s, measured_at = %s, availability_mld = %s, availability_ref = %s,
                              observations = %s, filename = %s, content_type = %s, sha256 = %s, data = %s, submitted_by = %s,
                              decided_by = null, decided_at = null, decision_note = null where id = %s returning id::text""",
                           (how, tag, level, unit, basis, at, b["availability_mld"], b["availability_ref"], b["observations"],
                            f.get("filename"), f.get("content_type"), f.get("sha256"), f.get("data"), actor, seasonal_id))

    def decide(self, actor: str, seasonal_id: str, b: dict) -> dict:
        row = self._one("select source_id::text, status, submitted_by, level, availability_mld from wg.source_seasonal "
                        "where id = %s for update", (seasonal_id,))
        if row is None:
            raise LookupError("Seasonal assessment not found")
        if row["status"] != "submitted":
            raise SourceError("There are no readings waiting for review")
        if row["submitted_by"] == actor:
            raise SourceError("Another officer must review this; you cannot approve your own entry")
        note, ok = b["note"] or "", b["approve"]
        official = (b["official_level"], b["official_mld"]) if ok else (None, None)
        # a system-recorded reading has no typed availability, so adding the register figure is not a "difference"
        differs = any(o is not None and o != row[k] and not (row[k] is None and row["submitted_by"] == SYSTEM) for o, k in zip(official, ("level", "availability_mld")))
        if any(o is not None for o in official) and len(b["official_ref"] or "") < 3:
            raise SourceError("Give the official record reference")
        if (differs or not ok) and len(note) < 3:
            raise SourceError("Write a note explaining the difference or the rejection")
        return self._write(actor, "source.seasonal." + ("verify" if ok else "reject"), row["source_id"],
                           "update wg.source_seasonal set status = %s, official_level = %s, official_mld = %s, official_ref = %s, "
                           "decision_note = %s, decided_by = %s, decided_at = now() where id = %s returning id::text",
                           ("verified" if ok else "rejected", *official, b["official_ref"] if ok else None, note or None,
                            actor, seasonal_id))
