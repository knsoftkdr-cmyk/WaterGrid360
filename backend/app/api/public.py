"""Public citizen-complaint API. No sign-in: every endpoint is rate limited and none returns another person's data.

Registering needs only the form; photos need the one-use token returned at registration; tracking needs the reference
number and the mobile number on the complaint.
"""
import logging
import time
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from ..config import get_settings
from ..services import sms
from ..services.complaints import (CATEGORIES, MAX_PHOTO_BYTES, MAX_PHOTOS, ComplaintError, ComplaintService,
                                   check_description, check_name, digest, hash_secret, normalize_mobile, portal_ready,
                                   public_tenant_id, same, _text, try_sms)
from ..services.rate_limit import TooManyRequests, hit, key_hash
from .deps import public_conn

log = logging.getLogger("watergrid.public")
MIN_FORM_SECONDS, MAX_FORM_SECONDS = 4, 2 * 3600
MISSES_PER_REF = 5
MISSES_PER_IP = 10
BUSY = "Too many attempts. Please try again later."


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex"


router = APIRouter(prefix="/api/v1/public", tags=["public"], dependencies=[Depends(_private)])


def client_ip(request: Request) -> str:
    hops = get_settings().trusted_proxy_hops
    forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if hops > 0 and len(forwarded) >= hops:
        return forwarded[-hops]
    return request.client.host if request.client else "unknown"


def _limit(conn, bucket: str, value: str, limit: int, seconds: int) -> None:
    try:
        hit(conn, hash_secret(), bucket, value, limit, seconds)
    except TooManyRequests as exc:
        raise HTTPException(429, BUSY, headers={"Retry-After": str(exc.retry_after)}) from exc


def _misses(conn, bucket: str, value: str) -> int:
    """Failed look-ups counted so far this hour for a reference or an address (reading does not count one)."""
    now = int(time.time())
    row = conn.execute("select coalesce(sum(hits), 0) n from wg.public_rate_limit where bucket = %s"
                       " and key_hash = %s and window_start = to_timestamp(%s)",
                       (bucket, key_hash(hash_secret(), value), now - now % 3600)).fetchone()
    return int(row["n"])


def _ready(conn) -> None:
    if not portal_ready(conn):
        raise HTTPException(503, "The complaint portal is not available right now. Please try again later.")


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NewComplaint(Body):
    name: str = Field(max_length=120)
    mobile: str = Field(max_length=20)
    village: str = Field(max_length=120)
    category: Literal["no_supply", "low_pressure", "water_quality", "leakage", "pipe_damage", "overflow", "other"]
    description: str = Field(max_length=3000)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    consent: bool
    language: Literal["en", "te"] = "en"
    form_token: str = Field(max_length=100)
    website: str = Field(default="", max_length=200)   # hidden field: people leave it empty, bots fill it


class TrackRequest(Body):
    ref: str = Field(max_length=20)
    mobile: str = Field(max_length=20)


def _form_token() -> str:
    now = str(int(time.time()))
    return f"{now}.{digest('form', now)}"


def _form_token_age(token: str) -> int | None:
    ts, _, mac = token.partition(".")
    if not ts.isdigit() or not mac or not same(mac, digest("form", ts)):
        return None
    return int(time.time()) - int(ts)


@router.get("/form")
def form(conn=Depends(public_conn)) -> dict:
    ready = portal_ready(conn)
    return {"enabled": ready, "token": _form_token() if ready else "", "max_photos": MAX_PHOTOS, "max_photo_mb": MAX_PHOTO_BYTES // (1024 * 1024),
            "categories": list(CATEGORIES)}


@router.post("/complaints", status_code=201)
def submit(body: NewComplaint, request: Request, tasks: BackgroundTasks, conn=Depends(public_conn)) -> dict:
    _ready(conn)
    ip = client_ip(request)
    _limit(conn, "submit_ip", ip, 6, 3600)
    _limit(conn, "submit_all", "all", 300, 3600)
    if body.website:   # a bot: look like success, store nothing
        return {"ref": "CMP-" + "X7K2M9QA", "upload_token": "x", "max_photos": 0}
    age = _form_token_age(body.form_token)
    if age is None or age < MIN_FORM_SECONDS or age > MAX_FORM_SECONDS:
        raise HTTPException(400, "Please reload the form and try again.")
    if not body.consent:
        raise HTTPException(422, "Please agree to the use of your details to continue.")
    mobile = normalize_mobile(body.mobile)
    if mobile is None:
        raise HTTPException(422, "Enter a valid 10-digit mobile number.")
    if (body.latitude is None) != (body.longitude is None):
        raise HTTPException(422, "The location is incomplete.")
    try:
        name = check_name(body.name, "name")
        village = check_name(body.village, "village name", digits=True)
        description = check_description(body.description)
    except ComplaintError as exc:
        raise HTTPException(422, str(exc)) from exc
    _limit(conn, "submit_mobile", digest("mobile", mobile), 3, 86400)
    svc = ComplaintService(conn)
    ref, token = svc.create(
        name=name, mobile=mobile, village=village, category=body.category, description=description,
        latitude=round(body.latitude, 5) if body.latitude is not None else None,
        longitude=round(body.longitude, 5) if body.longitude is not None else None,
        language=body.language, tenant_id=public_tenant_id(conn))
    if sms.configured():
        tasks.add_task(try_sms, mobile, _text(body.language, "registered", ref=ref))
    return {"ref": ref, "upload_token": token, "max_photos": MAX_PHOTOS}


async def _body(request: Request, limit: int) -> bytes:
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > limit:
        raise HTTPException(413, "The photo is too large.")
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > limit:
            raise HTTPException(413, "The photo is too large.")
    return bytes(data)


@router.post("/complaints/{ref}/photos", status_code=201)
async def add_photo(ref: str, request: Request, x_upload_token: str = Header(default="", max_length=100),
                    conn=Depends(public_conn)) -> dict:
    _ready(conn)
    _limit(conn, "photo_ip", client_ip(request), 40, 3600)
    raw = await _body(request, MAX_PHOTO_BYTES)
    if not raw:
        raise HTTPException(422, "The file is empty.")
    try:
        count = ComplaintService(conn).add_photo(ref, x_upload_token, raw)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ComplaintError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"photos": count}


@router.post("/track")
def track(body: TrackRequest, request: Request, conn=Depends(public_conn)) -> dict:
    """Needs the reference number and the mobile number on the complaint. Wrong guesses are counted: five misses on
    one reference lock it for the hour, and an address gets a limited number of tries. The answer never says which of
    the two was wrong, or whether the reference exists."""
    _ready(conn)
    ref, mobile = body.ref.strip().upper(), normalize_mobile(body.mobile)
    _limit(conn, "track_ip", client_ip(request), 60, 3600)
    _limit(conn, "track_all", "all", 3000, 3600)
    ip = client_ip(request)
    if _misses(conn, "track_miss_ref", ref) >= MISSES_PER_REF or _misses(conn, "track_miss_ip", ip) >= MISSES_PER_IP:
        raise HTTPException(429, BUSY, headers={"Retry-After": "3600"})
    view = ComplaintService(conn).track(ref, mobile)
    if view is None:
        _limit(conn, "track_miss_ref", ref, 10**6, 3600)    # counts this miss
        _limit(conn, "track_miss_ip", ip, 10**6, 3600)
        raise HTTPException(404, "We could not find a complaint with these details. Check the reference and mobile number.")
    return view
