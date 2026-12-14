from fastapi.testclient import TestClient

from app.api import auth as api
from app.api.deps import get_auth_repo
from app.main import create_app


class Repo:
    def __init__(self, result):
        self.result, self.calls = result, []

    def start_reset(self, login, ip):
        self.calls.append(login)
        return self.result


def client(repo):
    app = create_app()
    app.dependency_overrides[get_auth_repo] = lambda: repo
    return TestClient(app)


def test_not_configured_says_so(monkeypatch):
    monkeypatch.setattr(api.mailer, "configured", lambda: False)
    c = client(Repo(None))
    assert c.get("/api/v1/auth/forgot").json() == {"email_enabled": False}
    assert c.post("/api/v1/auth/forgot", json={"login": "ravi@example.com"}).status_code == 503


def test_same_answer_whether_or_not_the_account_exists(monkeypatch):
    monkeypatch.setattr(api.mailer, "configured", lambda: True)
    sent = []
    monkeypatch.setattr(api.mailer, "send", lambda to, subject, text, html=None: sent.append((to, text)))
    unknown = client(Repo(None)).post("/api/v1/auth/forgot", json={"login": "nobody@example.com"})
    known = client(Repo(("tok" * 10, "ravi@example.com", "Ravi"))).post("/api/v1/auth/forgot", json={"login": "ravi@example.com"})
    assert unknown.status_code == known.status_code == 200
    assert unknown.json() == known.json()
    assert len(sent) == 1 and sent[0][0] == "ravi@example.com" and "/reset-password?token=" + "tok" * 10 in sent[0][1]


def test_bad_token_is_refused():
    class R:
        def reset_password(self, token, new):
            from app.services.auth import AuthError
            raise AuthError("This reset link is invalid or has expired. Ask for a new one.")
    r = client(R()).post("/api/v1/auth/reset", json={"token": "x" * 30, "new_password": "abc12345"})
    assert r.status_code == 400 and "expired" in r.json()["detail"]
