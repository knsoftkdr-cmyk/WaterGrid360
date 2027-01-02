"""Water quality non-conformance: approved failed result -> incident -> corrective action -> passing retest -> closure.

Corrective actions are the incident's existing work orders; closure is its existing approval by a second person.
"""

RESULTS = {
    "laboratory": "select x.sample_code as code, x.site_id, x.water_type, x.collected_at, s.code as site, s.name as site_name,"
                  " r.parameter, l.name, r.value, r.unit, r.min_value, r.max_value, r.outcome from wg.lab_sample x"
                  " join wg.lab_result r on r.sample_id = x.id join wg.lab_limit l on l.parameter = r.parameter"
                  " join wg.site s on s.id = x.site_id where x.id::text = %s and x.status = 'approved'",
    "field": "select x.test_code as code, x.site_id, x.water_type, x.captured_at as collected_at, s.code as site,"
             " s.name as site_name, r.parameter, l.name, r.value, r.unit, r.min_value, r.max_value, r.outcome"
             " from wg.ftk_test x join wg.ftk_result r on r.test_id = x.id join wg.lab_limit l on l.parameter = r.parameter"
             " join wg.site s on s.id = x.site_id where x.id::text = %s and x.status = 'approved'",
}


def limit_text(low, high, unit: str) -> str:
    parts = [f"min {float(low):g}" if low is not None else "", f"max {float(high):g}" if high is not None else ""]
    return f"{', '.join(p for p in parts if p)} {unit}"


def closure_checks(rows: list[dict], orders: list[dict]) -> list[dict]:
    """rows: parameter, name, passed, collected_at. orders: status, done_at. Each check must be done to close."""
    done = [o["done_at"] for o in orders if o["status"] == "done"]
    fixed_at = max(done) if done else None
    actions = bool(done) and not any(o["status"] == "open" for o in orders)
    checks = [{"label": "Corrective actions completed", "done": actions}]
    for parameter, name in sorted({(r["parameter"], r["name"]) for r in rows}):
        # only a sample taken after the last corrective action shows whether it worked; the newest one decides
        after = sorted((r for r in rows if r["parameter"] == parameter and fixed_at and r["collected_at"] > fixed_at),
                       key=lambda r: r["collected_at"])
        checks.append({"label": f"Approved passing retest for {name}, collected after the corrective action",
                       "done": actions and bool(after) and after[-1]["passed"]})
    return checks


def _rows(conn, incident_id) -> list[dict]:
    return conn.execute(
        "select f.source, f.sample_id::text, f.sample_code, f.site_id, f.water_type, f.parameter, l.name,"
        " f.value::float as value, f.unit, f.min_value::float as min_value, f.max_value::float as max_value, f.kind,"
        " f.passed, f.collected_at, f.approved_by, f.approved_at, s.code as site from wg.wq_failure f"
        " join wg.lab_limit l on l.parameter = f.parameter join wg.site s on s.id = f.site_id"
        " where f.incident_id = %s order by f.collected_at, f.id", (incident_id,)).fetchall()


def _orders(conn, incident_id) -> list[dict]:
    return conn.execute("select status, done_at from wg.work_order where incident_id = %s", (incident_id,)).fetchall()


def summary(conn, incident_id) -> dict | None:
    rows = _rows(conn, incident_id)
    if not rows:
        return None
    checks = closure_checks(rows, _orders(conn, incident_id))
    return {"site": rows[0]["site"], "water_type": rows[0]["water_type"], "checks": checks,
            "eligible": all(c["done"] for c in checks),
            "results": [{k: v for k, v in r.items() if k != "site_id"}
                        | {"limit": limit_text(r["min_value"], r["max_value"], r["unit"])} for r in rows]}


def closure_blockers(conn, incident_id) -> list[str]:
    data = summary(conn, incident_id)
    return [c["label"] for c in data["checks"] if not c["done"]] if data else []


def record(conn, source: str, sample_id: str, actor: str) -> None:
    """Call inside the approval transaction: an approval and its incident are saved together or not at all."""
    results = conn.execute(RESULTS[source], (sample_id,)).fetchall()
    if not results:
        return
    site_id, water = results[0]["site_id"], results[0]["water_type"]
    conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"wq:{site_id}",))  # one incident per open issue
    fresh, touched = [], {}
    for r in results:
        if r["outcome"] not in ("pass", "fail"):
            continue
        open_one = conn.execute(
            "select f.incident_id, f.collected_at from wg.wq_failure f join wg.incident i on i.id = f.incident_id"
            " where i.status <> 'closed' and f.site_id = %s and f.water_type = %s and f.parameter = %s"
            " and f.kind = 'original' order by f.collected_at limit 1", (site_id, water, r["parameter"])).fetchone()
        passed = r["outcome"] == "pass"
        if open_one and r["collected_at"] > open_one["collected_at"]:
            _link(conn, open_one["incident_id"], source, sample_id, r, "retest" if passed else "repeat", actor)
            touched.setdefault(open_one["incident_id"], []).append(r)
        elif not open_one and not passed:
            fresh.append(r)
    if fresh:
        from .incident_repo import IncidentRepo  # incident_repo imports this module

        first = fresh[0]
        names = ", ".join(r["name"] for r in fresh)
        found = "; ".join(f"{r['name']} {float(r['value']):g} {r['unit']} (limit {limit_text(r['min_value'], r['max_value'], r['unit'])})"
                          for r in fresh)
        incident = IncidentRepo(conn).create(
            title=f"Water quality failure: {names} at {first['site_name']}"[:200], category="water_quality",
            severity="critical" if any(r["parameter"] in ("ecoli", "coliform") for r in fresh) else "high",
            actor=actor, site_code=first["site"], description=f"{source.title()} result {first['code']}: {found}")
        for r in fresh:
            _link(conn, incident["id"], source, sample_id, r, "original", actor)
        touched[incident["id"]] = fresh
    for incident_id, linked in touched.items():
        text = f"Approved {source} result {linked[0]['code']}: " + "; ".join(
            f"{r['name']} {float(r['value']):g} {r['unit']} ({r['outcome']})" for r in linked)
        conn.execute("insert into wg.incident_evidence(incident_id, actor, kind, description) values (%s, %s, 'reading', %s)",
                     (incident_id, actor, text))
        conn.execute("insert into wg.incident_event(incident_id, actor, action, note) values (%s, %s, %s, %s)",
                     (incident_id, actor, "test result linked", text))
        conn.execute("insert into wg.audit_log(actor, action, entity, entity_id) values (%s, 'wq.result_linked', 'incident', %s)",
                     (actor, str(incident_id)))


def _link(conn, incident_id, source, sample_id, r, kind, actor) -> None:
    conn.execute(
        "insert into wg.wq_failure(incident_id, source, sample_id, sample_code, site_id, water_type, parameter, value,"
        " unit, min_value, max_value, kind, passed, collected_at, approved_by)"
        " values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict do nothing",
        (incident_id, source, sample_id, r["code"], r["site_id"], r["water_type"], r["parameter"], r["value"], r["unit"],
         r["min_value"], r["max_value"], kind, r["outcome"] == "pass", r["collected_at"], actor))
