"""Task 066. Needs TEST_DATABASE_URL (shares the Task 061 fixture)."""

from tests.test_location_verification import SITE, _photo, env  # noqa: F401


def test_submit_reject_resubmit_approve(env):  # noqa: F811
    client, conn, _ = env
    code = conn.execute("select d.code from wg.device d join wg.site s on s.id = d.site_id where s.code = %s limit 1",
                        (SITE,)).fetchone()["code"]
    before = conn.execute("select serial_number, asset_condition, operational_status, verified_by, verified_at"
                          " from wg.device where code = %s", (code,)).fetchone()
    field, dtu = client("lv_field"), client("lv_dtu")
    url = f"/api/v1/devices/{code}/verifications"
    body = {"serial_number": "SN-1", "asset_condition": "fair", "operational_status": "working"}
    try:
        assert field.post(url, json=body).status_code == 422  # no photo
        first = field.post(url, json={**body, "photos": [_photo()]}).json()["history"][0]
        assert field.post(url, json={**body, "photos": [_photo()]}).status_code == 409
        review = f"/api/v1/device-verifications/{first['id']}/review"
        assert field.post(review, json={"decision": "approve"}).status_code == 403
        assert dtu.post(review, json={"decision": "reject"}).status_code == 422
        assert dtu.post(review, json={"decision": "reject", "reason": "Blurred"}).status_code == 200
        assert field.get(url).json()["asset"]["verified_at"] is None or before["verified_at"]
        again = field.post(url, json=body).json()["history"][0]
        assert len(again["photo_ids"]) == 1
        assert dtu.post(f"/api/v1/device-verifications/{again['id']}/review",
                        json={"decision": "approve"}).status_code == 200
        done = field.get(url).json()
        assert done["status"] == "verified" and done["asset"]["serial_number"] == "SN-1" and len(done["history"]) == 2
    finally:
        conn.execute("delete from wg.device_verification where submitted_by like 'lv\\_%'")
        conn.execute("update wg.device set serial_number = %s, asset_condition = %s, operational_status = %s,"
                     " verified_by = %s, verified_at = %s where code = %s", (*before.values(), code))
