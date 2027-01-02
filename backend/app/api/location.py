"""Task 061, geotagging: capture, review and history of a site's GPS position."""

import base64
import binascii
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import AwareDatetime, BaseModel, Field

from ..services.auth import User
from ..services.complaints import ComplaintError, reencode_photo
from ..services.location_verification import MAX_PHOTOS, LocationRepo, VerificationError
from .deps import get_location_repo, require

router = APIRouter(prefix="/api/v1", tags=["location"])

MAX_ACCURACY_M = 500                    # beyond this it is a mobile-tower guess, not a GPS position
MAX_PHOTO_B64 = 7 * 1024 * 1024         # about 5 MB of image


class Capture(BaseModel):
    client_id: UUID
    # same box as the manual position edit in api/registry.py
    lat: float = Field(ge=13.5, le=16.5)
    lon: float = Field(ge=76.5, le=79.5)
    accuracy_m: float = Field(ge=0, le=MAX_ACCURACY_M)
    captured_at: AwareDatetime
    note: str | None = Field(default=None, max_length=500)
    photos: list[str] = Field(default_factory=list, max_length=MAX_PHOTOS)  # base64


class Review(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    note: str | None = Field(default=None, max_length=500)


def _photo(encoded: str) -> bytes:
    if len(encoded) > MAX_PHOTO_B64:
        raise HTTPException(413, "A photo is larger than 5 MB")
    try:
        return reencode_photo(base64.b64decode(encoded, validate=True))
    except (binascii.Error, ComplaintError) as exc:
        raise HTTPException(422, "One of the photos is not a usable JPG, PNG or WebP image") from exc


@router.get("/sites/{code}/location-verifications")
def overview(code: str, repo: LocationRepo = Depends(get_location_repo)) -> dict:
    result = repo.overview(code)
    if result is None:
        raise HTTPException(404, f"Site {code} not found")
    return result


@router.post("/sites/{code}/location-verifications", status_code=201)
def submit(code: str, body: Capture, response: Response, user: User = Depends(require("location.capture")),
           repo: LocationRepo = Depends(get_location_repo)) -> dict:
    if body.captured_at > datetime.now(timezone.utc) + timedelta(minutes=10):
        raise HTTPException(422, "The capture time is in the future. Check the date and time on the phone")
    photos = [_photo(p) for p in body.photos]
    try:
        row, created = repo.submit(code, user.username, client_id=str(body.client_id), lat=body.lat, lon=body.lon,
                                   accuracy_m=body.accuracy_m, captured_at=body.captured_at,
                                   note=(body.note or "").strip() or None, photos=photos)
    except VerificationError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    if not created:
        response.status_code = 200
    return row


@router.post("/location-verifications/{verification_id}/review")
def review(verification_id: UUID, body: Review, user: User = Depends(require("location.verify")),
           repo: LocationRepo = Depends(get_location_repo)) -> dict:
    note = (body.note or "").strip() or None
    if body.decision == "reject" and not note:
        raise HTTPException(422, "Say why you are rejecting this location")
    try:
        return repo.review(str(verification_id), user.username, body.decision == "approve", note)
    except VerificationError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("/location-photos/{photo_id}")
def photo(photo_id: UUID, repo: LocationRepo = Depends(get_location_repo)) -> Response:
    data = repo.photo(str(photo_id))
    if data is None:
        raise HTTPException(404, "Photo not found")
    return Response(data, media_type="image/jpeg",
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
