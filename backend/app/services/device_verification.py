"""Task 066: submit, review and history of a device verification."""

from psycopg.types.json import Jsonb

from .location_verification import VerificationError


class DeviceVerificationRepo:
    def __init__(self, conn):
        self.conn = conn

    def _audit(self, actor: str, action: str, code: str, detail: dict) -> None:
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail)"
                          " values (%s, %s, 'device', %s, %s)", (actor, action, code, Jsonb(detail)))

    def overview(self, code: str) -> dict | None:
        device = self.conn.execute(
            "select d.id, d.code, d.vendor_device_id, d.name, d.vendor_device_type, s.name as site_name,"
            " coalesce(d.serial_number, (select c.serial_number from wg.meter_certificate c where c.device_id = d.id"
            "   order by c.calibration_date desc limit 1)) as serial_number,"
            " d.asset_condition, d.operational_status, d.verified_by, d.verified_at"
            " from wg.device d join wg.site s on s.id = d.site_id where d.code = %s", (code,)).fetchone()
        if device is None:
            return None
        history = self.conn.execute(
            "select v.id::text, v.serial_number, v.asset_condition, v.operational_status, v.note, v.status,"
            " v.submitted_by, v.submitted_at, v.reviewed_by, v.reviewed_at, v.review_note, v.corrections,"
            " array(select p.id::text from wg.device_verification_photo p where p.verification_id = v.id) as photo_ids"
            " from wg.device_verification v where v.device_id = %s order by v.submitted_at desc",
            (device.pop("id"),)).fetchall()
        return {"asset": device, "status": history[0]["status"] if history else "not_verified", "history": history}

    def submit(self, code: str, actor: str, photos: list[bytes], *, serial_number: str | None,
               asset_condition: str, operational_status: str, note: str | None) -> None:
        with self.conn.transaction():
            device = self.conn.execute("select id from wg.device where code = %s for update", (code,)).fetchone()
            if device is None:
                raise VerificationError(404, f"Device {code} not found")
            last = self.conn.execute(
                "select id, status from wg.device_verification where device_id = %s"
                " order by submitted_at desc limit 1", (device["id"],)).fetchone()
            corrects = last["id"] if last and last["status"] == "rejected" else None
            if not photos and not corrects:
                raise VerificationError(422, "Add at least one photo of the asset")
            new = self.conn.execute(
                "insert into wg.device_verification(device_id, serial_number, asset_condition, operational_status,"
                " note, submitted_by, corrects) values (%s, %s, %s, %s, %s, %s, %s)"
                " on conflict do nothing returning id",
                (device["id"], serial_number, asset_condition, operational_status, note, actor, corrects)).fetchone()
            if new is None:
                raise VerificationError(409, "A submission for this device is already waiting for review")
            for data in photos:
                self.conn.execute("insert into wg.device_verification_photo(verification_id, data) values (%s, %s)",
                                  (new["id"], data))
            if not photos:  # a correction without new photos keeps the earlier evidence
                self.conn.execute(
                    "insert into wg.device_verification_photo(verification_id, data)"
                    " select %s, data from wg.device_verification_photo where verification_id = %s",
                    (new["id"], corrects))
            self._audit(actor, "submit asset verification", code, {
                "verification_id": str(new["id"]), "serial_number": serial_number,
                "asset_condition": asset_condition, "operational_status": operational_status})

    def review(self, verification_id: str, actor: str, approve: bool, reason: str | None,
               corrections: str | None) -> None:
        with self.conn.transaction():
            row = self.conn.execute(
                "select v.*, d.code from wg.device_verification v join wg.device d on d.id = v.device_id"
                " where v.id::text = %s for update of v", (verification_id,)).fetchone()
            if row is None:
                raise VerificationError(404, "Verification not found")
            if row["status"] != "pending":
                raise VerificationError(409, f"Already reviewed by {row['reviewed_by']}")
            if row["submitted_by"].lower() == actor.lower():
                raise VerificationError(403, "Another officer must review your own submission")
            self.conn.execute(
                "update wg.device_verification set status = %s, reviewed_by = %s, reviewed_at = now(),"
                " review_note = %s, corrections = %s where id = %s",
                ("verified" if approve else "rejected", actor, reason, None if approve else corrections, row["id"]))
            if approve:
                self.conn.execute(
                    "update wg.device set serial_number = coalesce(%s, serial_number), asset_condition = %s,"
                    " operational_status = %s, verified_by = %s, verified_at = now() where id = %s",
                    (row["serial_number"], row["asset_condition"], row["operational_status"], actor, row["device_id"]))
            self._audit(actor, "approve asset verification" if approve else "reject asset verification", row["code"],
                        {"verification_id": verification_id, "reason": reason,
                         "corrections": None if approve else corrections})

    def photo(self, photo_id: str) -> bytes | None:
        row = self.conn.execute("select data from wg.device_verification_photo where id::text = %s",
                                (photo_id,)).fetchone()
        return bytes(row["data"]) if row else None
