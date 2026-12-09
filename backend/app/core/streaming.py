from __future__ import annotations

import hashlib
import hmac
import mimetypes
import time
from collections.abc import Generator
from pathlib import Path
from urllib.parse import quote

from fastapi import HTTPException, Request, status
from fastapi.responses import StreamingResponse

from app.config import settings


def _create_hmac_signature(payload_body: str, expires_in: int | None = None) -> str:
    if expires_in is None:
        expires_in = settings.STREAM_SIGNATURE_EXPIRE_SECONDS
    expires_at = int(time.time()) + expires_in
    payload = f"{payload_body}:{expires_at}"
    digest = hmac.new(settings.SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{expires_at}.{digest}"


def _verify_hmac_signature(payload_body: str, sig_str: str) -> bool:
    try:
        parts = sig_str.strip().split(".")
        if len(parts) != 2:
            return False
        expires_at_str, digest = parts
        expires_at = int(expires_at_str)
        if expires_at < int(time.time()):
            return False
        payload = f"{payload_body}:{expires_at}"
        expected = hmac.new(settings.SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(digest, expected)
    except (ValueError, TypeError):
        return False


def create_stream_signature(upload_id: int, user_id: int, expires_in: int | None = None) -> str:
    """Create a time-limited HMAC signature for streaming without Authorization headers."""
    return _create_hmac_signature(f"{upload_id}:{user_id}", expires_in=expires_in)


def verify_stream_signature(upload_id: int, user_id: int, sig_str: str) -> bool:
    """Verify that the stream signature is valid and has not expired."""
    return _verify_hmac_signature(f"{upload_id}:{user_id}", sig_str)


def create_service_stream_signature(service: str, service_id: str, user_id: int, expires_in: int | None = None) -> str:
    """Create a time-limited HMAC signature for external service streaming without Authorization headers."""
    return _create_hmac_signature(f"{service.lower()}:{service_id}:{user_id}", expires_in=expires_in)


def verify_service_stream_signature(service: str, service_id: str, user_id: int, sig_str: str) -> bool:
    """Verify that the service stream signature is valid and has not expired."""
    return _verify_hmac_signature(f"{service.lower()}:{service_id}:{user_id}", sig_str)


def range_stream_response(
    file_path: str | Path,
    request: Request,
    filename: str | None = None,
) -> StreamingResponse:
    """Serve a local audio file with HTTP Range (206 Partial Content) support."""
    path = Path(file_path)
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Audio file on disk not found",
        )

    file_size = path.stat().st_size
    content_type, _ = mimetypes.guess_type(str(path))
    if not content_type:
        ext = path.suffix.lower()
        content_type = {
            ".mp3": "audio/mpeg",
            ".wav": "audio/wav",
            ".flac": "audio/flac",
            ".ogg": "audio/ogg",
            ".m4a": "audio/mp4",
            ".aac": "audio/aac",
        }.get(ext, "application/octet-stream")

    fname = filename or path.name
    # Заголовки HTTP — только latin-1: имя с кириллицей кладём в filename* (RFC 5987), а в filename — ASCII-замену
    ascii_name = fname.encode("ascii", "replace").decode("ascii").replace('"', "'")
    disposition = f"inline; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(fname)}"
    range_header = request.headers.get("range")

    if not range_header:
        def iter_full() -> Generator[bytes]:
            with open(path, "rb") as f:
                while chunk := f.read(64 * 1024):
                    yield chunk

        headers = {
            "Content-Length": str(file_size),
            "Accept-Ranges": "bytes",
            "Content-Disposition": disposition,
        }
        return StreamingResponse(
            iter_full(),
            status_code=status.HTTP_200_OK,
            media_type=content_type,
            headers=headers,
        )

    # Parse range header: e.g. "bytes=0-1024" or "bytes=1024-"
    try:
        unit, _, r_val = range_header.strip().partition("=")
        if unit.strip().lower() != "bytes":
            raise ValueError("Unit is not bytes")
        start_str, _, end_str = r_val.partition("-")
        start = int(start_str) if start_str else 0
        end = int(end_str) if end_str else file_size - 1
        if end >= file_size:
            end = file_size - 1
        if start > end or start >= file_size or start < 0:
            raise ValueError("Invalid range values")
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
            detail="Requested range not satisfiable",
            headers={"Content-Range": f"bytes */{file_size}"},
        )

    content_length = end - start + 1

    def iter_range() -> Generator[bytes]:
        with open(path, "rb") as f:
            f.seek(start)
            remaining = content_length
            while remaining > 0:
                chunk_size = min(64 * 1024, remaining)
                data = f.read(chunk_size)
                if not data:
                    break
                remaining -= len(data)
                yield data

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(content_length),
        "Content-Disposition": disposition,
    }
    return StreamingResponse(
        iter_range(),
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type=content_type,
        headers=headers,
    )
