from fastapi.testclient import TestClient

from app.api.deps import active_user, get_registry_repo
from app.main import create_app as _create_app
from app.services.auth import User

VIEWER = User("u1", "viewer1", "Viewer One", "viewer", "Official (view only)")


def create_app():
    app = _create_app()
    app.dependency_overrides[active_user] = lambda: VIEWER
    return app


class FakeRepo:
    def summary(self):
        return {"sites": 26, "devices": 30, "tags": 400, "stale_devices": 2, "open_quality_issues": 0}

    def list_sites(self):
        return [{"code": "PH-YADIKI", "name": "Yadiki Pump House", "site_type": "pump_house"}]

    def get_site(self, code):
        return {"code": code, "devices": []} if code == "PH-YADIKI" else None

    def list_tags(self, code):
        return [{"code": "SUMP_LEVEL", "unit": "m"}]


def client() -> TestClient:
    app = create_app()
    app.dependency_overrides[get_registry_repo] = lambda: FakeRepo()
    return TestClient(app)


def test_health_reports_missing_database(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        body = TestClient(create_app()).get("/api/health").json()
    finally:
        get_settings.cache_clear()
    assert body["status"] == "degraded"
    assert body["database"]["ok"] is False


def test_registry_endpoints():
    c = client()
    assert c.get("/api/v1/summary").json()["devices"] == 30
    assert c.get("/api/v1/sites").json()[0]["code"] == "PH-YADIKI"
    assert c.get("/api/v1/sites/PH-YADIKI").status_code == 200
    assert c.get("/api/v1/sites/NOPE").status_code == 404
    assert c.get("/api/v1/devices/DEV-MA263FM_H2/tags").json()[0]["unit"] == "m"


class FakeTelemetry:
    def latest(self):
        return [{"site_code": "GLBR-BALAPPAKONA", "tag_code": "LEVEL", "value": 0.7}]

    def data_end(self, mode):
        return "2026-12-09T11:14:00Z" if mode == "export" else "now"

    def series(self, device_code, tag_code, hours, end=None):
        assert end == "2026-12-09T11:14:00Z"  # export mode anchors the window to the last reading
        if tag_code != "LEVEL":
            return None
        return {"tag": {"code": "LEVEL"}, "start": None, "end": None, "bucket_seconds": None, "points": [{"t": "x", "v": hours}]}


def test_telemetry_endpoints():
    from app.api.deps import get_telemetry_repo

    app = create_app()
    app.dependency_overrides[get_telemetry_repo] = lambda: FakeTelemetry()
    c = TestClient(app)
    assert c.get("/api/v1/latest").json()[0]["value"] == 0.7
    assert c.get("/api/v1/devices/DEV-MA263FM_S1/tags/LEVEL/series?hours=6").json()["points"][0]["v"] == 6
    assert c.get("/api/v1/devices/DEV-MA263FM_S1/tags/NOPE/series").status_code == 404
    assert c.get("/api/v1/devices/DEV-MA263FM_S1/tags/LEVEL/series?hours=0").status_code == 422


def test_device_endpoints():
    class Repo(FakeRepo):
        def list_devices(self):
            return [{"code": "DEV-MA263FM_H2"}]

        def get_device(self, code):
            return {"code": code} if code == "DEV-MA263FM_H2" else None

    app = create_app()
    app.dependency_overrides[get_registry_repo] = lambda: Repo()
    c = TestClient(app)
    assert c.get("/api/v1/devices").json()[0]["code"] == "DEV-MA263FM_H2"
    assert c.get("/api/v1/devices/DEV-MA263FM_H2").status_code == 200
    assert c.get("/api/v1/devices/NOPE").status_code == 404


def test_data_needs_sign_in():
    c = TestClient(_create_app())
    r = c.get("/api/v1/summary")
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
