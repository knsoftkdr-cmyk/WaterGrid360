"""Citizen complaints (WG-033): the public submission and tracking flow, and the staff workflow behind it.

Personal data: name and mobile number are encrypted (Fernet); the mobile number is also kept as a keyed hash so a
tracking request can be matched without decrypting anything.
"""
import hashlib
import hmac
import io
import logging
import re
import secrets
import unicodedata
import warnings
from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet, MultiFernet
from PIL import Image, ImageOps, UnidentifiedImageError
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from ..config import get_settings
from . import sms
from .maintenance import IST

log = logging.getLogger("watergrid.complaints")
Image.MAX_IMAGE_PIXELS = 40_000_000

# category -> (default priority, incident category, label)
CATEGORIES = {
    "no_supply": ("high", "supply", "No water supply"),
    "low_pressure": ("medium", "supply", "Low pressure"),
    "water_quality": ("high", "water_quality", "Dirty or smelly water"),
    "leakage": ("medium", "supply", "Pipe or valve leakage"),
    "pipe_damage": ("high", "equipment", "Broken pipeline or tap"),
    "overflow": ("medium", "supply", "Tank overflow"),
    "other": ("low", "other", "Other"),
}
MAX_PHOTOS = 3
MAX_PHOTO_BYTES = 5 * 1024 * 1024
UPLOAD_MINUTES = 30
REF_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"   # no 0/O/1/I/L: easy to read out over the phone
REF_RE = re.compile(r"^CMP-[A-Z0-9]{8}$")
MOBILE_RE = re.compile(r"^(?:\+?91|0)?([6-9]\d{9})$")
STATUS_WORDS = {"new": "Received", "assigned": "Assigned", "in_progress": "In progress", "resolved": "Resolved",
                "rejected": "Not accepted"}


class ComplaintError(ValueError):
    pass


class NotConfigured(RuntimeError):
    pass


# ----------------------------------------------------------------------------------------------- keys and hashing
def _keys() -> list[str]:
    keys = [k.strip() for k in get_settings().complaint_data_key.split(",") if k.strip()]
    if not keys:
        raise NotConfigured("COMPLAINT_DATA_KEY is not set")
    return keys


def encrypt(text: str) -> str:
    return MultiFernet([Fernet(k) for k in _keys()]).encrypt(text.encode()).decode()


def decrypt(token: str) -> str:
    return MultiFernet([Fernet(k) for k in _keys()]).decrypt(token.encode()).decode()


def hash_secret() -> bytes:
    """Stable across key rotation (new keys go first, so the last key stays the same)."""
    return hashlib.sha256(b"watergrid-complaint-hash|" + _keys()[-1].encode()).digest()


def digest(purpose: str, value: str) -> str:
    return hmac.new(hash_secret(), f"{purpose}|{value}".encode(), hashlib.sha256).hexdigest()


def same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def portal_ready(conn) -> bool:
    try:
        _keys()
        encrypt("x")
    except Exception:  # missing or malformed key
        return False
    return public_tenant_id(conn) is not None


def public_tenant_id(conn):
    code = get_settings().public_tenant.strip()
    rows = conn.execute("select id from wg.tenant where code = %s" if code else "select id from wg.tenant",
                        (code,) if code else ()).fetchall()
    return rows[0]["id"] if len(rows) == 1 else None


# ----------------------------------------------------------------------------------------------- input rules
def normalize_mobile(raw: str | None) -> str | None:
    m = MOBILE_RE.match(re.sub(r"[\s\-()]", "", raw or ""))
    return f"+91{m.group(1)}" if m else None


def _tidy(text: str, multiline: bool = False) -> str:
    text = "".join(c for c in text if c in "\n\t " or not unicodedata.category(c).startswith("C"))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text) if multiline else text.replace("\n", " ")
    return text.strip()


def _letters(text: str) -> int:
    return sum(unicodedata.category(c).startswith("L") for c in text)


def check_name(raw: str, what: str, lo: int = 2, hi: int = 80, digits: bool = False) -> str:
    text = _tidy(raw)
    if not lo <= len(text) <= hi or _letters(text) < 2:
        raise ComplaintError(f"Enter a valid {what}")
    if not all(c.isalpha() or unicodedata.category(c).startswith("M") or c in " .'-," or (digits and c.isdigit())
               for c in text):
        raise ComplaintError(f"The {what} can contain only letters" + (" and numbers" if digits else ""))
    return text


def check_description(raw: str) -> str:
    text = _tidy(raw, multiline=True)
    if not 10 <= len(text) <= 1500:
        raise ComplaintError("Describe the problem in 10 to 1500 characters")
    if re.search(r"https?://|www\.", text, re.I) or re.search(r"(.)\1{14,}", text) or _letters(text) < 5:
        raise ComplaintError("Please describe the problem in words, without links")
    return text


def reencode_photo(raw: bytes) -> bytes:
    """Only real photos get through. Re-saving as JPEG removes location and camera data and anything hidden in the file."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            probe = Image.open(io.BytesIO(raw))
            if probe.format not in ("JPEG", "PNG", "WEBP"):
                raise ComplaintError("Upload a JPG, PNG or WebP photo")
            probe.verify()
            img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
            img.thumbnail((1600, 1600))
            out = io.BytesIO()
            img.save(out, "JPEG", quality=82, optimize=True)
    except ComplaintError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError, Warning) as exc:
        raise ComplaintError("That file is not a usable photo") from exc
    return out.getvalue()


def _fmt_ist(dt: datetime) -> str:
    return dt.astimezone(IST).strftime("%d %b %Y, %H:%M")


def staff_mobile(mobile: str) -> str:
    return sms.mask(mobile)


# ----------------------------------------------------------------------------------------------- messages
def _text(lang: str, key: str, **kw) -> str:
    url = get_settings().app_url.rstrip("/")
    en = {
        "registered": "WaterGrid 360: complaint {ref} registered. Track it at {url}/complaint/track",
        "resolved": "WaterGrid 360: complaint {ref} has been resolved. Details: {url}/complaint/track",
        "rejected": "WaterGrid 360: a decision was made on complaint {ref}. Details: {url}/complaint/track",
    }
    te = {
        "registered": "WaterGrid 360: మీ ఫిర్యాదు {ref} నమోదైంది. ట్రాక్ చేయండి: {url}/complaint/track",
        "resolved": "WaterGrid 360: మీ ఫిర్యాదు {ref} పరిష్కరించబడింది. వివరాలు: {url}/complaint/track",
        "rejected": "WaterGrid 360: మీ ఫిర్యాదు {ref} పై నిర్ణయం తీసుకోబడింది. వివరాలు: {url}/complaint/track",
    }
    return (te if lang == "te" else en)[key].format(url=url, **kw)


def try_sms(mobile: str, text: str) -> None:
    """Best effort: a failed text never blocks a complaint. Without an SMS provider nothing is sent."""
    if not sms.configured():
        return
    try:
        sms.send(mobile, text)
    except Exception:  # provider down or not set up
        log.exception("SMS to %s failed", sms.mask(mobile))


# ----------------------------------------------------------------------------------------------- the service
class ComplaintService:
    def __init__(self, conn):
        self.conn = conn

    def _audit(self, actor: str, action: str, entity_id, detail: dict) -> None:
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail)"
                          " values (%s, %s, 'complaint', %s, %s)", (actor, action, str(entity_id), Jsonb(detail)))

    def _event(self, cid, actor, action, frm=None, to=None, note=None, public=False) -> None:
        self.conn.execute(
            "insert into wg.complaint_event(complaint_id, actor, action, from_status, to_status, note, public)"
            " values (%s, %s, %s, %s, %s, %s, %s)", (cid, actor, action, frm, to, note, public))

    def _tell(self, usernames: list[str], kind: str, title: str, cid, key: str) -> None:
        for name in usernames:
            self.conn.execute(
                "insert into wg.notification(username, kind, title, complaint_id, dedupe_key)"
                " select u.username, %s, %s, %s, %s from wg.app_user u where lower(u.username) = lower(%s) and u.active"
                " on conflict (username, dedupe_key) do nothing", (kind, title, cid, key, name))

    # ----- public side
    def create(self, *, name: str, mobile: str, village: str, category: str, description: str, latitude, longitude,
               language: str, tenant_id) -> tuple[str, str]:
        """Stores one complaint; returns (reference, one-use photo upload token)."""
        token = secrets.token_urlsafe(24)
        for _ in range(6):
            ref = "CMP-" + "".join(secrets.choice(REF_ALPHABET) for _ in range(8))
            try:
                with self.conn.transaction():
                    row = self.conn.execute(
                        "insert into wg.complaint(ref, tenant_id, name_enc, mobile_enc, mobile_hash, village, category,"
                        " description, latitude, longitude, language, consent_at, priority, upload_token_hash, upload_until)"
                        " values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,now(),%s,%s, now() + make_interval(mins => %s))"
                        " returning id",
                        (ref, tenant_id, encrypt(name), encrypt(mobile), digest("mobile", mobile), village, category,
                         description, latitude, longitude, language, CATEGORIES[category][0], digest("upload", token),
                         UPLOAD_MINUTES)).fetchone()
                    self._event(row["id"], "citizen", "registered", None, "new", None, True)
                    self.conn.execute(
                        "insert into wg.notification(username, kind, title, complaint_id, dedupe_key)"
                        " select u.username, 'complaint_new', %s, %s, %s from wg.app_user u"
                        " join wg.role_permission p on p.role = u.role and p.permission = 'incident.assign'"
                        " where u.active and (u.tenant_id is null or u.tenant_id = %s) on conflict do nothing",
                        (f"New complaint {ref}: {CATEGORIES[category][2]}, {village}", row["id"],
                         f"complaint_new:{row['id']}", tenant_id))
                return ref, token
            except UniqueViolation:
                continue
        raise ComplaintError("Could not create a reference number. Please try again")

    def add_photo(self, ref: str, token: str, raw: bytes) -> int:
        c = self.conn.execute(
            "select id, upload_token_hash, upload_until, status, (select count(*) from wg.complaint_photo p"
            " where p.complaint_id = c.id) as photos from wg.complaint c where ref = %s for update", (ref,)).fetchone()
        ok = bool(c and c["upload_token_hash"] and same(c["upload_token_hash"], digest("upload", token))
                  and c["upload_until"] > datetime.now(timezone.utc))
        if not ok:
            raise PermissionError("This upload link is not valid or has expired")
        if c["photos"] >= MAX_PHOTOS:
            raise ComplaintError(f"You can attach up to {MAX_PHOTOS} photos")
        data = reencode_photo(raw)
        self.conn.execute("insert into wg.complaint_photo(complaint_id, content_type, size_bytes, sha256, data)"
                          " values (%s, 'image/jpeg', %s, %s, %s)",
                          (c["id"], len(data), hashlib.sha256(data).hexdigest(), data))
        return c["photos"] + 1

    def track(self, ref: str, mobile: str | None) -> dict | None:
        """What the citizen may see, when the reference and the mobile number both match; otherwise None."""
        c = self.match(ref, mobile)
        return self.public_view(c["id"]) if c else None

    def match(self, ref: str, mobile: str | None) -> dict | None:
        """The complaint with this reference and mobile number, or None. The same work is done either way."""
        wanted = digest("mobile", mobile or "")
        c = self.conn.execute("select id, ref, mobile_enc, mobile_hash, language from wg.complaint where ref = %s",
                              (ref,)).fetchone() if REF_RE.match(ref or "") else None
        stored = (c or {}).get("mobile_hash") or digest("mobile", "none")
        return c if c and mobile and same(stored, wanted) else None

    def public_view(self, cid) -> dict:
        """What a citizen may see of their own complaint. No staff names, priority, SLA, site or incident."""
        c = self.conn.execute(
            "select ref, category, village, description, status, created_at, updated_at, resolution_note, resolved_at,"
            " (select count(*) from wg.complaint_photo p where p.complaint_id = c.id) as photos"
            " from wg.complaint c where id = %s", (cid,)).fetchone()
        events = self.conn.execute(
            "select at, action as code, note from wg.complaint_event where complaint_id = %s and public order by at, id",
            (cid,)).fetchall()
        return {**c, "events": events}

    def confirm_sms(self, ref: str, mobile: str, language: str) -> None:
        try_sms(mobile, _text(language, "registered", ref=ref))

    # ----- staff side
    def _assignee(self, username: str, tenant_id) -> str:
        row = self.conn.execute(
            "select username from wg.app_user where lower(username) = lower(%s) and active and role <> 'viewer'"
            " and (tenant_id is null or tenant_id = %s)", (username.strip(), tenant_id)).fetchone()
        if row is None:
            raise ComplaintError(f"'{username}' cannot be given complaints")
        return row["username"]

    def list(self, status: str | None = None, assigned_to: str | None = None) -> list[dict]:
        where, args = [], []
        if status == "open":
            where.append("c.status in ('new', 'assigned', 'in_progress')")
        elif status:
            where.append("c.status = %s")
            args.append(status)
        if assigned_to:
            where.append("lower(c.assigned_to) = lower(%s)")
            args.append(assigned_to)
        rows = self.conn.execute(
            "select c.ref, c.category, c.village, c.status, c.priority, c.assigned_to, c.created_at, c.updated_at,"
            " c.name_enc, c.mobile_enc, c.anonymised_at, s.name as site_name, i.ref as incident_ref,"
            " (select count(*) from wg.complaint_photo p where p.complaint_id = c.id) as photos"
            " from wg.complaint c left join wg.site s on s.id = c.site_id left join wg.incident i on i.id = c.incident_id"
            + (" where " + " and ".join(where) if where else "") + " order by c.created_at desc limit 300", args).fetchall()
        for r in rows:
            gone = r.pop("anonymised_at")
            r["name"] = "Anonymised" if gone else decrypt(r.pop("name_enc"))
            r["mobile_masked"] = "—" if gone else staff_mobile(decrypt(r.pop("mobile_enc")))
            r.pop("name_enc", None), r.pop("mobile_enc", None)
        return rows

    def get(self, ref: str, reveal: bool = False) -> dict | None:
        c = self.conn.execute(
            "select c.*, s.code as site_code, s.name as site_name, i.ref as incident_ref from wg.complaint c"
            " left join wg.site s on s.id = c.site_id left join wg.incident i on i.id = c.incident_id where c.ref = %s",
            (ref,)).fetchone()
        if c is None:
            return None
        gone = c["anonymised_at"] is not None
        c["name"] = "Anonymised" if gone else decrypt(c["name_enc"])
        c["mobile"] = None if gone else decrypt(c["mobile_enc"])
        for k in ("name_enc", "mobile_enc", "mobile_hash", "upload_token_hash", "upload_until"):
            c.pop(k)
        c["events"] = self.conn.execute(
            "select at, actor, action, from_status, to_status, note, public from wg.complaint_event"
            " where complaint_id = %s order by at, id", (c["id"],)).fetchall()
        c["photos"] = self.conn.execute(
            "select id, created_at, size_bytes from wg.complaint_photo where complaint_id = %s order by created_at",
            (c["id"],)).fetchall()
        return c

    def photo(self, photo_id: str) -> dict | None:
        return self.conn.execute("select data, content_type from wg.complaint_photo where id::text = %s",
                                 (photo_id,)).fetchone()

    def audit_contact_view(self, actor: str, ref: str) -> None:
        self._audit(actor, "viewed contact details", ref, {"ref": ref})

    def _lock(self, ref: str) -> dict | None:
        return self.conn.execute("select id, ref, status, assigned_to, tenant_id, incident_id, mobile_enc, language,"
                                 " anonymised_at from wg.complaint where ref = %s for update", (ref,)).fetchone()

    def triage(self, ref: str, actor: str, assigned_to: str, priority: str | None, site_code: str | None,
               note: str | None) -> dict | None:
        with self.conn.transaction():
            c = self._lock(ref)
            if c is None:
                return None
            if c["status"] in ("resolved", "rejected"):
                raise ComplaintError("This complaint is already closed")
            who = self._assignee(assigned_to, c["tenant_id"])
            site_id = None
            if site_code:
                s = self.conn.execute("select id from wg.site where code = %s", (site_code,)).fetchone()
                if s is None:
                    raise LookupError(f"Unknown site {site_code}")
                site_id = s["id"]
            first = c["status"] == "new"
            self.conn.execute(
                "update wg.complaint set assigned_to = %s, priority = coalesce(%s, priority), site_id = coalesce(%s, site_id),"
                " status = case when status = 'new' then 'assigned' else status end,"
                " first_response_at = coalesce(first_response_at, now()), updated_at = now() where id = %s",
                (who, priority, site_id, c["id"]))
            self._event(c["id"], actor, "assigned" if first else "reassigned", c["status"],
                        "assigned" if first else c["status"], None, first)
            if note:
                self._event(c["id"], actor, "note", note=note)
            self._tell([who], "complaint_assigned", f"Complaint {ref} was assigned to you", c["id"],
                       f"complaint_assigned:{c['id']}:{who}:{datetime.now(timezone.utc).isoformat()}")
            self._audit(actor, "assigned", c["id"], {"ref": ref, "to": who, "priority": priority})
        return self.get(ref)

    def progress(self, ref: str, actor: str, public_note: str | None) -> dict | None:
        with self.conn.transaction():
            c = self._lock(ref)
            if c is None:
                return None
            if c["status"] != "assigned":
                raise ComplaintError("Work can be started only on an assigned complaint")
            self.conn.execute("update wg.complaint set status = 'in_progress', updated_at = now() where id = %s", (c["id"],))
            self._event(c["id"], actor, "in_progress", "assigned", "in_progress", public_note, True)
            self._audit(actor, "started", c["id"], {"ref": ref})
        return self.get(ref)

    def add_note(self, ref: str, actor: str, text: str, public: bool) -> dict | None:
        with self.conn.transaction():
            c = self._lock(ref)
            if c is None:
                return None
            self._event(c["id"], actor, "update" if public else "note", note=text, public=public)
            self._audit(actor, "citizen update" if public else "note", c["id"], {"ref": ref})
        return self.get(ref)

    def _finish(self, ref: str, actor: str, status: str, note: str) -> tuple[dict | None, dict | None]:
        with self.conn.transaction():
            c = self._lock(ref)
            if c is None:
                return None, None
            if c["status"] in ("resolved", "rejected"):
                raise ComplaintError("This complaint is already closed")
            self.conn.execute(
                "update wg.complaint set status = %s, resolution_note = %s, resolved_at = now(),"
                " first_response_at = coalesce(first_response_at, now()), updated_at = now() where id = %s",
                (status, note, c["id"]))
            self._event(c["id"], actor, status, c["status"], status, note, True)
            self._audit(actor, status, c["id"], {"ref": ref})
        return self.get(ref), c

    def finish(self, ref: str, actor: str, status: str, note: str) -> dict | None:
        done, c = self._finish(ref, actor, status, note)
        if done and not c["anonymised_at"]:
            try_sms(decrypt(c["mobile_enc"]), _text(c["language"], status, ref=ref))
        return done

    def open_incident(self, ref: str, actor: str, title: str | None) -> dict | None:
        from .incident_repo import IncidentRepo
        c = self.get(ref)
        if c is None:
            return None
        if c["incident_id"]:
            raise ComplaintError(f"Incident {c['incident_ref']} is already linked")
        if not c["site_code"]:
            # an incident with no site is visible to every tenant, so it must not carry a citizen's words
            raise ComplaintError("Choose the site first (Assign, then pick the site), so only the right team sees the incident")
        # no citizen name or number goes into the incident
        inc = IncidentRepo(self.conn).create(
            title=(title or f"{CATEGORIES[c['category']][2]}: {c['village']}")[:200], severity=c["priority"],
            category=CATEGORIES[c["category"]][1], actor=actor, site_code=c["site_code"], assigned_to=None,
            description=f"From citizen complaint {ref} ({c['village']}): {c['description']}")
        with self.conn.transaction():
            self.conn.execute("update wg.complaint set incident_id = %s, updated_at = now() where ref = %s", (inc["id"], ref))
            self._event(c["id"], actor, "incident", note=f"Incident {inc['ref']} opened")
            self._audit(actor, "incident opened", c["id"], {"ref": ref, "incident": inc["ref"]})
        return self.get(ref)


def housekeeping(conn) -> dict:
    """Removes personal data after the retention period, and expired codes, sessions and counters."""
    days = get_settings().complaint_retention_days
    gone = 0
    if days > 0:
        ids = [r["id"] for r in conn.execute(
            "select id from wg.complaint where anonymised_at is null and status in ('resolved', 'rejected')"
            " and resolved_at < now() - make_interval(days => %s)", (days,)).fetchall()]
        for cid in ids:
            conn.execute("delete from wg.complaint_photo where complaint_id = %s", (cid,))
            conn.execute(
                "update wg.complaint set name_enc = 'anonymised', mobile_enc = 'anonymised', mobile_hash = null,"
                " latitude = null, longitude = null, upload_token_hash = null, anonymised_at = now() where id = %s", (cid,))
            conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail)"
                         " values ('scheduler', 'personal data removed', 'complaint', %s, '{}')", (str(cid),))
        gone = len(ids)
    conn.execute("delete from wg.public_rate_limit where window_start < now() - interval '2 days'")
    return {"anonymised": gone}
