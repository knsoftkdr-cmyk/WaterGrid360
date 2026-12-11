import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.deps import active_user, get_incident_repo
from app.api.incidents import _allow
from app.main import create_app
from app.services.auth import User, hash_password, password_problem, verify_password

PERMS = {
    "viewer": set(),
    "operator": {"incident.create", "incident.work", "quality.acknowledge"},
    "engineer": {"incident.create", "incident.work", "quality.acknowledge", "incident.assign",
                 "incident.approve", "quality.manage"},
}


def user(role: str, name: str = "ravi") -> User:
    return User("id-" + name, name, name.title(), role, role.title(), False, PERMS[role])


def test_password_hash_round_trip():
    h = hash_password("Tadipatri#2026")
    assert h.startswith("scrypt$") and "Tadipatri" not in h
    assert verify_password("Tadipatri#2026", h)
    assert not verify_password("tadipatri#2026", h)
    assert not verify_password("x", "garbage")
    assert hash_password("same-pass1") != hash_password("same-pass1")  # salted


def test_password_rules():
    assert password_problem("short1") is not None
    assert password_problem("onlyletters") is not None
    assert password_problem("12345678") is not None
    assert password_problem("water2026") is None


def test_role_matrix():
    with pytest.raises(HTTPException) as e:
        _allow(user("viewer"), "comment")
    assert e.value.status_code == 403
    with pytest.raises(HTTPException):
        _allow(user("operator"), "approve")
    with pytest.raises(HTTPException):
        _allow(user("operator"), "assign")
    _allow(user("engineer"), "approve")


def test_operator_works_only_on_own_incidents():
    mine, other = {"assigned_to": "Ravi"}, {"assigned_to": "suresh"}
    _allow(user("operator", "ravi"), "start", mine)
    _allow(user("operator", "ravi"), "evidence", mine)
    with pytest.raises(HTTPException, match="assigned"):
        _allow(user("operator", "ravi"), "submit", other)
    _allow(user("operator", "ravi"), "comment", other)  # anyone working may comment
    _allow(user("engineer", "ae"), "start", other)  # engineers can step in


class FakeIncidents:
    def get(self, _id):
        return {"ref": "INC-0001", "status": "pending_approval", "assigned_to": "ravi"}


def test_api_refuses_viewer_and_operator_approval():
    app = create_app()
    app.dependency_overrides[get_incident_repo] = lambda: FakeIncidents()
    c = TestClient(app)
    for role in ("viewer", "operator"):
        app.dependency_overrides[active_user] = lambda r=role: user(r)
        assert c.post("/api/v1/incidents/INC-0001/actions", json={"action": "approve"}).status_code == 403
    app.dependency_overrides[active_user] = lambda: user("viewer")
    assert c.post("/api/v1/incidents", json={"title": "Pump trip", "severity": "high"}).status_code == 403
