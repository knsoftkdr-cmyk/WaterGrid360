"""Shared platform: workflow, rules, forms, master data, lineage, reconciliation, evidence, documents (tasks 1-7, 9, 10).
Database tests need TEST_DATABASE_URL (a disposable database)."""

import base64
import io
import os
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from PIL import Image

from app.services import filescan
from app.services.documents import clean_fields, quote_on_page
from app.services.forms import FormError, check_answers, check_fields
from app.services.lineage import TracingConn
from app.services.master_data import MasterError, check_rows, read_csv
from app.services.matching import compare, read_rows
from app.services.mirrant_csv import parse_file
from app.services.rules import check_change
from app.services.workflow import WorkflowError, blocked, check_definition, find_move

PERMS = {"workflow.review", "workflow.approve"}


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (4, 4), "blue").save(out, "PNG")
    return out.getvalue()


def pdf(*pages: str) -> bytes:
    from fpdf import FPDF
    doc = FPDF()
    for text in pages:
        doc.add_page()
        doc.set_font("Helvetica", size=12)
        if text:
            doc.multi_cell(0, 8, text)
    return bytes(doc.output())


# ---------------------------------------------------------------- rules without a database
def flow(**over):
    d = {"states": [{"code": "sent", "label": "Sent"}, {"code": "done", "label": "Done", "final": True}],
         "transitions": [{"action": "approve", "label": "Approve", "from": ["sent"], "to": "done",
                          "permission": "workflow.approve", "second_person": True}]}
    return {**d, **over}


def test_workflow_definition_checks():
    assert check_definition(flow(), PERMS) == []
    states = flow()["states"]
    assert "never be reached" in " ".join(check_definition(flow(states=states + [{"code": "lost", "label": "Lost", "final": True}]), PERMS))
    move = flow()["transitions"][0]
    assert "known permission" in check_definition(flow(transitions=[{**move, "permission": "root"}]), PERMS)[0]
    assert "second person" in check_definition(flow(transitions=[{**move, "second_person": False}]), PERMS)[0]
    assert check_definition({}, PERMS) and check_definition({"states": ["x"], "transitions": [1]}, PERMS)


def test_sender_cannot_approve():
    item = {"created_by": "ravi", "submitted_by": "sita"}
    move = find_move(flow(), "sent", "approve")
    assert blocked(move, item, "Ravi", lambda p: True) and blocked(move, item, "sita", lambda p: True)
    assert blocked(move, item, "boss", lambda p: False) == "Your role cannot do this"
    assert blocked(move, item, "boss", lambda p: True) is None
    with pytest.raises(WorkflowError):
        find_move(flow(), "done", "approve")


def test_rule_change_checks():
    live = {"enabled": True, "severity": "warning", "params": {"min_hours": 12}}
    assert check_change("quality", live, {"params": {"min_hours": 6}}) == {"params": {"min_hours": 6}}
    for bad in ({"params": {"other": 1}}, {"params": {"min_hours": "6"}}, {"params": {"min_hours": -1}}, {"enabled": "no"},
                {"severity": "huge"}, {"code": "X"}, {"enabled": True}):
        with pytest.raises(WorkflowError):
            check_change("quality", live, bad)


def test_form_checks():
    fields = [{"code": "ph", "label": "pH", "type": "number", "required": True, "min": 0, "max": 14},
              {"code": "ok", "label": "Clean", "type": "yes_no"}, {"code": "pic", "label": "Photo", "type": "photo", "required": True}]
    assert check_fields(fields) == []
    assert check_answers(fields, {"ph": 7.2, "ok": False}, {"pic"}) == {"ph": 7.2, "ok": False}
    for answers, photos in (({"ph": 20}, {"pic"}), ({}, {"pic"}), ({"ph": 7}, set()), ({"ph": True}, {"pic"}), ({"ph": 7, "x": 1}, {"pic"})):
        with pytest.raises(FormError):
            check_answers(fields, answers, photos)
    assert check_fields([{"code": "a", "label": "A", "type": "choice", "options": ["x"]}])
    assert check_fields([{"code": "a", "label": "A", "type": "number", "min": 5, "max": 1}])


def test_one_lgd_code_one_area():
    rows = read_csv("level,code,name,lgd_code,parent_code\nstate,AP,Andhra Pradesh,28,\ndistrict,D1,One,502,AP\ndistrict,D2,Two,502,AP\nvillage,V1,V,,D9\n")
    why = {p["code"]: p["problem"] for p in check_rows(rows, {})}
    assert "already belongs to D1" in why["D2"] and "not found" in why["V1"] and "D1" not in why
    assert "already belongs to OLD" in check_rows(rows[:2], {"OLD": {"level": "district", "lgd_code": "502"}})[0]["problem"]
    with pytest.raises(MasterError):
        read_csv("a,b\n1,2\n")


def test_matching_with_another_source():
    good, bad = read_rows("date,device_code,tag_code,value\n2026-12-01,D,T,100\n2026-12-02,D,T,\"1,050\"\n2026-12-03,D,T,5\n2026-12-03,D,T,6\n1/12/26,D,T,5\n")
    assert len(good) == 3 and len(bad) == 2
    got = compare(good, {("D", "T", date(2026, 12, 1)): 101, ("D", "T", date(2026, 12, 2)): 900}, 2)
    assert got["matched"] == 1 and got["different"][0]["gap"] == -150 and len(got["not_with_us"]) == 1


def test_duplicate_future_and_null_are_separate(tmp_path):
    f = tmp_path / "x.csv"
    f.write_text("Date,Time,Value\n01/12/2026,01:00:00 pm,5\n01/12/2026,01:00:00 pm,5\n01/12/2026,01:00:00 pm,6\n"
                 "01/12/2026,01:00:30 pm,N/A\n01/12/2036,01:00:00 pm,5\n", encoding="utf-8")
    p = parse_file(f, datetime(2026, 12, 2, tzinfo=timezone.utc))
    assert [r[2] for r in p.rejected] == ["NULL_VALUE", "FUTURE_TIMESTAMP"]
    assert (p.duplicates, p.conflicts, len(p.rows)) == (2, 1, 1)
    assert p.rows_read == len(p.rows) + p.duplicates + p.rows_bad
    assert len(parse_file(f).rows) == 2      # without a limit nothing is judged


def test_file_checks(monkeypatch):
    assert filescan.scan(png(), "image/png") == "basic" and filescan.scan(pdf("hello"), "application/pdf") == "basic"
    for data, kind in ((b"\x89PNG not a photo", "image/png"), (png(), "image/jpeg"), (b"%PDF-1.4 /JavaScript (x)", "application/pdf"),
                       (b"%PDF-1.4 /J#61vaScript (x)", "application/pdf"), (b"%PDF-1.4 " + filescan.EICAR, "application/pdf")):
        with pytest.raises(filescan.UnsafeFile):
            filescan.scan(data, kind)
    # a scanner that is set up but not running must stop the upload
    monkeypatch.setattr(filescan, "get_settings", lambda: type("S", (), {"clamav_host": "127.0.0.1", "clamav_port": 1})())
    with pytest.raises(filescan.ScannerDown):
        filescan.scan(png(), "image/png")


def test_quotes_are_checked_against_the_page():
    pages = ["Order No. 45 dated\n 12-11-2026", ""]
    assert quote_on_page("order no. 45  dated 12-11-2026", pages[0]) is True
    assert quote_on_page("Order No. 46", pages[0]) is False and quote_on_page("x", pages[1]) is None
    ai = {"fields": [{"name": "order_number", "value": "45", "page": 1, "quote": "Order No. 45"}, {"name": "salary", "value": "1", "page": 1, "quote": "a"},
                     {"name": "order_date", "value": "x", "page": 9, "quote": "a"}, "junk"]}
    assert [f["name"] for f in clean_fields(ai, "order", pages)] == ["order_number"] and clean_fields(None, "order", pages) == []


def test_trace_records_tags_and_method():
    class C:
        def execute(self, *a, **k):
            return self
    t = TracingConn(C())
    t.execute("select sum(value) v from wg.observation where tag_num = any(%s) and ts >= %s", ([3, 4], 1))
    t.execute("select value from wg.observation where ts > %s and tag_num = %s", ("x", 9))
    assert t.tags == {3: {"sum"}, 4: {"sum"}, 9: {"readings as stored"}} and not t.all_readings
    t.execute("select count(*) from wg.observation where ts > %s", ("x",))
    assert t.all_readings


# ---------------------------------------------------------------- with a database, through the real tenant rules
ALL = ("workflow.start", "workflow.review", "workflow.approve", "workflow.manage", "incident.work", "incident.approve", "incident.assign",
       "incident.create", "forms.manage", "quality.manage", "alerts.manage", "sla.manage", "assets.manage")


@pytest.fixture
def world():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set")
    import psycopg
    from fastapi.testclient import TestClient
    from psycopg.rows import dict_row

    from app.api import deps, platform
    from app.main import create_app
    from app.services.auth import User
    from app.services.incident_repo import IncidentRepo

    tag = uuid.uuid4().hex[:8]
    app = create_app()
    with psycopg.connect(url, row_factory=dict_row, autocommit=True) as admin:
        ids = {}
        for t in ("a", "b"):
            tid = admin.execute("insert into wg.tenant(code, name) values (%s, 'x') returning id", (f"{t}{tag}",)).fetchone()["id"]
            sch = admin.execute("insert into wg.scheme(tenant_id, code, name) values (%s, %s, 'x') returning id", (tid, f"{t}{tag}")).fetchone()["id"]
            site = admin.execute("insert into wg.site(scheme_id, code, name, site_type) values (%s, %s, 'Site', 'sump') returning id", (sch, f"{t}{tag}")).fetchone()["id"]
            dev = admin.execute("insert into wg.device(site_id, code, name) values (%s, %s, 'Dev') returning id", (site, f"{t}{tag}")).fetchone()["id"]
            num = admin.execute("insert into wg.tag(device_id, code, name, quantity, unit, kind) values (%s, 'DAILY_VOLUME', 'Volume', 'volume', 'm3', 'daily_total')"
                                " returning num", (dev,)).fetchone()["num"]
            ids[t] = {"tenant": str(tid), "code": f"{t}{tag}", "num": num}
        for who in ("maker", "boss"):
            admin.execute("insert into wg.app_user(username, full_name, role, password_hash, tenant_id) values (%s, %s, 'admin', 'x', %s)",
                          (f"{who}{tag}", who, ids["a"]["tenant"]))

        def client(who="maker", tenant="a", perms=ALL):
            user = User("00000000-0000-0000-0000-000000000000", f"{who}{tag}", who, "admin", "Admin", False, set(perms))

            def scoped():
                with psycopg.connect(url, row_factory=dict_row) as conn:
                    conn.execute("select set_config('wg.tenant_id', %s, false), set_config('role', 'wg_tenant_app', false)", (ids[tenant]["tenant"],))
                    conn.commit()
                    yield conn

            def incidents():
                for conn in scoped():
                    yield IncidentRepo(conn)

            def as_me():
                app.dependency_overrides[deps.active_user] = app.dependency_overrides[deps.current_user] = lambda: user
                app.dependency_overrides[platform.get_conn] = scoped
                app.dependency_overrides[deps.get_incident_repo] = incidents
                return TestClient(app)

            class Me:
                def __getattr__(self, method):
                    return lambda path, **kw: getattr(as_me(), method)("/api/v1" + path, **kw)
            return Me()

        yield client, ids, admin, app


def ok(r, code=None):
    assert r.status_code == code if code else r.status_code < 300, (r.status_code, r.text)
    return r.json()


def test_dpr_engineer_sends_admin_decides(world):
    client, ids, admin, _ = world
    tag = ids["a"]["code"][1:]
    admin.execute("update wg.app_user set role = 'engineer' where username = %s", (f"maker{tag}",))
    has = lambda role: {r["permission"] for r in admin.execute("select permission from wg.role_permission where role = %s", (role,)).fetchall()}  # noqa: E731
    assert "dpr.send" in has("engineer") and "dpr.approve" not in has("engineer")
    assert "dpr.approve" in has("admin") and "dpr.send" not in has("admin")
    engineer, boss, other = client(perms=has("engineer")), client("boss", perms=has("admin")), client("boss", "b", has("admin"))
    ask = {"title": "Second motor for the pump house", "purpose": "The old motor stops twice a week", "cost": 250000, "site_code": ids["a"]["code"], "filename": "dpr.pdf"}
    head, body = {"content-type": "application/pdf"}, pdf("DPR second motor")
    send = lambda who, content=body, headers=head, **change: who.post("/dprs", params={**ask, **change}, content=content, headers=headers)  # noqa: E731
    assert send(boss).status_code == 403                                        # only an engineer sends
    assert send(engineer, b"").status_code == 422                               # the PDF is needed
    assert send(engineer, png(), {"content-type": "image/png"}).status_code == 409
    assert send(engineer, site_code=ids["b"]["code"]).status_code == 404        # another tenant's site
    assert send(engineer, purpose="short").status_code == 422 and send(engineer, cost=-1).status_code == 422
    assert engineer.post("/workflow/items", json={"template_code": "dpr_approval", "title": "Without a PDF"}).status_code == 409
    item = ok(send(engineer))
    assert item["state_label"] == "Waiting for admin approval" and item["dpr"]["estimated_cost"] == 250000 and item["dpr"]["site_name"] == "Site"
    told = {r["username"] for r in admin.execute("select username from wg.notification where title like %s", (f"{item['ref']} %",)).fetchall()}
    assert f"boss{tag}" in told and f"maker{tag}" not in told
    move = lambda who, action, note=None: who.post(f"/workflow/items/{item['ref']}/move", json={"action": action, "note": note})  # noqa: E731
    assert move(engineer, "approve").status_code == 403
    assert boss.get(f"/dprs/{item['ref']}/file").content == body
    assert other.get(f"/dprs/{item['ref']}/file").status_code == 404 and other.get(f"/workflow/items/{item['ref']}").status_code == 404
    assert item["ref"] in {e["ref"] for e in ok(boss.get("/evidence"))}
    done = ok(move(boss, "approve"))
    assert done["state"] == "approved" and done["final"] and [e["to_state"] for e in done["events"]] == ["submitted", "approved"]
    assert move(boss, "reject", "Too late").status_code == 409
    assert admin.execute("select count(*) n from wg.notification where username = %s and title like %s", (f"maker{tag}", f"{item['ref']} %")).fetchone()["n"] == 1
    item = ok(engineer.post(
        "/dprs", params={"title": "New level sensor", "purpose": "Readings are missing at the tank", "filename": "d.pdf"}, content=body, headers=head))
    assert move(boss, "reject").status_code == 409                              # a reason is needed
    assert ok(move(boss, "reject", "Cost is missing"))["state"] == "rejected"
    import psycopg
    for change in ("update wg.workflow_event set note = 'x'", "update wg.dpr set purpose = 'something else'"):
        with pytest.raises(psycopg.errors.RestrictViolation):
            admin.execute(change)
    assert engineer.post("/workflow/items", json={"template_code": "rule_change", "title": "Sneaky"}).status_code == 409


def test_workflow_template_versions_and_escalation(world):
    client, _, admin, _ = world
    from app.services.workflow import WorkflowRepo
    code = "t" + uuid.uuid4().hex[:8]
    d = flow()
    d["states"][0]["sla_hours"] = 1
    t = ok(client().post("/workflow/templates", json={"code": code, "name": "Test", "entity_type": "test_item", "definition": d}))
    assert client().post(f"/workflow/templates/{t['id']}/activate").status_code == 403
    ok(client("boss").post(f"/workflow/templates/{t['id']}/activate"))
    item = ok(client().post("/workflow/items", json={"template_code": code, "title": "Old version"}))
    t2 = ok(client().post("/workflow/templates", json={"code": code, "name": "Test", "entity_type": "test_item", "definition": flow()}))
    ok(client("boss").post(f"/workflow/templates/{t2['id']}/activate"))
    assert ok(client().get(f"/workflow/items/{item['ref']}"))["template_version"] == 1
    admin.execute("update wg.workflow_instance set due_at = now() - interval '1 minute' where ref = %s", (item["ref"],))
    assert WorkflowRepo(admin).escalate_due() >= 1 and WorkflowRepo(admin).escalate_due() == 0
    told = admin.execute("select username from wg.notification where kind = 'overdue' and title like %s", (f"%{item['ref']}%",)).fetchall()
    assert any(r["username"].startswith("boss") for r in told) and not any(r["username"].startswith("maker") for r in told)


def test_rule_change_needs_a_second_person(world):
    client, _, admin, _ = world
    maker, boss = client(), client("boss")
    old = next(r for r in ok(maker.get("/rules"))["rules"] if r["code"] == "FLATLINE")
    new = old["values"]["params"]["min_hours"] + 1
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    body = {"domain": "quality", "code": "FLATLINE", "changes": {"params": {"min_hours": new}}, "reason": "Tank stays level longer", "effective_from": str(today)}
    change = ok(maker.post("/rules/changes", json=body))
    assert maker.post("/rules/changes", json=body).status_code == 409   # one at a time
    live = lambda: admin.execute("select params from wg.quality_rule where code = 'FLATLINE'").fetchone()["params"]["min_hours"]  # noqa: E731
    assert live() == new - 1
    ok(boss.post(f"/workflow/items/{change['workflow_id']}/move", json={"action": "approve"}))
    assert live() == new
    h = ok(maker.get("/rules/quality/FLATLINE/history"))
    assert h[0]["version"] == old["version"] + 1 and "approved by boss" in h[0]["changed_by"] and h[1]["data"]["params"]["min_hours"] == new - 1
    # a later date waits
    body.update(changes={"params": {"min_hours": new + 5}}, effective_from=str(today + timedelta(days=3)))
    change = ok(maker.post("/rules/changes", json=body))
    ok(boss.post(f"/workflow/items/{change['workflow_id']}/move", json={"action": "approve"}))
    assert live() == new
    from app.services.rules import RuleRepo
    admin.execute("update wg.rule_change set effective_from = current_date - 1 where id = %s", (change["id"],))
    assert RuleRepo(admin).apply_due() == 1 and live() == new + 5


def test_form_with_photo_gps_and_no_double_submission(world):
    client, ids, admin, _ = world
    maker, boss = client(), client("boss")
    form = {"code": "f" + uuid.uuid4().hex[:8], "name": "Source inspection", "asset": "site", "gps_required": True,
            "fields": [{"code": "clean", "label": "Is it clean", "type": "yes_no", "required": True}, {"code": "pic", "label": "Photo", "type": "photo", "required": True}]}
    t = ok(maker.post("/forms", json=form))
    send = {"client_id": str(uuid.uuid4()), "template_id": t["id"], "answers": {"clean": True}, "site_code": ids["a"]["code"], "latitude": 14.9, "longitude": 78.0,
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "photos": [{"field": "pic", "filename": "a.png", "content_type": "image/png", "data": base64.b64encode(png()).decode()}]}
    assert maker.post("/form-submissions", json=send).status_code == 422     # not published
    assert client(perms=("incident.work",)).post(f"/forms/{t['id']}/publish").status_code == 403   # an operator
    ok(maker.post(f"/forms/{t['id']}/publish"))                              # whoever made the form may publish it
    assert maker.post("/form-submissions", json={**send, "latitude": None, "longitude": None}).status_code == 422
    assert maker.post("/form-submissions", json={**send, "site_code": ids["b"]["code"]}).status_code == 422   # another tenant's site
    first, again = ok(maker.post("/form-submissions", json=send)), ok(maker.post("/form-submissions", json=send))
    assert first["ref"] == again["ref"] and len(first["files"]) == 1
    assert maker.get(f"/form-files/{first['files'][0]['id']}").content == png()
    assert client("boss", "b").get(f"/form-files/{first['files'][0]['id']}").status_code == 404
    assert maker.post(f"/workflow/items/{first['workflow_ref']}/move", json={"action": "approve"}).status_code == 403   # not one's own answers
    ok(boss.post(f"/workflow/items/{first['workflow_ref']}/move", json={"action": "approve"}))
    assert ok(maker.get(f"/form-submissions/{first['ref']}"))["state"] == "verified"


def test_other_district_cannot_open_a_file_by_id(world):
    client, ids, admin, _ = world
    maker, other = client(), client("boss", "b")
    for extra in ({"site_code": ids["a"]["code"]}, {}):       # with a site, and without any place
        inc = ok(maker.post("/incidents", json={"title": "Leak", "severity": "low", **extra}))
        up = maker.post(f"/incidents/{inc['ref']}/evidence/file?description=photo&filename=p.png", content=png(), headers={"content-type": "image/png"})
        ev = ok(up)["evidence"][0]["id"]
        assert maker.get(f"/evidence/{ev}/file").content == png()
        assert other.get(f"/evidence/{ev}/file").status_code == 404 and other.get(f"/incidents/{inc['ref']}").status_code == 404
        assert inc["ref"] in {e["ref"] for e in ok(maker.get("/evidence"))} and inc["ref"] not in {e["ref"] for e in ok(other.get("/evidence"))}
    import psycopg
    with pytest.raises(psycopg.errors.RestrictViolation):
        admin.execute("update wg.evidence_file set sha256 = 'x' where evidence_id = %s", (ev,))
    bad = maker.post(f"/incidents/{inc['ref']}/evidence/file?description=photo&filename=p.pdf", content=b"%PDF-1.4 /Launch x", headers={"content-type": "application/pdf"})
    assert bad.status_code == 422


def test_master_data_import(world):
    client, ids, admin, _ = world
    c, k = client(), uuid.uuid4().hex[:6]
    lgd = str(uuid.uuid4().int % 10 ** 9)
    text = f"level,code,name,name_te,lgd_code,parent_code\nstate,S{k},State,,,\nvillage,V{k},Village,గ్రామం,{lgd},S{k}\n"
    head = {"content-type": "text/csv"}
    assert ok(c.post("/master/areas/import", content=text.encode(), headers=head))["saved"] is False
    assert ok(c.post("/master/areas/import?dry_run=false", content=text.encode(), headers=head))["new"] == 2
    assert ok(c.post("/master/areas/import?dry_run=false", content=text.encode(), headers=head))["updated"] == 2
    dup = c.put("/master/areas", json={"level": "village", "code": f"W{k}", "name": "Copy", "lgd_code": lgd, "parent_code": f"S{k}"})
    assert dup.status_code == 422 and "already belongs" in dup.json()["detail"]
    ok(c.put(f"/master/sites/{ids['a']['code']}/area", json={"area_code": f"V{k}"}))
    assert c.put(f"/master/sites/{ids['b']['code']}/area", json={"area_code": f"V{k}"}).status_code == 404
    assert admin.execute("select count(*) n from wg.entity_version where entity = 'admin_area' and data->>'code' = %s", (f"V{k}",)).fetchone()["n"] >= 1


def _readings(admin, ids, tmp_path):
    from app.services.importer import _record_evidence
    d = tmp_path / f"{ids['a']['code']}.csv"
    d.write_text("Date,Value\n01/12/2026,100\n02/12/2026,120\n", encoding="utf-8")
    p = parse_file(d)
    admin.execute("select wg.ensure_observation_partitions('2026-11-01', '2026-12-31')")
    for ts, v in p.rows:
        admin.execute("insert into wg.observation(tag_num, ts, value) values (%s, %s, %s)", (ids["a"]["num"], ts, v))
    admin.execute("insert into wg.import_batch(source, file_name, file_sha256, tag_id, rows_read, rows_loaded, rows_bad, first_ts, last_ts, status, finished_at, evidence_id)"
                  " values ('mirrant_csv', %s, %s, (select id from wg.tag where num = %s), 2, 2, 0, %s, %s, 'done', now(), %s)",
                  (d.name, p.sha256, ids["a"]["num"], p.rows[0][0], p.rows[-1][0], _record_evidence(admin, d, p)))
    return d, p


def test_value_to_source_row_and_matching(world, tmp_path):
    client, ids, admin, _ = world
    c, code = client(), ids["a"]["code"]
    path, parsed = _readings(admin, ids, tmp_path)
    day = ok(c.get(f"/lineage/tag/{code}/DAILY_VOLUME?start=2026-12-01&end=2026-12-02"))
    assert day["summary"]["total"] == 220 and day["files"][0]["file_sha256"] == parsed.sha256
    at = parsed.rows[1][0].isoformat().replace("+00:00", "Z")
    one = ok(c.get(f"/lineage/reading/{code}/DAILY_VOLUME?at={at}"))
    assert one["value"] == 120 and one["files"][0]["source_row"] == {"found": True, "row": 3, "text": "02/12/2026,120"}
    assert client("boss", "b").get(f"/lineage/tag/{code}/DAILY_VOLUME?start=2026-12-01&end=2026-12-02").status_code == 404
    path.write_text("changed", encoding="utf-8")
    assert not ok(c.get(f"/lineage/reading/{code}/DAILY_VOLUME?at={at}"))["files"][0]["source_row"]["found"]
    text = f"date,device_code,tag_code,value\n2026-12-01,{code},DAILY_VOLUME,100\n2026-12-02,{code},DAILY_VOLUME,150\n2026-12-03,{code},DAILY_VOLUME,9\n"
    r = ok(c.post("/reconciliation/match?source=field_register&tolerance_pct=2", content=text.encode()))
    assert r["counts"] == {"rows": 3, "matched": 1, "different": 1, "not_with_us": 1, "unreadable": 0}
    assert ok(c.get(f"/reconciliation/{r['id']}"))["created_by"].startswith("maker")
    assert client("boss", "b").get(f"/reconciliation/{r['id']}").status_code == 404
    assert ok(c.get("/reconciliation"))["balance"]["rows_read"] >= 2


def test_snapshot_is_frozen_and_needs_approval(world, tmp_path):
    client, ids, admin, _ = world
    _readings(admin, ids, tmp_path)
    maker, boss = client(), client("boss")
    s = ok(maker.post("/report-snapshots", json={"report_id": "R001", "start": "2026-12-01", "end": "2026-12-02"}))
    full = ok(maker.get(f"/report-snapshots/{s['ref']}"))
    assert full["intact"] and full["state"] == "draft" and full["result"]["id"] == "R001" and "quality:FLATLINE" in full["lineage"]["rules"]
    assert maker.post(f"/workflow/items/{full['workflow_ref']}/move", json={"action": "approve"}).status_code == 403
    ok(boss.post(f"/workflow/items/{full['workflow_ref']}/move", json={"action": "approve"}))
    assert ok(maker.get(f"/report-snapshots/{s['ref']}"))["state"] == "published"
    import psycopg
    with pytest.raises(psycopg.errors.RestrictViolation):
        admin.execute("update wg.report_snapshot set content = '{}'")
    lin = ok(maker.get("/lineage/report/R001?start=2026-12-01&end=2026-12-02"))
    assert ids["b"]["code"] not in {t["device"] for t in lin["tags"]}


def test_document_values_stay_draft_until_checked(world):
    import json

    from app.api.agents import get_llm
    client, _, _, app = world
    maker = client()
    doc = ok(maker.post("/documents?kind=order&title=Road cutting order&filename=o.pdf", content=pdf("Order No. 45 dated 12-11-2026", "Restore the road by 30-11-2026"),
                        headers={"content-type": "application/pdf"}))
    assert doc["page_count"] == 2 and doc["state"] == "draft"
    answer = {"fields": [{"name": "order_number", "value": "45", "page": 1, "quote": "Order No. 45"},
                         {"name": "action", "value": "Restore the road", "page": 1, "quote": "Restore the road"}]}
    app.dependency_overrides[get_llm] = lambda: (lambda p: {"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]}, "fake")
    got = ok(maker.post(f"/documents/{doc['ref']}/extract"))
    assert {f["name"]: f["quote_found"] for f in got["fields"]} == {"order_number": True, "action": False}   # the second is on page 2
    assert maker.post(f"/documents/{doc['ref']}/extract").status_code == 409
    confirm = lambda: maker.post(f"/workflow/items/{doc['workflow_ref']}/move", json={"action": "confirm"})  # noqa: E731
    assert confirm().status_code == 409
    for f, body in zip(got["fields"], ({"status": "confirmed"}, {"status": "corrected", "final_value": "Restore the road by 30-11-2026"})):
        ok(maker.post(f"/documents/{doc['ref']}/fields/{f['id']}", json=body))
    ok(confirm())
    assert maker.post(f"/documents/{doc['ref']}/fields/{got['fields'][0]['id']}", json={"status": "rejected"}).status_code == 409
    assert client("boss", "b").get(f"/documents/{doc['ref']}/file").status_code == 404


def test_quality_runs_only_when_something_is_new(world, tmp_path):
    client, ids, admin, _ = world
    from app.services.quality import run_if_needed
    _readings(admin, ids, tmp_path)
    admin.execute("update wg.import_batch set rows_duplicate = 3, rows_conflict = 1 where file_name = %s", (f"{ids['a']['code']}.csv",))
    with admin.transaction():
        assert "issues" in run_if_needed(admin)
    with admin.transaction():
        assert run_if_needed(admin) == {"skipped": "nothing new"}
    row = admin.execute("select q.severity from wg.quality_issue q join wg.tag t on t.id = q.tag_id where t.num = %s and rule_code = 'DUPLICATE_ROW'", (ids["a"]["num"],)).fetchone()
    assert row["severity"] == "warning"
