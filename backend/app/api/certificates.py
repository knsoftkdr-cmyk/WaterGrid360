"""Meter calibration certificates. The upload body is the PDF itself, like incident evidence files."""

import hashlib
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from ..services.auth import User
from ..services.certificate_repo import CertificateRepo, DuplicateCertificate
from .deps import get_certificate_repo, require
from .incidents import check_file

router = APIRouter(prefix="/api/v1", tags=["certificates"])
MAX_PDF = 8 * 1024 * 1024
IST = timezone(timedelta(hours=5, minutes=30))


def _device(repo: CertificateRepo, code: str):
    device_id = repo.device_id(code)
    if device_id is None:
        raise HTTPException(404, f"Device {code} not found")
    return device_id


@router.get("/devices/{code}/certificates")
def list_certificates(code: str, repo: CertificateRepo = Depends(get_certificate_repo)) -> list[dict]:
    return repo.list(_device(repo, code))


@router.post("/devices/{code}/certificates", status_code=201)
async def upload_certificate(
    code: str, request: Request, calibration_date: date, expiry_date: date,
    serial_number: str = Query(max_length=100), certificate_number: str = Query(max_length=100),
    filename: str = Query(max_length=200),
    user: User = Depends(require("assets.manage")), repo: CertificateRepo = Depends(get_certificate_repo),
) -> dict:
    serial_number, certificate_number = serial_number.strip(), certificate_number.strip()
    name = filename.replace("\\", "/").split("/")[-1]
    if not serial_number or not certificate_number:
        raise HTTPException(422, "Serial number and certificate number are required")
    if calibration_date > datetime.now(IST).date():
        raise HTTPException(422, "Calibration date cannot be in the future")
    if expiry_date <= calibration_date:
        raise HTTPException(422, "Expiry date must be after the calibration date")
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/pdf" or not name.lower().endswith(".pdf"):
        raise HTTPException(415, "Upload a PDF file")
    data = bytearray()
    async for chunk in request.stream():  # stop early instead of buffering an oversized body
        data += chunk
        if len(data) > MAX_PDF:
            raise HTTPException(413, "The file is larger than 8 MB")
    if not data:
        raise HTTPException(422, "The file is empty")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(415, "The file is not a valid PDF")
    await run_in_threadpool(check_file, bytes(data), "application/pdf", name)
    try:
        return repo.add(_device(repo, code), user.username, {
            "serial_number": serial_number, "certificate_number": certificate_number,
            "calibration_date": calibration_date, "expiry_date": expiry_date, "filename": name,
            "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "data": bytes(data)})
    except DuplicateCertificate as exc:
        raise HTTPException(409, "This certificate number is already recorded for this meter") from exc


@router.get("/certificates/{certificate_id}/file")
def certificate_file(certificate_id: UUID, download: bool = False,
                     repo: CertificateRepo = Depends(get_certificate_repo)) -> Response:
    f = repo.file(certificate_id)
    if f is None:
        raise HTTPException(404, "Certificate not found")
    safe = "".join(c for c in f["filename"] if c.isascii() and (c.isalnum() or c in "._- ")) or "certificate.pdf"
    mode = "attachment" if download else "inline"
    return Response(bytes(f["data"]), media_type="application/pdf", headers={
        "Content-Disposition": f'{mode}; filename="{safe}"', "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff"})
