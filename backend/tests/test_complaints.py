"""WG-033 citizen complaint portal (reference number + mobile number tracking, no one-time codes) and the staff workflow. Database tests need TEST_DATABASE_URL."""
import io
import os
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from PIL import Image

from app.services import complaints as svc_mod
from app.services.complaints import ComplaintError, check_description, check_name, normalize_mobile, reencode_photo

PUB = "/api/v1/public"
MOBILE = "9876543210"


def _jpeg(exif=False, size=(64, 48)):
    img, buf = Image.new("RGB", size, (30, 120, 200)), io.BytesIO()
    if exif:
        meta = Image.Exif()
        meta[0x010F] = "SecretCamera"
        img.save(buf, "JPEG", exif=meta.tobytes())
    else:
        img.save(buf, "JPEG")
    return buf.getvalue()


def test_input_rules():
    assert normalize_mobile("98765 43210") == "+919876543210"
    assert normalize_mobile("+91-9876543210") == "+919876543210"
    assert normalize_mobile("0919876543210") is None and normalize_mobile("1234567890") is None
    assert check_name("  Lakshmi  Devi ", "name") == "Lakshmi Devi"
    assert check_name("రమేష్ కుమార్", "name") == "రమేష్ కుమార్"          # Telugu is accepted
    for bad in ("<script>", "A1", "x"):
        with pytest.raises(ComplaintError):
            check_name(bad, "name")
    assert "tap" in check_description("The tap in our street has no water since morning")
    for bad in ("see http://spam.example now please", "aaaaaaaaaaaaaaaaaaaa", "12345 67890 12345", "short"):
        with pytest.raises(ComplaintError):
            check_description(bad)


def test_photos_lose_metadata_and_fakes_are_refused():
    assert b"SecretCamera" in _jpeg(exif=True)
    clean = reencode_photo(_jpeg(exif=True))
    assert b"SecretCamera" not in clean and not Image.open(io.BytesIO(clean)).getexif()
    for fake in (b"GIF89a....", b"<html>hi</html>", b"%PDF-1.4 ...", _jpeg()[:30]):
        with pytest.raises(ComplaintError):
            reencode_photo(fake)


@pytest.fixture
def env(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set")
    import psycopg
    from psycopg.rows import dict_row

    from app.api import public
    from app.api.deps import active_user, current_user, get_complaint_service, get_sla_repo, public_conn
    from app.config import get_settings
    from app.main import create_app
    from app.migrate import apply_migrations
    from app.services.auth import User
    from app.services.registry_seed import seed_registry
    from app.services.sla import SlaRepo

    monkeypatch.setenv("COMPLAINT_DATA_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("SMS_PROVIDER", "log")
    monkeypatch.setenv("PUBLIC_TENANT", "")
    get_settings.cache_clear()
    monkeypatch.setattr(public, "MIN_FORM_SECONDS", 0)
    sent = []
    monkeypatch.setattr("app.services.sms.send", lambda mobile, text: sent.append((mobile, text)))

    apply_migrations(url)
    with psycopg.connect(url, row_factory=dict_row, autocommit=True) as conn:
        seed_registry(conn)
        conn.execute("truncate wg.complaint cascade")
        conn.execute("truncate wg.public_rate_limit")
        conn.execute("delete from wg.notification")
        for name, role in (("cm_tech", "operator"), ("cm_eng", "engineer"), ("cm_admin", "admin"), ("cm_view", "viewer")):
            conn.execute("insert into wg.app_user(username, full_name, role, password_hash) values (%s, %s, %s, 'x')"
                         " on conflict do nothing", (name, name, role))
        app = create_app()
        app.dependency_overrides[public_conn] = lambda: conn
        app.dependency_overrides[get_complaint_service] = lambda: svc_mod.ComplaintService(conn)
        app.dependency_overrides[get_sla_repo] = lambda: SlaRepo(conn)
        anon = TestClient(app)

        def as_user(name, *permissions):
            user = User("00000000-0000-0000-0000-000000000000", name, name, "test", "Test", False, set(permissions))
            app.dependency_overrides[active_user] = app.dependency_overrides[current_user] = lambda: user
            return TestClient(app)

        yield anon, as_user, conn, sent, app
        # leave nothing behind for the other test files that share this database
        conn.execute("truncate wg.complaint cascade")
        conn.execute("delete from wg.notification where username like 'cm\\_%'")
        conn.execute("delete from wg.app_user where username like 'cm\\_%'")
    get_settings.cache_clear()


_n = iter(range(1, 10**6))


def _submit(client, ip=None, **over):
    ip = ip or f"10.9.{next(_n) // 250}.{next(_n) % 250 + 1}"
    token = client.get(f"{PUB}/form").json()["token"] or "x"
    body = {"name": "Lakshmi Devi", "mobile": MOBILE, "village": "Yerraguntapalli", "category": "no_supply",
            "description": "No water in our street since two days", "consent": True, "language": "en",
            "form_token": token, "website": "", **over}
    return client.post(f"{PUB}/complaints", json=body, headers={"x-forwarded-for": ip})


def _complaint(client):
    r = _submit(client)
    assert r.status_code == 201, r.text
    return r.json()


def test_registration_stores_encrypted_data_and_returns_only_a_reference(env):
    anon, _, conn, sent, _ = env
    r = _submit(anon)
    body = r.json()
    assert r.status_code == 201 and svc_mod.REF_RE.match(body["ref"])
    assert "Lakshmi" not in r.text and MOBILE not in r.text
    row = conn.execute("select * from wg.complaint where ref = %s", (body["ref"],)).fetchone()
    assert "Lakshmi" not in row["name_enc"] and MOBILE not in row["mobile_enc"] and MOBILE not in row["mobile_hash"]
    assert svc_mod.decrypt(row["name_enc"]) == "Lakshmi Devi" and svc_mod.decrypt(row["mobile_enc"]) == "+919876543210"
    assert row["priority"] == "high" and row["status"] == "new" and row["consent_at"]
    assert conn.execute("select count(*) n from wg.complaint_event where complaint_id = %s and public",
                        (row["id"],)).fetchone()["n"] == 1
    assert sent and sent[0][0] == "+919876543210" and body["ref"] in sent[0][1]
    # a second complaint gets a different reference; staff who can assign are told
    assert _complaint(anon)["ref"] != body["ref"]
    assert conn.execute("select count(*) n from wg.notification where kind = 'complaint_new'").fetchone()["n"] >= 2


def test_bad_input_and_spam_are_rejected(env, monkeypatch):
    anon, _, conn, _, _ = env
    count = lambda: conn.execute("select count(*) n from wg.complaint").fetchone()["n"]  # noqa: E731
    assert _submit(anon, consent=False).status_code == 422
    assert _submit(anon, mobile="12345").status_code == 422
    assert _submit(anon, name="<b>x</b>").status_code == 422
    assert _submit(anon, description="visit http://spam.example now").status_code == 422
    assert _submit(anon, latitude=12.5).status_code == 422                       # half a location
    assert _submit(anon, category="made_up").status_code == 422
    assert anon.post(f"{PUB}/complaints", json={"name": "A B"}).status_code == 422
    assert count() == 0
    # the hidden field: looks like success, stores nothing
    assert _submit(anon, website="http://bot.example").status_code == 201 and count() == 0
    # forged and too-fast forms
    assert _submit(anon, form_token="1.abc").status_code == 400
    monkeypatch.setattr("app.api.public.MIN_FORM_SECONDS", 60)
    assert _submit(anon).status_code == 400 and count() == 0


def test_rate_limits(env):
    anon, _, conn, _, _ = env
    # the same mobile number: three a day
    for _ in range(3):
        assert _submit(anon, ip="10.0.1.1").status_code == 201
    blocked = _submit(anon, ip="10.0.1.2")
    assert blocked.status_code == 429 and "Retry-After" in blocked.headers
    # the same address: six attempts an hour, even with different numbers
    for n in range(6):
        assert _submit(anon, ip="10.0.2.1", mobile=f"98000000{n:02d}").status_code == 201
    assert _submit(anon, ip="10.0.2.1", mobile="9800000099").status_code == 429
    assert _submit(anon, ip="10.0.2.9", mobile="9800000098").status_code == 201
    # the counters hold hashes, never addresses or numbers
    keys = [r["key_hash"] for r in conn.execute("select key_hash from wg.public_rate_limit").fetchall()]
    assert keys and all(len(k) == 64 and "10.0" not in k for k in keys)


def test_photos(env):
    anon, as_user, conn, _, _ = env
    c = _complaint(anon)
    url, hdr = f"{PUB}/complaints/{c['ref']}/photos", {"x-upload-token": c["upload_token"]}
    assert anon.post(url, content=_jpeg(exif=True), headers=hdr).status_code == 201
    assert anon.post(url, content=_jpeg(), headers={"x-upload-token": "wrong"}).status_code == 403
    assert anon.post(url, content=b"not an image", headers=hdr).status_code == 422
    assert anon.post(url, content=b"x" * (6 * 1024 * 1024), headers=hdr).status_code == 413
    assert anon.post(url, content=_jpeg(), headers=hdr).status_code == 201
    assert anon.post(url, content=_jpeg(), headers=hdr).status_code == 201
    assert anon.post(url, content=_jpeg(), headers=hdr).status_code == 422            # the fourth
    other = _complaint(anon)
    assert anon.post(url, content=_jpeg(), headers={"x-upload-token": other["upload_token"]}).status_code == 403
    conn.execute("update wg.complaint set upload_until = now() - interval '1 minute' where ref = %s", (other["ref"],))
    assert anon.post(f"{PUB}/complaints/{other['ref']}/photos", content=_jpeg(),
                     headers={"x-upload-token": other["upload_token"]}).status_code == 403
    staff = as_user("cm_tech", "incident.work")
    pid = staff.get(f"/api/v1/complaints/{c['ref']}").json()["photos"][0]["id"]
    got = staff.get(f"/api/v1/complaints/photos/{pid}")
    assert got.headers["content-type"] == "image/jpeg" and b"SecretCamera" not in got.content


def _track(client, ref, mobile=MOBILE, ip="10.0.3.1"):
    return client.post(f"{PUB}/track", json={"ref": ref, "mobile": mobile}, headers={"x-forwarded-for": ip})


def test_tracking_needs_the_reference_and_the_matching_mobile(env):
    anon, _, conn, sent, _ = env
    c = _complaint(anon)
    ok = _track(anon, c["ref"])
    assert ok.status_code == 200
    view = ok.json()
    assert view["ref"] == c["ref"] and view["status"] == "new" and view["events"][0]["code"] == "registered"
    assert not {"assigned_to", "priority", "site_id", "incident_id", "mobile_enc", "name_enc", "mobile_hash", "latitude",
                "id", "tenant_id"} & set(view)
    assert _track(anon, c["ref"].lower(), "+91 98765-43210").status_code == 200     # formatting does not matter
    # a wrong number, an unknown reference and a malformed one all get the same answer
    wrong = _track(anon, c["ref"], "9111111111")
    unknown = _track(anon, "CMP-ZZZZZZZZ")
    bad = _track(anon, "nonsense")
    assert wrong.status_code == unknown.status_code == bad.status_code == 404
    assert wrong.json() == unknown.json() == bad.json()
    # somebody else's number does not open this complaint, and this number does not open theirs
    other = _submit(anon, mobile="9123456780").json()
    assert _track(anon, c["ref"], "9123456780").status_code == 404
    assert _track(anon, other["ref"]).status_code == 404
    assert _track(anon, other["ref"], "9123456780").json()["ref"] == other["ref"]
    # no codes are sent and no code endpoints exist
    assert anon.post(f"{PUB}/track/otp", json={"ref": c["ref"], "mobile": MOBILE}).status_code in (404, 405)
    assert anon.get(f"{PUB}/track/{c['ref']}").status_code in (404, 405)


def test_guessing_is_locked_out(env):
    anon, _, conn, _, _ = env
    c = _complaint(anon)
    # five wrong numbers for one reference, even from different addresses, lock that reference for the hour
    for n in range(5):
        assert _track(anon, c["ref"], f"912345678{n}", ip=f"10.0.4.{n + 1}").status_code == 404
    locked = _track(anon, c["ref"], MOBILE, ip="10.0.4.99")
    assert locked.status_code == 429 and locked.headers["retry-after"] == "3600"
    # one address that keeps missing is stopped too, whichever references it tries
    refs = [_complaint(anon)["ref"] for _ in range(1)]
    for n in range(10):
        assert _track(anon, f"CMP-AAAAAAA{n}", ip="10.0.5.1").status_code == 404
    assert _track(anon, refs[0], MOBILE, ip="10.0.5.1").status_code == 429
    assert _track(anon, refs[0], MOBILE, ip="10.0.5.2").status_code == 200


def test_staff_workflow_and_what_the_citizen_sees(env):
    anon, as_user, conn, sent, app = env
    c = _complaint(anon)
    ref, base = c["ref"], "/api/v1/complaints"
    eng = as_user("cm_eng", "incident.work", "incident.assign", "incident.create")
    listed = eng.get(base).json()
    assert listed[0]["ref"] == ref and listed[0]["mobile_masked"].endswith("3210") and MOBILE not in str(listed)
    assert as_user("cm_view").get(base).status_code == 403          # view-only officials cannot see citizens' details
    # a citizen (no sign-in) reaches no staff or dashboard endpoint at all
    from app.main import create_app
    nobody = TestClient(create_app())
    for path in (base, f"{base}/{ref}", f"{base}/photos/x", "/api/v1/incidents", "/api/v1/sla/items", "/api/v1/summary",
                 "/api/v1/maintenance/schedules", "/api/v1/users", "/api/v1/maintenance/notifications"):
        assert nobody.get(path).status_code == 401, path
    assert nobody.post(f"{base}/{ref}/resolve", json={"note": "closing it myself"}).status_code == 401
    audits = lambda: conn.execute("select count(*) n from wg.audit_log where action = 'viewed contact details'").fetchone()["n"]  # noqa: E731
    before = audits()
    detail = as_user("cm_eng", "incident.work", "incident.assign", "incident.create").get(f"{base}/{ref}").json()
    assert detail["name"] == "Lakshmi Devi" and detail["mobile"] == "+919876543210"
    assert audits() == before + 1

    tech = as_user("cm_tech", "incident.work")
    assert tech.post(f"{base}/{ref}/triage", json={"assigned_to": "cm_tech"}).status_code == 403
    eng = as_user("cm_eng", "incident.work", "incident.assign", "incident.create")
    assert eng.post(f"{base}/{ref}/triage", json={"assigned_to": "nobody"}).status_code == 409
    assert eng.post(f"{base}/{ref}/triage", json={"assigned_to": "cm_view"}).status_code == 409
    done = eng.post(f"{base}/{ref}/triage", json={"assigned_to": "cm_tech", "priority": "critical"}).json()
    assert done["status"] == "assigned" and done["priority"] == "critical"
    assert conn.execute("select count(*) n from wg.notification where username = 'cm_tech' and kind = 'complaint_assigned'"
                        ).fetchone()["n"] == 1

    other = as_user("cm_eng", "incident.work")                         # works, but is not the assignee and cannot assign
    assert other.post(f"{base}/{ref}/notes", json={"text": "hello there"}).status_code == 403
    tech = as_user("cm_tech", "incident.work")
    assert tech.post(f"{base}/{ref}/notes", json={"text": "Neighbour says valve is shut", "public": False}).status_code == 200
    assert tech.post(f"{base}/{ref}/progress", json={"note": "Our team is visiting the site"}).json()["status"] == "in_progress"
    assert tech.post(f"{base}/{ref}/resolve", json={"note": "short"}).status_code == 422
    sent.clear()
    fin = tech.post(f"{base}/{ref}/resolve", json={"note": "Valve reopened; supply restored at 4 pm"}).json()
    assert fin["status"] == "resolved" and sent and ref in sent[0][1]
    assert tech.post(f"{base}/{ref}/resolve", json={"note": "Valve reopened again somehow"}).status_code == 409

    view = _track(anon, ref, ip="10.0.6.2").json()
    texts = " ".join(f"{e['code']} {e['note']}" for e in view["events"])
    assert view["status"] == "resolved" and "supply restored" in texts and "visiting the site" in texts
    assert "valve is shut" not in texts and "cm_tech" not in texts and "critical" not in str(view)
    assert [e["code"] for e in view["events"]] == ["registered", "assigned", "in_progress", "resolved"]
    assert view["resolution_note"] and "assigned_to" not in view


def test_incident_link_and_sla(env):
    anon, as_user, conn, _, _ = env
    from app.services.sla import SlaRepo
    c = _complaint(anon)
    ref, base = c["ref"], "/api/v1/complaints"
    eng = as_user("cm_eng", "incident.work", "incident.assign", "incident.create")
    eng.post(f"{base}/{ref}/triage", json={"assigned_to": "cm_tech", "priority": "critical"})
    assert eng.post(f"{base}/{ref}/incident", json={}).status_code == 409              # no site yet
    site = conn.execute("select code from wg.site order by code limit 1").fetchone()["code"]
    eng.post(f"{base}/{ref}/triage", json={"assigned_to": "cm_tech", "site_code": site})
    made = eng.post(f"{base}/{ref}/incident", json={}).json()
    assert made["incident_ref"].startswith("INC-")
    assert eng.post(f"{base}/{ref}/incident", json={}).status_code == 409
    inc = conn.execute("select description, severity from wg.incident where ref = %s", (made["incident_ref"],)).fetchone()
    assert "Lakshmi" not in inc["description"] and MOBILE not in inc["description"] and inc["severity"] == "critical"
    assert as_user("cm_tech", "incident.work", "incident.assign").post(f"{base}/{ref}/incident", json={}).status_code == 403

    conn.execute("update wg.complaint set created_at = now() - interval '2 days' where ref = %s", (ref,))
    repo = SlaRepo(conn)
    item = next(i for i in repo.open_items(kind="complaint") if i["ref"] == ref)
    assert item["status"] == "breached" and item["deadline_kind"] == "resolution"   # critical: 8 hours
    repo.run()
    repo.run()
    esc = conn.execute("select level, notified from wg.sla_escalation where item_ref = %s order by level", (ref,)).fetchall()
    assert [e["level"] for e in esc] == [1, 2] and esc[0]["notified"] == ["cm_eng"]
    assert conn.execute("select count(*) n from wg.complaint_event where action like 'sla escalated%%'").fetchone()["n"] == 2
    assert conn.execute("select count(*) n from wg.notification where complaint_id is not null and kind = 'escalated'"
                        ).fetchone()["n"] >= 2
    assert repo.summary(7)["by_kind"]["complaint"]["open_late"] >= 1


def test_tenants_and_portal_switch(env, monkeypatch):
    anon, as_user, conn, _, _ = env
    from app.config import get_settings
    c = _complaint(anon)
    own = str(conn.execute("select id from wg.tenant order by created_at limit 1").fetchone()["id"])
    eng = as_user("cm_eng", "incident.work", "incident.assign")
    try:
        conn.execute("set role wg_tenant_app")
        conn.execute("select set_config('wg.tenant_id', %s, false)", (own,))
        assert [r["ref"] for r in eng.get("/api/v1/complaints").json()] == [c["ref"]]
        conn.execute("select set_config('wg.tenant_id', '00000000-0000-0000-0000-000000000009', false)")
        assert eng.get("/api/v1/complaints").json() == []
        assert eng.get(f"/api/v1/complaints/{c['ref']}").status_code == 404
        # staff can change triage fields but not the citizen's own words
        conn.execute("select set_config('wg.tenant_id', %s, false)", (own,))
        with pytest.raises(Exception):
            conn.execute("update wg.complaint set description = 'edited' where ref = %s", (c["ref"],))
    finally:
        conn.execute("reset role")
    # two tenants and no choice made: the portal stays off rather than guess
    conn.execute("insert into wg.tenant(code, name) values ('other-t', 'Other')")
    try:
        assert anon.get(f"{PUB}/form").json()["enabled"] is False and _submit(anon, ip="10.0.6.1").status_code == 503
        monkeypatch.setenv("PUBLIC_TENANT", conn.execute("select code from wg.tenant where id = %s", (own,)).fetchone()["code"])
        get_settings.cache_clear()
        assert anon.get(f"{PUB}/form").json()["enabled"] is True
    finally:
        conn.execute("delete from wg.tenant where code = 'other-t'")
    monkeypatch.setenv("COMPLAINT_DATA_KEY", "")
    get_settings.cache_clear()
    assert anon.get(f"{PUB}/form").json()["enabled"] is False and _submit(anon, ip="10.0.6.2").status_code == 503


def test_personal_data_is_removed_after_the_retention_period(env):
    anon, as_user, conn, _, _ = env
    c = _complaint(anon)
    anon.post(f"{PUB}/complaints/{c['ref']}/photos", content=_jpeg(), headers={"x-upload-token": c["upload_token"]})
    eng = as_user("cm_eng", "incident.work", "incident.assign")
    eng.post(f"/api/v1/complaints/{c['ref']}/triage", json={"assigned_to": "cm_tech"})
    eng.post(f"/api/v1/complaints/{c['ref']}/reject", json={"note": "Duplicate of an earlier complaint"})
    assert svc_mod.housekeeping(conn)["anonymised"] == 0
    conn.execute("update wg.complaint set resolved_at = now() - interval '400 days' where ref = %s", (c["ref"],))
    assert svc_mod.housekeeping(conn)["anonymised"] == 1
    gone = eng.get(f"/api/v1/complaints/{c['ref']}").json()
    assert gone["name"] == "Anonymised" and gone["mobile"] is None and gone["photos"] == []
    assert conn.execute("select mobile_hash, latitude from wg.complaint where ref = %s", (c["ref"],)).fetchone() == {
        "mobile_hash": None, "latitude": None}
    assert eng.get("/api/v1/complaints", params={"status": "rejected"}).json()[0]["mobile_masked"] == "—"


def test_everything_works_without_an_sms_provider(env, monkeypatch, caplog):
    from app.config import get_settings
    anon, as_user, conn, sent, _ = env
    monkeypatch.setenv("SMS_PROVIDER", "")
    get_settings.cache_clear()
    c = _complaint(anon)
    eng = as_user("cm_eng", "incident.work", "incident.assign")
    eng.post(f"/api/v1/complaints/{c['ref']}/triage", json={"assigned_to": "cm_tech"})
    assert eng.post(f"/api/v1/complaints/{c['ref']}/resolve", json={"note": "Supply restored this afternoon"}).status_code == 200
    assert _track(anon, c["ref"], ip="10.0.8.1").json()["status"] == "resolved"
    assert not sent and "Traceback" not in caplog.text and not [r for r in caplog.records if r.levelname == "ERROR"]
