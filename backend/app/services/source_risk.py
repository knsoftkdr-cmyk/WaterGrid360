"""Source Risk Assessment: classification by the approved DSS rule set (no built-in thresholds) and its storage."""

import operator
from datetime import date, timedelta

from psycopg.types.json import Jsonb

FACTORS = {
    "availability_pct": "Lean-season availability as % of requirement",
    "seasonal_drop_pct": "Seasonal drop from normal to lean season (%)",
    "shortage_count": "Shortages in the look-back period",
    "shortage_days": "Shortage days in the look-back period",
    "field_condition": "Verified field condition",
}
CONDITIONS = ("adequate", "reduced", "critical", "dry")
OPS = {"lt": operator.lt, "lte": operator.le, "gt": operator.gt, "gte": operator.ge, "eq": operator.eq}
SYMBOL = {"lt": "<", "lte": "≤", "gt": ">", "gte": "≥", "eq": "is"}
LEVELS = ("high", "medium", "low")


class SourceError(ValueError):
    pass


def check_rules(rules: list[dict]) -> None:
    for r in rules:
        if r["level"] not in LEVELS or r["factor"] not in FACTORS or r["op"] not in OPS:
            raise SourceError("Unknown level, factor or comparison in a rule")
        if r["factor"] == "field_condition":
            if r["op"] != "eq" or r["value"] not in CONDITIONS:
                raise SourceError("A field condition rule must be 'is' adequate, reduced, critical or dry")
        elif r["op"] == "eq" or not isinstance(r["value"], (int, float)):
            raise SourceError("A numeric rule needs <, ≤, > or ≥ and a number")
    if {r["level"] for r in rules} != set(LEVELS):
        raise SourceError("Enter at least one High, one Medium and one Low rule")


def compute_factors(inputs: dict, shortages: list[dict], inspection: dict | None,
                    on: date, lookback_years: int | None) -> dict:
    """None means there is no evidence for that factor; it is never treated as zero."""
    f = dict.fromkeys(FACTORS)
    normal, lean, need = (inputs.get(k) for k in ("normal_availability", "lean_availability", "required_quantity"))
    if lean is not None and need:
        f["availability_pct"] = round(lean / need * 100, 1)
    if lean is not None and normal:
        f["seasonal_drop_pct"] = round((normal - lean) / normal * 100, 1)
    if inputs.get("shortage_history_checked") and lookback_years:
        start = on - timedelta(days=round(lookback_years * 365.25))
        spans = [(max(s["started_on"], start), min(s["ended_on"] or on, on)) for s in shortages]
        spans = sorted((a, b) for a, b in spans if a <= b)
        days, last = 0, None
        for a, b in spans:  # overlapping records must not count a day twice
            a = max(a, last + timedelta(days=1)) if last else a
            if a <= b:
                days, last = days + (b - a).days + 1, b
        f["shortage_count"], f["shortage_days"] = len(spans), days
    if inspection:
        f["field_condition"] = inspection["condition"]
    return f


def classify(rules: list[dict] | None, factors: dict) -> tuple[str, list[str]]:
    """High and Medium apply when ANY of their rules match; Low only when ALL Low rules match."""
    if rules is None:
        return "insufficient", ["No approved DSS risk rule set for this scheme."]
    if factors.get("field_condition") is None:
        return "insufficient", ["No verified field inspection within the validity period of the rules."]

    def text(r):
        return f"{FACTORS[r['factor']]} is {factors[r['factor']]}; rule: {SYMBOL[r['op']]} {r['value']}"

    for level in ("high", "medium"):
        mine = [r for r in rules if r["level"] == level]
        hits = [text(r) for r in mine if factors[r["factor"]] is not None and OPS[r["op"]](factors[r["factor"]], r["value"])]
        if hits:
            return level, hits
        missing = sorted({FACTORS[r["factor"]] for r in mine if factors[r["factor"]] is None})
        if missing:  # a higher risk cannot be ruled out
            return "insufficient", [f"Missing evidence: {m}." for m in missing]
    low = [r for r in rules if r["level"] == "low"]
    missing = sorted({FACTORS[r["factor"]] for r in low if factors[r["factor"]] is None})
    if missing:
        return "insufficient", [f"Missing evidence: {m}." for m in missing]
    if all(OPS[r["op"]](factors[r["factor"]], r["value"]) for r in low):
        return "low", [text(r) for r in low]
    return "insufficient", ["The approved rules do not cover these values (no High, Medium or Low rule applies)."]


_INSPECTION = ("id::text, source_id::text, inspected_on, inspector, condition, observations, filename, status, "
               "recorded_by, decided_by, decided_at")


class SourceRepo:
    def __init__(self, conn):
        self.conn = conn

    def _all(self, sql, args=()):
        return self.conn.execute(sql, args).fetchall()

    def _one(self, sql, args=()):
        return self.conn.execute(sql, args).fetchone()

    def _write(self, actor, action, entity_id, sql, args):
        row = self._one(sql, args)
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id) values (%s,%s,'water_source',%s)",
                          (actor, action, entity_id or row["id"]))
        self.conn.commit()
        return row

    def options(self) -> dict:
        return {"schemes": self._all("select id::text, name from wg.scheme order by name"),
                "sites": self._all("select id::text, name, scheme_id::text from wg.site order by name"),
                "factors": FACTORS, "conditions": CONDITIONS}

    def list_sources(self) -> list[dict]:
        return self._all(
            """select s.id::text, s.name, s.source_type, s.location, s.priority, s.priority_ref,
                      coalesce(a.risk_level, 'insufficient') as risk_level,
                      coalesce(a.reasons, '["Not assessed yet."]'::jsonb) as reasons,
                      a.assessed_on, coalesce(a.status, 'not_assessed') as status,
                      (select count(*) from wg.source_inspection i where i.source_id = s.id and i.status = 'verified') as verified_inspections,
                      (select count(*) from wg.source_shortage h where h.source_id = s.id) as shortages
               from wg.water_source s
               left join lateral (select * from wg.source_assessment x where x.source_id = s.id and x.status <> 'rejected'
                                  order by x.assessed_on desc, x.created_at desc limit 1) a on true
               order by array_position(array['high','medium','insufficient','low'], coalesce(a.risk_level, 'insufficient')), s.name""")

    def source(self, source_id: str) -> dict | None:
        return self._one("select id::text, scheme_id::text, name, source_type, location, priority, priority_ref "
                         "from wg.water_source where id = %s", (source_id,))

    def detail(self, source_id: str) -> dict | None:
        src = self.source(source_id)
        if src is None:
            return None
        return {
            **src,
            "inspections": self._all(f"select {_INSPECTION} from wg.source_inspection where source_id = %s order by inspected_on desc", (source_id,)),
            "shortage_records": self._all("select id::text, started_on, ended_on, details, reference, recorded_by from wg.source_shortage "
                                          "where source_id = %s order by started_on desc", (source_id,)),
            "assessments": self._all("""select a.id::text, a.assessed_on, a.inputs, a.factors, a.evidence, a.reasons, a.risk_level,
                                        a.status, a.assessed_by, a.decided_by, a.decided_at, a.decision_note
                                        from wg.source_assessment a where a.source_id = %s
                                        order by a.assessed_on desc, a.created_at desc""", (source_id,)),
        }

    def add_source(self, actor: str, b: dict) -> dict:
        if not self._one("select 1 from wg.scheme where id = %s", (b["scheme_id"],)):
            raise SourceError("Scheme not found")
        if b.get("site_id") and not self._one("select 1 from wg.site where id = %s and scheme_id = %s", (b["site_id"], b["scheme_id"])):
            raise SourceError("The linked site is not in this scheme")
        if self._one("select 1 from wg.water_source where scheme_id = %s and lower(name) = lower(%s)", (b["scheme_id"], b["name"])):
            raise SourceError("A source with this name already exists")
        return self._write(actor, "source.add", None,
                           "insert into wg.water_source(scheme_id, site_id, name, source_type, location, created_by) "
                           "values (%s,%s,%s,%s,%s,%s) returning id::text",
                           (b["scheme_id"], b.get("site_id"), b["name"], b["source_type"], b["location"], actor))

    def set_priority(self, actor: str, source_id: str, priority: str | None, ref: str | None) -> dict:
        if priority and len(ref or "") < 3:
            raise SourceError("Enter the official order that gives this priority")
        return self._write(actor, "source.priority", source_id,
                           "update wg.water_source set priority = %s, priority_ref = %s where id = %s returning id::text",
                           (priority, ref if priority else None, source_id))

    def add_inspection(self, actor: str, source_id: str, b: dict, file: dict) -> dict:
        return self._write(actor, "source.inspection", source_id,
                           """insert into wg.source_inspection(source_id, inspected_on, inspector, condition, observations,
                              filename, content_type, sha256, data, recorded_by) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                              returning id::text""",
                           (source_id, b["inspected_on"], b["inspector"], b["condition"], b["observations"],
                            file["filename"], file["content_type"], file["sha256"], file["data"], actor))

    def decide_inspection(self, actor: str, inspection_id: str, verified: bool) -> dict:
        row = self._one("select source_id::text, status, recorded_by from wg.source_inspection where id = %s for update", (inspection_id,))
        self._check_decision(row, actor, "recorded_by", "Inspection")
        return self._write(actor, "source.inspection." + ("verify" if verified else "reject"), row["source_id"],
                           "update wg.source_inspection set status = %s, decided_by = %s, decided_at = now() where id = %s returning id::text",
                           ("verified" if verified else "rejected", actor, inspection_id))

    @staticmethod
    def _check_decision(row, actor, author_key, what):
        if row is None:
            raise LookupError(f"{what} not found")
        if row["status"] not in ("pending", "draft"):
            raise SourceError(f"{what} has already been decided")
        if row[author_key] == actor:
            raise SourceError("Another officer must decide this; you cannot approve your own entry")

    def inspection_file(self, inspection_id: str) -> dict | None:
        return self._one("select filename, content_type, data from wg.source_inspection where id = %s union all "
                         "select filename, content_type, data from wg.source_seasonal where id = %s and data is not null",
                         (inspection_id, inspection_id))

    def add_shortage(self, actor: str, source_id: str, b: dict) -> dict:
        return self._write(actor, "source.shortage", source_id,
                           "insert into wg.source_shortage(source_id, started_on, ended_on, details, reference, recorded_by) "
                           "values (%s,%s,%s,%s,%s,%s) returning id::text",
                           (source_id, b["started_on"], b["ended_on"], b["details"], b["reference"], actor))

    def assess(self, actor: str, source_id: str, b: dict) -> dict:
        src = self.source(source_id)
        if src is None:
            raise LookupError("Source not found")
        on = b["assessed_on"]
        rs = self._one("select id::text, title, approval_reference, inspection_valid_days, shortage_lookback_years, rules "
                       "from wg.source_risk_rule_set where scheme_id = %s and status = 'approved'", (src["scheme_id"],))
        inspection = rs and self._one(
            f"select {_INSPECTION} from wg.source_inspection where source_id = %s and status = 'verified' "
            "and inspected_on between %s and %s order by inspected_on desc, created_at desc limit 1",
            (source_id, on - timedelta(days=rs["inspection_valid_days"]), on))
        shortages = self._all("select started_on, ended_on, reference from wg.source_shortage where source_id = %s", (source_id,))
        inputs = {k: v for k, v in b.items() if k != "assessed_on"}
        seasonal = self._seasonal(source_id, inputs, on) if inputs.get("seasonal_year") else None
        factors = compute_factors(inputs, shortages, inspection, on, rs["shortage_lookback_years"] if rs else None)
        level, reasons = classify(rs["rules"] if rs else None, factors)
        evidence = {
            "rule_set": rs and f"{rs['title']} ({rs['approval_reference']})",
            "inspection": inspection and f"{inspection['inspected_on']} by {inspection['inspector']}: {inspection['observations']}",
            "shortages": [f"{s['started_on']} to {s['ended_on'] or 'ongoing'} ({s['reference']})" for s in shortages],
            "availability_reference": inputs.get("availability_reference"),
            "seasonal": seasonal,
        }
        return self._write(actor, "source.assess", source_id,
                           """insert into wg.source_assessment(source_id, rule_set_id, assessed_on, inputs, factors, evidence,
                              reasons, risk_level, assessed_by) values (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                              returning id::text, risk_level, reasons""",
                           (source_id, rs and rs["id"], on, Jsonb(inputs), Jsonb(factors), Jsonb(evidence), Jsonb(reasons), level, actor))

    def _seasonal(self, source_id: str, inputs: dict, on: date) -> str:
        """Fill lean (pre-monsoon) and normal (post-monsoon) availability from verified seasonal records."""
        year = inputs["seasonal_year"]
        rows = {r["season"]: r for r in self._all(
            "select id::text, season, coalesce(official_mld, availability_mld) as mld, coalesce(official_ref, availability_ref) as ref "
            "from wg.source_seasonal where source_id = %s and year = %s and status = 'verified' "
            "and (measured_at at time zone 'Asia/Kolkata')::date <= %s", (source_id, year, on))}
        pre, post = rows.get("pre_monsoon"), rows.get("post_monsoon")
        if not (pre and post):
            raise SourceError("Both pre- and post-monsoon results for that year must be verified first")
        inputs["lean_availability"], inputs["normal_availability"] = pre["mld"], post["mld"]
        inputs["availability_reference"] = f"Verified seasonal results {year}: {pre['ref'] or 'no figure'}; {post['ref'] or 'no figure'}"
        return f"{year}: pre-monsoon {pre['mld']} MLD, post-monsoon {post['mld']} MLD"

    def decide_assessment(self, actor: str, assessment_id: str, approve: bool, note: str | None) -> dict:
        row = self._one("select source_id::text, status, assessed_by from wg.source_assessment where id = %s for update", (assessment_id,))
        self._check_decision(row, actor, "assessed_by", "Assessment")
        if not approve and len(note or "") < 3:
            raise SourceError("Write why the assessment is rejected")
        return self._write(actor, "source.assessment." + ("approve" if approve else "reject"), row["source_id"],
                           "update wg.source_assessment set status = %s, decided_by = %s, decided_at = now(), decision_note = %s "
                           "where id = %s returning id::text",
                           ("approved" if approve else "rejected", actor, note, assessment_id))

    def rule_sets(self) -> list[dict]:
        return self._all("select id::text, scheme_id::text, title, approval_reference, inspection_valid_days, shortage_lookback_years, "
                         "rules, status, created_by, approved_by, approved_at from wg.source_risk_rule_set order by created_at desc")

    def add_rule_set(self, actor: str, b: dict) -> dict:
        check_rules(b["rules"])
        if not self._one("select 1 from wg.scheme where id = %s", (b["scheme_id"],)):
            raise SourceError("Scheme not found")
        return self._write(actor, "source.rules.add", None,
                           """insert into wg.source_risk_rule_set(scheme_id, title, approval_reference, inspection_valid_days,
                              shortage_lookback_years, rules, created_by) values (%s,%s,%s,%s,%s,%s,%s) returning id::text""",
                           (b["scheme_id"], b["title"], b["approval_reference"], b["inspection_valid_days"],
                            b["shortage_lookback_years"], Jsonb(b["rules"]), actor))

    def approve_rule_set(self, actor: str, rule_set_id: str) -> dict:
        row = self._one("select scheme_id, status, created_by from wg.source_risk_rule_set where id = %s for update", (rule_set_id,))
        self._check_decision(row, actor, "created_by", "Rule set")
        self.conn.execute("update wg.source_risk_rule_set set status = 'retired' where scheme_id = %s and status = 'approved'",
                          (row["scheme_id"],))
        return self._write(actor, "source.rules.approve", rule_set_id,
                           "update wg.source_risk_rule_set set status = 'approved', approved_by = %s, approved_at = now() "
                           "where id = %s returning id::text", (actor, rule_set_id))
