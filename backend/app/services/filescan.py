"""Checks every uploaded file before it is stored.

Always: the built-in checks below (the file really is the image or PDF it claims to be, no known test virus, no
script or program hidden in a PDF). They are not an antivirus. When CLAMAV_HOST is set, the file is also sent to that
ClamAV server; if the server cannot be reached the upload is refused, never silently accepted.
"""

import io
import re
import socket
import struct
import zlib

from PIL import Image

from ..config import get_settings

EICAR = b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE"
# Names in a PDF that run something or carry another file. '#4a' style escapes are decoded first.
PDF_ACTIVE = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFile|EmbeddedFiles|RichMedia|XFA)(?![A-Za-z0-9])")
MAX_INFLATE = 20 * 1024 * 1024


class UnsafeFile(ValueError):
    pass


class ScannerDown(RuntimeError):
    pass


def _inflated(data: bytes) -> bytes:
    """The text of a PDF's object streams, where names could otherwise hide. Size-limited against zip bombs."""
    out, left = [], MAX_INFLATE
    for m in re.finditer(rb"/ObjStm.{0,400}?stream\r?\n", data, re.S):
        try:
            part = zlib.decompressobj().decompress(data[m.end():], left)
        except zlib.error:
            continue
        out.append(part)
        left -= len(part)
        if left <= 0:
            raise UnsafeFile("The PDF is too complex to check")
    return b"\n".join(out)


def builtin_check(data: bytes, content_type: str) -> None:
    if EICAR in data:
        raise UnsafeFile("The file contains a virus test signature")
    if content_type == "application/pdf":
        text = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), data + b"\n" + _inflated(data))
        found = PDF_ACTIVE.search(text)
        if found:
            raise UnsafeFile(f"The PDF contains active content ({found.group(1).decode()}). Print it to a new PDF and upload that")
        return
    try:
        with Image.open(io.BytesIO(data)) as im:
            if Image.MIME.get(im.format) != content_type:
                raise UnsafeFile("The photo is not the type it claims to be")
            im.verify()
    except UnsafeFile:
        raise
    except Exception as exc:  # Pillow raises many kinds for damaged or hostile images
        raise UnsafeFile("The photo is damaged or is not a photo") from exc


def clamav(data: bytes, host: str, port: int, timeout: float = 30) -> None:
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.sendall(b"zINSTREAM\0")
            for i in range(0, len(data), 65536):
                chunk = data[i:i + 65536]
                s.sendall(struct.pack("!I", len(chunk)) + chunk)
            s.sendall(struct.pack("!I", 0))
            reply = b""
            while not reply.endswith(b"\0"):
                part = s.recv(4096)
                if not part:
                    break
                reply += part
    except OSError as exc:
        raise ScannerDown("The virus scanner is not reachable. Try again later") from exc
    text = reply.strip(b"\0").decode("utf-8", "replace")
    if text.endswith("FOUND"):
        raise UnsafeFile("The virus scanner rejected this file")
    if not text.endswith("OK"):
        raise ScannerDown("The virus scanner gave no clear answer. Try again later")


def scan(data: bytes, content_type: str) -> str:
    """'clean' when an antivirus engine passed the file, 'basic' when only the built-in checks ran."""
    builtin_check(data, content_type)
    s = get_settings()
    if not s.clamav_host.strip():
        return "basic"
    clamav(data, s.clamav_host.strip(), s.clamav_port)
    return "clean"
