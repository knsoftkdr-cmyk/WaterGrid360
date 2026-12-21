import os

import pytest
from fastapi.testclient import TestClient

from app.api.deps import active_user, get_certificate_repo
from app.main import create_app
from app.services.auth import User

PDF = b"%PDF-1.4\nsample\n%%EOF"
GOOD = {"serial_number": "SN-1", "certificate_number": "C-1", "calibration_date": "2026-01-10",
        "expiry_date": "2027-01-10", "filename": "cert.pdf"}
URL = "/api/v1/devices/{}/certificates"


def client(perms=("assets.manage",), repo=None) -> TestClient:
    app = create_app()
    app.dependency_overrides[active_user] = lambda: User("u", "asha", "Asha", "engineer", "Engineer", False, set(perms))
    app.dependency_overrides[get_certificate_repo] = lambda: repo or FakeRepo()
    return TestClient(app)


class FakeRepo:
    def device_id(self, code):
        return None if code == "NOPE" else "d1"

    def add(self, device_id, actor, fields):
        return {"device_id": device_id, "uploaded_by": actor, "size_bytes": fields["size_bytes"]}

    def file(self, certificate_id):
        return None


def post(c, body=PDF, code="M1", ctype="application/pdf", **over):
    return c.post(URL.format(code), params={**GOOD, **over}, content=body, headers={"Content-Type": ctype})


def test_upload_and_validation():
    c = client()
    assert post(c).json() == {"device_id": "d1", "uploaded_by": "asha", "size_bytes": len(PDF)}
    assert post(c, ctype="image/png").status_code == 415
    assert post(c, filename="cert.exe").status_code == 415
    assert post(c, body=b"not a pdf").status_code == 415
    assert post(c, body=b"").status_code == 422
    assert post(c, body=b"%PDF-" + b"0" * (8 * 1024 * 1024)).status_code == 413
    assert post(c, serial_number="  ").status_code == 422
    assert post(c, expiry_date="2026-01-10").status_code == 422
    assert post(c, calibration_date="2999-01-01", expiry_date="2999-02-01").status_code == 422
    assert post(c, code="NOPE").status_code == 404
    assert c.get("/api/v1/certificates/00000000-0000-0000-0000-000000000000/file").status_code == 404


def test_auth():
    assert post(client(perms=())).status_code == 403
    anonymous = TestClient(create_app())
    assert anonymous.get(URL.format("M1")).status_code == 401
    assert anonymous.get("/api/v1/certificates/00000000-0000-0000-0000-000000000000/file").status_code == 401


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
def test_round_trip_on_postgres():
    import psycopg
    from psycopg.rows import dict_row

    from app.migrate import apply_migrations
    from app.services.certificate_repo import CertificateRepo

    url = os.environ["TEST_DATABASE_URL"]
    apply_migrations(url)
    with psycopg.connect(url, row_factory=dict_row) as conn:
        site = conn.execute("insert into wg.tenant(code,name) values ('t057','t') returning id").fetchone()
        site = conn.execute("insert into wg.scheme(tenant_id,code,name) values (%s,'s','s') returning id", (site["id"],)).fetchone()
        site = conn.execute("insert into wg.site(scheme_id,code,name,site_type) values (%s,'s','s','sump') returning id",
                            (site["id"],)).fetchone()
        conn.execute("insert into wg.device(site_id,code,name) values (%s,'M057','a'), (%s,'M058','b')", (site["id"],) * 2)
        c = client(repo=CertificateRepo(conn))
        row = post(c, code="M057").json()
        assert post(c, code="M057").status_code == 409
        assert [r["id"] for r in c.get(URL.format("M057")).json()] == [row["id"]]
        assert c.get(URL.format("M058")).json() == []
        got = c.get(f"/api/v1/certificates/{row['id']}/file?download=true")
        assert got.content == PDF and got.headers["content-disposition"].startswith("attachment")
        conn.rollback()  # leave the database as it was
