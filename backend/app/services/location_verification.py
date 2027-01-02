"""Task 061, geotagging: GPS captures of a site, their review, and the history."""

import hashlib
from datetime import datetime

from psycopg.types.json import Jsonb

from .registry_repo import RegistryRepo

MAX_PHOTOS = 3


class VerificationError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


_COLUMNS = (
    "v.id::text, v.client_id::text, s.code as site_code, v.lat, v.lon, v.accuracy_m, v.captured_at, v.received_at,"
    " v.submitted_by, v.note, v.status, v.reviewed_by, v.reviewed_at, v.review_note,"
    " v.replaced_lat, v.replaced_lon, v.replaced_source,"
    " array(select p.id::text from wg.location_photo p where p.verification_id = v.id order by p.id) as photo_ids")
_FROM = " from wg.location_verification v join wg.site s on s.id = v.site_id"


class LocationRepo:
    def __init__(self, conn):
        self.conn = conn

    def _audit(self, actor: str, action: str, code: str, detail: dict) -> None:
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail)"
                          " values (%s, %s, 'site', %s, %s)", (actor, action, code, Jsonb(detail)))

    def get(self, verification_id: str) -> dict | None:
        return self.conn.execute(f"select {_COLUMNS}{_FROM} where v.id::text = %s", (verification_id,)).fetchone()

    def overview(self, code: str) -> dict | None:
        site = self.conn.execute(
            "select id, code, name, extensions.st_y(location::extensions.geometry) as lat,"
            " extensions.st_x(location::extensions.geometry) as lon, location_source,"
            " wg.location_status(id) as status from wg.site where code = %s", (code,)).fetchone()
        if site is None:
            return None
        site["history"] = self.conn.execute(
            f"select {_COLUMNS}{_FROM} where v.site_id = %s order by v.received_at desc", (site.pop("id"),)).fetchall()
        return site

    def submit(self, code: str, actor: str, *, client_id: str, lat: float, lon: float, accuracy_m: float,
               captured_at: datetime, note: str | None, photos: list[bytes]) -> tuple[dict, bool]:
        """Returns (record, created). The same client_id sent again returns the first record unchanged."""
        with self.conn.transaction():
            site = self.conn.execute("select id from wg.site where code = %s", (code,)).fetchone()
            if site is None:
                raise VerificationError(404, f"Site {code} not found")
            new = self.conn.execute(
                "insert into wg.location_verification(client_id, site_id, lat, lon, accuracy_m, captured_at,"
                " submitted_by, note) values (%s, %s, %s, %s, %s, %s, %s, %s)"
                " on conflict (client_id) do nothing returning id::text",
                (client_id, site["id"], lat, lon, accuracy_m, captured_at, actor, note)).fetchone()
            if new is None:
                old = self.conn.execute(f"select {_COLUMNS}{_FROM} where v.client_id = %s", (client_id,)).fetchone()
                if old is None or old["site_code"] != code or old["submitted_by"].lower() != actor.lower():
                    raise VerificationError(409, "This capture ID is already used by another record")
                return old, False
            for data in photos:
                self.conn.execute(
                    "insert into wg.location_photo(verification_id, size_bytes, sha256, data) values (%s, %s, %s, %s)"
                    " on conflict (verification_id, sha256) do nothing",
                    (new["id"], len(data), hashlib.sha256(data).hexdigest(), data))
            self._audit(actor, "submit location", code, {"verification_id": new["id"], "lat": lat, "lon": lon,
                                                         "accuracy_m": accuracy_m})
        return self.get(new["id"]), True

    def review(self, verification_id: str, actor: str, approve: bool, note: str | None) -> dict:
        with self.conn.transaction():
            row = self.conn.execute(
                f"select {_COLUMNS}{_FROM} where v.id::text = %s for update of v", (verification_id,)).fetchone()
            if row is None:
                raise VerificationError(404, "Verification not found")
            if row["status"] != "pending":
                raise VerificationError(409, f"This location has already been reviewed by {row['reviewed_by']}")
            if row["submitted_by"].lower() == actor.lower():
                raise VerificationError(403, "Another officer must review a location that you captured")
            before = {"lat": None, "lon": None, "location_source": None}
            if approve:
                before = self.conn.execute(
                    "select extensions.st_y(location::extensions.geometry) as lat,"
                    " extensions.st_x(location::extensions.geometry) as lon, location_source"
                    " from wg.site where code = %s for update", (row["site_code"],)).fetchone()
                # the one place a verified position reaches the asset registry (also writes the audit entry)
                RegistryRepo(self.conn).set_location(
                    row["site_code"], row["lat"], row["lon"], "surveyed",
                    f"GPS captured by {row['submitted_by']} (±{row['accuracy_m']:.0f} m), verified by {actor}", actor)
            status = "verified" if approve else "rejected"
            self.conn.execute(
                "update wg.location_verification set status = %s, reviewed_by = %s, reviewed_at = now(),"
                " review_note = %s, replaced_lat = %s, replaced_lon = %s, replaced_source = %s where id::text = %s",
                (status, actor, note, before["lat"], before["lon"], before["location_source"], verification_id))
            self._audit(actor, "approve location" if approve else "reject location", row["site_code"],
                        {"verification_id": verification_id, "note": note})
        return self.get(verification_id)

    def photo(self, photo_id: str) -> bytes | None:
        row = self.conn.execute("select data from wg.location_photo where id::text = %s", (photo_id,)).fetchone()
        return bytes(row["data"]) if row else None
