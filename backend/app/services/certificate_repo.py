from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

COLUMNS = ("c.id, c.device_id, d.code as device_code, c.serial_number, c.certificate_number, c.calibration_date,"
           " c.expiry_date, c.filename, c.size_bytes, c.sha256, c.uploaded_by, c.uploaded_at,"
           " c.expiry_date - (now() at time zone 'Asia/Kolkata')::date as days_left")


class DuplicateCertificate(Exception):
    pass


class CertificateRepo:
    def __init__(self, conn):
        self.conn = conn

    def device_id(self, code: str):
        row = self.conn.execute("select id from wg.device where code = %s", (code,)).fetchone()
        return row["id"] if row else None

    def list(self, device_id) -> list[dict]:
        return self.conn.execute(
            f"select {COLUMNS} from wg.meter_certificate c join wg.device d on d.id = c.device_id"
            " where c.device_id = %s order by c.calibration_date desc, c.uploaded_at desc", (device_id,)).fetchall()

    def add(self, device_id, actor: str, fields: dict) -> dict:
        values = {**fields, "device_id": device_id, "uploaded_by": actor}
        try:
            with self.conn.transaction():
                new = self.conn.execute(
                    f"insert into wg.meter_certificate ({', '.join(values)})"
                    f" values ({', '.join(['%s'] * len(values))}) returning id", list(values.values())).fetchone()
                self.conn.execute(
                    "insert into wg.audit_log(actor, action, entity, entity_id, detail)"
                    " values (%s, 'upload certificate', 'device', %s, %s)",
                    (actor, str(device_id), Jsonb({"certificate_id": str(new["id"]), "sha256": fields["sha256"]})))
        except UniqueViolation as exc:
            raise DuplicateCertificate from exc
        return next(r for r in self.list(device_id) if r["id"] == new["id"])

    def file(self, certificate_id) -> dict | None:
        return self.conn.execute("select filename, data from wg.meter_certificate where id = %s",
                                 (certificate_id,)).fetchone()
