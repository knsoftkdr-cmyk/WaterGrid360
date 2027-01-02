"""Task 066: device verification. Same roles as Task 061: field officers submit, DTU officers review."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from ..services.auth import User
from ..services.device_verification import DeviceVerificationRepo
from ..services.location_verification import MAX_PHOTOS, VerificationError
from .deps import get_device_verification_repo, require
from .location import _photo

router = APIRouter(tags=["asset verification"])


class Submission(BaseModel):
    serial_number: str | None = Field(default=None, max_length=100)
    asset_condition: str = Field(pattern="^(good|fair|poor|damaged)$")
    operational_status: str = Field(pattern="^(working|partly_working|not_working)$")
    note: str | None = Field(default=None, max_length=500)
    photos: list[str] = Field(default_factory=list, max_length=MAX_PHOTOS)


class Decision(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    reason: str | None = Field(default=None, max_length=500)
    corrections: str | None = Field(default=None, max_length=500)


def _clean(text: str | None) -> str | None:
    return (text or "").strip() or None


@router.get("/devices/{code}/verifications")
def overview(code: str, repo: DeviceVerificationRepo = Depends(get_device_verification_repo)) -> dict:
    result = repo.overview(code)
    if result is None:
        raise HTTPException(404, f"Device {code} not found")
    return result


@router.post("/devices/{code}/verifications", status_code=201)
def submit(code: str, body: Submission, user: User = Depends(require("location.capture")),
           repo: DeviceVerificationRepo = Depends(get_device_verification_repo)) -> dict:
    try:
        repo.submit(code, user.username, [_photo(p) for p in body.photos], serial_number=_clean(body.serial_number),
                    asset_condition=body.asset_condition, operational_status=body.operational_status,
                    note=_clean(body.note))
    except VerificationError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return repo.overview(code)


@router.post("/device-verifications/{verification_id}/review")
def review(verification_id: UUID, body: Decision, user: User = Depends(require("location.verify")),
           repo: DeviceVerificationRepo = Depends(get_device_verification_repo)) -> dict:
    reason = _clean(body.reason)
    if body.decision == "reject" and not reason:
        raise HTTPException(422, "Give a reason for rejecting")
    try:
        repo.review(str(verification_id), user.username, body.decision == "approve", reason, _clean(body.corrections))
    except VerificationError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return {"ok": True}


@router.get("/device-verification-photos/{photo_id}")
def photo(photo_id: UUID, repo: DeviceVerificationRepo = Depends(get_device_verification_repo)) -> Response:
    data = repo.photo(str(photo_id))
    if data is None:
        raise HTTPException(404, "Photo not found")
    return Response(data, media_type="image/jpeg",
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
