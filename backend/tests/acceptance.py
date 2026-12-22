"""Task 95: end-to-end acceptance journey against a RUNNING backend. Reads only: the only writes are its own login/logout.

    python tests/acceptance.py            (API_URL overrides http://127.0.0.1:8000)
No AI calls and no field data changes. The password is asked for and never saved.
"""
import getpass
import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.getenv("API_URL", "http://127.0.0.1:8000")
results = []


def call(path, token=None, body=None, method=None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=None if body is None else json.dumps(body).encode())
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw, status, kind = r.read(), r.status, r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, None
    except OSError as e:
        return 0, str(e)
    return status, json.loads(raw) if raw and "json" in kind else raw


def check(name, ok, note=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (f"  ({note})" if note and not ok else ""))


JOURNEY = {
    "Overview": ["/summary", "/latest", "/analytics/operations", "/usage", "/agents/status", "/agents/briefing"],
    "Sites and devices": ["/sites", "/map/sites", "/devices"],
    "Alerts and incidents": ["/alerts/summary", "/alerts", "/alerts/rules", "/incidents"],
    "Data quality": ["/quality/summary", "/quality/issues", "/quality/rejected", "/quality/completeness",
                     "/imports", "/agents/triage"],
    "AI agents": ["/agents/" + a for a in ("tanks", "water-quality", "treatment", "energy", "distribution",
                                          "leakage", "pressure", "supervisor", "memory")],
    "Reports": ["/reports/catalog", "/reports/library", "/reports", "/analytics/operations.xlsx"],
    "Account and admin": ["/auth/me", "/auth/profile", "/users/directory", "/roles", "/users",
                          "/activity", "/monitoring"],
}

status, health = call("/api/health")
if status == 0:
    sys.exit(f"Backend not reachable at {BASE}: start it first")
check("Health: server and database ok", status == 200 and health.get("status") == "ok", health)
check("No sign-in is refused", call("/api/v1/summary")[0] == 401)

username = input("Username: ")
status, login = call("/api/v1/auth/login", body={"username": username, "password": getpass.getpass("Password: ")})
if status != 200:
    sys.exit(f"Login failed (HTTP {status})")
token = login["token"]
check("Login", True)

for page, paths in JOURNEY.items():
    print(f"\n-- {page}")
    for path in paths:
        status, _ = call("/api/v1" + path, token)
        if status == 403:
            print(f"SKIP {path}  (your role cannot open this)")
        else:
            check(path, status == 200, f"HTTP {status}")

print("\n-- Sign out")
check("Logout", call("/api/v1/auth/logout", token, method="POST")[0] == 204)
check("Old session is refused after logout", call("/api/v1/auth/me", token)[0] == 401)

print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
