from fastapi.testclient import TestClient

from app.api.deps import get_registry_repo
from app.main import create_app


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
