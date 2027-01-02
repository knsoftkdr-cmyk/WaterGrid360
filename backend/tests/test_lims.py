"""Task 087. The workflow test needs TEST_DATABASE_URL (it shares the Task 061 fixture)."""

from datetime import datetime, timezone
from uuid import uuid4

from app.services.lims import outcome
from tests.test_location_verification import SITE, env  # noqa: F401


def test_pass_fail_needs_an_approved_limit_and_treated_water():
    assert outcome(7, 6.5, 8.5, True, "treated") == "pass"
    assert outcome(6.4, 6.5, 8.5, True, "treated") == "fail"
    assert outcome(2, None, 1, True, "treated") == "fail"
    assert outcome(2, None, 1, False, "treated") == outcome(2, None, 1, True, "raw") == "not_assessed"


def test_collect_receive_test_reject_retest_approve(env):  # noqa: F811
    client, conn, _ = env
    tech, officer, viewer = client("lv_admin"), client("lv_dtu"), client("lv_view")
    conn.execute("update wg.app_user set role = 'lab_officer' where username = 'lv_dtu'")
    officer = client("lv_dtu")
    lab = "/api/v1/lab"
    sample = {"site": SITE, "water_type": "treated", "collected_at": datetime.now(timezone.utc).isoformat(),
              "seal_number": "S-" + uuid4().hex[:8]}
    results = {"analyst": "A. Analyst", "results": [{"parameter": "ph", "value": 9.1, "method": "Electrometric"}]}
    try:
        assert viewer.post(f"{lab}/samples", json=sample).status_code == 403
        first = tech.post(f"{lab}/samples", json=sample).json()["sample_code"]
        sid = next(s["id"] for s in tech.get(f"{lab}/samples").json() if s["sample_code"] == first)
        assert tech.post(f"{lab}/samples/{sid}/test", json=results).status_code == 409  # not received yet
        ok = {"condition": "good", "seal_intact": True, "seal_number": sample["seal_number"]}
        assert tech.post(f"{lab}/samples/{sid}/receive", json=ok).status_code == 409  # not dispatched
        assert viewer.post(f"{lab}/samples/{sid}/transfer", json={"to_holder": "Driver"}).status_code == 403
        assert tech.post(f"{lab}/samples/{sid}/transfer", json={"to_holder": "Driver"}).status_code == 200
        assert tech.post(f"{lab}/samples/{sid}/receive", json={**ok, "seal_number": "WRONG"}).status_code == 409
        assert tech.post(f"{lab}/samples/{sid}/receive", json=ok).status_code == 200
        assert tech.post(f"{lab}/samples/{sid}/transfer", json={"to_holder": "X"}).status_code == 422
        assert tech.post(f"{lab}/samples/{sid}/test", json=results).status_code == 200
        assert tech.get(f"{lab}/samples/{sid}").json()["results"][0]["outcome"] == "fail"
        assert tech.post(f"{lab}/samples/{sid}/review", json={"decision": "approve"}).status_code == 403  # own entry
        assert officer.post(f"{lab}/samples/{sid}/review", json={"decision": "reject"}).status_code == 422
        assert officer.post(f"{lab}/samples/{sid}/review", json={"decision": "reject", "note": "Repeat"}).status_code == 200

        retest = {**sample, "retest_of": sid, "seal_number": "R-" + uuid4().hex[:8]}
        second = tech.post(f"{lab}/samples", json=retest).json()["sample_code"]
        assert second != first and tech.post(f"{lab}/samples", json={**retest, "seal_number": "R2-" + uuid4().hex[:6]}).status_code == 409
        rid = next(s["id"] for s in tech.get(f"{lab}/samples").json() if s["sample_code"] == second)
        tech.post(f"{lab}/samples/{rid}/transfer", json={"to_holder": "Driver"})
        tech.post(f"{lab}/samples/{rid}/receive", json={**ok, "seal_number": retest["seal_number"]})
        tech.post(f"{lab}/samples/{rid}/test", json=results)
        assert second not in {r["sample_code"] for r in tech.get(f"{lab}/results/approved").json()}
        assert officer.post(f"{lab}/samples/{rid}/review", json={"decision": "approve"}).status_code == 200
        assert second in {r["sample_code"] for r in tech.get(f"{lab}/results/approved").json()}
        assert [h["event"] for h in tech.get(f"{lab}/samples/{rid}").json()["history"]] == [
            "collected", "dispatched", "received", "tested", "approved"]

        # damaged on arrival: rejected with a reason, then a linked replacement
        bad = {**sample, "seal_number": "D-" + uuid4().hex[:8]}
        code = tech.post(f"{lab}/samples", json=bad).json()["sample_code"]
        bid = next(x["id"] for x in tech.get(f"{lab}/samples").json() if x["sample_code"] == code)
        assert tech.post(f"{lab}/samples", json=bad).status_code == 409  # seal already used
        tech.post(f"{lab}/samples/{bid}/transfer", json={"to_holder": "Driver"})
        no = {"condition": "damaged", "reason": "Bottle cracked"}
        assert tech.post(f"{lab}/samples/{bid}/reject-receipt", json=no).status_code == 200
        assert tech.post(f"{lab}/samples/{bid}/test", json=results).status_code == 409
        again = {**sample, "retest_of": bid, "seal_number": "N-" + uuid4().hex[:8]}
        assert tech.post(f"{lab}/samples", json=again).status_code == 201
    finally:
        conn.execute("delete from wg.lab_sample where collected_by like 'lv\\_%' and retest_of is not null")
        conn.execute("delete from wg.lab_sample where collected_by like 'lv\\_%'")
