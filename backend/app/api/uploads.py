from __future__ import annotations

import asyncio
import contextlib
import logging
import mimetypes
import os
import uuid
from pathlib import Path
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Cookie,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse, Response
from sqlalchemy import delete
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.deps import (
    get_current_active_user,
    get_optional_current_user,
)
from app.config import settings
from app.core.audio_tags import extract_audio_metadata
from app.core.security import decode_token
from app.core.streaming import (
    create_stream_signature,
    range_stream_response,
    verify_stream_signature,
)
from app.database import get_db
from app.models.history import UserListeningHistory
from app.models.like import UserLike
from app.models.playlist import UserPlaylist, UserPlaylistTrack
from app.models.trim import UserTrackTrim
from app.models.upload import UserUpload
from app.models.user import User
from app.schemas.upload import TrackEditRequest, UserFileRead
from services.music.dto import Service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/uploads", tags=["uploads"])

ALLOWED_AUDIO_EXTENSIONS = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac"}
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
UPLOAD_CHUNK_SIZE = 256 * 1024  # 256 KB


def _get_covers_dir() -> Path:
    covers_dir = settings.upload_dir_path / "covers"
    covers_dir.mkdir(parents=True, exist_ok=True)
    return covers_dir


def _remove_file_if_exists(path: Path) -> None:
    if path.exists():
        with contextlib.suppress(OSError):
            os.remove(path)


async def _save_upload_file_streamed(
    upload_file: Any,
    dest_path: Path,
    *,
    max_bytes: int,
    too_large_detail: str,
) -> int:
    """Stream an UploadFile to disk in chunks while enforcing a hard size limit."""
    total_bytes = 0
    f = await asyncio.to_thread(dest_path.open, "wb")
    try:
        while chunk := await upload_file.read(UPLOAD_CHUNK_SIZE):
            total_bytes += len(chunk)
            if total_bytes > max_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=too_large_detail,
                )
            await asyncio.to_thread(f.write, chunk)
    except Exception:
        await asyncio.to_thread(f.close)
        _remove_file_if_exists(dest_path)
        raise
    else:
        await asyncio.to_thread(f.close)
    return total_bytes


async def _get_owned_upload(
    db: AsyncSession,
    user_id: int,
    upload_id: int,
) -> UserUpload:
    stmt = select(UserUpload).where(
        UserUpload.id == upload_id,
        UserUpload.user_id == user_id,
    )
    upload = (await db.exec(stmt)).first()
    if not upload:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Аудиозапись не найдена",
        )
    return upload


def _upload_to_user_file_read(u: UserUpload) -> UserFileRead:
    assert u.id is not None
    size_mb = round(u.file_size_bytes / (1024 * 1024), 1)
    sig = create_stream_signature(u.id, u.user_id)
    audio_url = f"/api/uploads/{u.id}/stream?sig={sig}"

    if u.cover_template:
        cover_val: str | None = u.cover_template
    elif u.cover_file:
        cover_val = f"/api/uploads/{u.id}/cover?sig={sig}"
    else:
        cover_val = None

    return UserFileRead(
        id=u.id,
        name=u.title,
        artist=u.artist,
        type=u.file_type.upper(),
        duration=u.duration_seconds,
        size=size_mb,
        audio_url=audio_url,
        cover_url=cover_val,
        is_edited=u.is_edited,
        created_at=u.created_at,
    )


@router.get("", response_model=list[UserFileRead])
async def list_uploads(
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[UserFileRead]:
    """List uploaded audio files for the current user, newest first."""
    assert current_user.id is not None
    stmt = (
        select(UserUpload)
        .where(UserUpload.user_id == current_user.id)
        .order_by(UserUpload.created_at.desc())  # type: ignore[attr-defined]
    )
    res = await db.exec(stmt)
    uploads = res.all()
    return [_upload_to_user_file_read(u) for u in uploads]


@router.post("", response_model=UserFileRead, status_code=status.HTTP_201_CREATED)
async def upload_audio_file(
    request: Request,
    current_user: Annotated[User, Depends(get_current_active_user)],
    file: Annotated[UploadFile, File(...)],
    db: Annotated[AsyncSession, Depends(get_db)],
    title: str | None = Form(None),
    artist: str | None = Form(None),
) -> UserFileRead:
    """Upload a new audio file (MP3, WAV, FLAC, OGG, M4A, AAC; max 50 MB) with optional metadata and cover."""
    assert current_user.id is not None

    orig_name = file.filename or ""
    ext = Path(orig_name).suffix.lower()

    if ext not in ALLOWED_AUDIO_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Такой формат не поддерживается — нужен MP3, WAV, FLAC, OGG, M4A или AAC",
        )

    upload_dir = settings.upload_dir_path
    upload_dir.mkdir(parents=True, exist_ok=True)

    unique_filename = f"{current_user.id}_{uuid.uuid4().hex[:12]}{ext}"
    dest_path = upload_dir / unique_filename

    file_size_bytes = await _save_upload_file_streamed(
        file,
        dest_path,
        max_bytes=settings.MAX_UPLOAD_SIZE_BYTES,
        too_large_detail="Файл больше 50 МБ",
    )

    cover_dest: Path | None = None
    try:
        # Extract metadata via Mutagen
        meta = await asyncio.to_thread(extract_audio_metadata, dest_path)
        duration_sec = meta.duration_seconds
        detected_format = ext.lstrip(".").upper()

        final_title = (
            title.strip()
            if title and title.strip()
            else (meta.title or Path(orig_name).stem)
        )
        final_artist = (
            artist.strip()
            if artist and artist.strip()
            else (meta.artist or "Моя музыка")
        )

        # Cover resolution: form upload / form template / embedded tag
        form = await request.form()
        cover_item: Any = form.get("cover")
        cover_file_name: str | None = None
        cover_template_str: str | None = None

        if hasattr(cover_item, "filename") and getattr(cover_item, "filename", None):
            img_filename = str(cover_item.filename)
            img_ext = Path(img_filename).suffix.lower() or ".jpg"
            if img_ext in ALLOWED_IMAGE_EXTENSIONS:
                cover_file_name = f"{current_user.id}_{uuid.uuid4().hex[:12]}{img_ext}"
                cover_dest = _get_covers_dir() / cover_file_name
                await _save_upload_file_streamed(
                    cover_item,
                    cover_dest,
                    max_bytes=settings.MAX_COVER_SIZE_BYTES,
                    too_large_detail="Обложка больше 10 МБ",
                )
        elif isinstance(cover_item, str) and cover_item.strip():
            cover_val = cover_item.strip()
            if cover_val.startswith("template:"):
                cover_template_str = cover_val
        elif meta.cover_bytes and len(meta.cover_bytes) <= settings.MAX_COVER_SIZE_BYTES:
            ext_map = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
            c_ext = ext_map.get(meta.cover_mime or "", ".jpg")
            cover_file_name = f"{current_user.id}_{uuid.uuid4().hex[:12]}{c_ext}"
            cover_dest = _get_covers_dir() / cover_file_name
            await asyncio.to_thread(cover_dest.write_bytes, meta.cover_bytes)

        user_upload = UserUpload(
            user_id=current_user.id,
            filename=unique_filename,
            original_name=orig_name,
            title=final_title,
            artist=final_artist,
            file_type=detected_format,
            file_size_bytes=file_size_bytes,
            duration_seconds=duration_sec,
            cover_file=cover_file_name,
            cover_template=cover_template_str,
            is_edited=False,
        )
        db.add(user_upload)
        await db.commit()
        await db.refresh(user_upload)
    except Exception:
        _remove_file_if_exists(dest_path)
        if cover_dest is not None:
            _remove_file_if_exists(cover_dest)
        raise

    return _upload_to_user_file_read(user_upload)


@router.get("/{upload_id}", response_model=UserFileRead)
async def get_upload(
    upload_id: int,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserFileRead:
    """Get metadata for a specific uploaded track."""
    assert current_user.id is not None
    upload = await _get_owned_upload(db, current_user.id, upload_id)
    return _upload_to_user_file_read(upload)


@router.patch("/{upload_id}", response_model=UserFileRead)
async def edit_upload(
    upload_id: int,
    req: TrackEditRequest,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserFileRead:
    """Edit title and artist of an uploaded track."""
    assert current_user.id is not None
    upload = await _get_owned_upload(db, current_user.id, upload_id)

    new_title = req.title if req.title is not None else req.name
    if new_title is not None and new_title.strip():
        upload.title = new_title.strip()
        upload.is_edited = True

    if req.artist is not None:
        upload.artist = req.artist.strip() or "Моя музыка"
        upload.is_edited = True

    db.add(upload)
    await db.commit()
    await db.refresh(upload)

    return _upload_to_user_file_read(upload)


@router.put("/{upload_id}/cover", response_model=UserFileRead)
async def update_upload_cover(
    upload_id: int,
    request: Request,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserFileRead:
    """Set or replace the cover image or cover template for an uploaded track."""
    assert current_user.id is not None
    upload = await _get_owned_upload(db, current_user.id, upload_id)

    content_type = request.headers.get("content-type", "")

    # Handle JSON payload {"cover": "template:3"}
    if content_type.startswith("application/json"):
        try:
            body = await request.json()
            cover_val = str(body.get("cover", "")).strip() if isinstance(body, dict) else ""
        except (ValueError, TypeError):
            cover_val = ""

        if cover_val.startswith("template:"):
            old_cover_file = upload.cover_file
            upload.cover_file = None
            upload.cover_template = cover_val
            upload.is_edited = True
            db.add(upload)
            await db.commit()
            await db.refresh(upload)
            if old_cover_file:
                _remove_file_if_exists(_get_covers_dir() / old_cover_file)
            return _upload_to_user_file_read(upload)
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Ожидается шаблонная обложка в формате 'template:<номер>'",
            )

    # Handle multipart/form-data
    form = await request.form()
    file_item: Any = form.get("file")
    cover_item: Any = form.get("cover")

    if hasattr(file_item, "filename") and getattr(file_item, "filename", None):
        img_filename = str(file_item.filename)
        img_ext = Path(img_filename).suffix.lower()
        if img_ext not in ALLOWED_IMAGE_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Неподдерживаемый формат изображения {img_ext}. Допустимы: {', '.join(ALLOWED_IMAGE_EXTENSIONS)}",
            )

        old_cover_file = upload.cover_file
        new_cover_name = f"{current_user.id}_{uuid.uuid4().hex[:12]}{img_ext}"
        img_dest = _get_covers_dir() / new_cover_name
        await _save_upload_file_streamed(
            file_item,
            img_dest,
            max_bytes=settings.MAX_COVER_SIZE_BYTES,
            too_large_detail="Обложка больше 10 МБ",
        )

        try:
            upload.cover_file = new_cover_name
            upload.cover_template = None
            upload.is_edited = True
            db.add(upload)
            await db.commit()
            await db.refresh(upload)
        except Exception:
            _remove_file_if_exists(img_dest)
            raise

        if old_cover_file:
            _remove_file_if_exists(_get_covers_dir() / old_cover_file)
        return _upload_to_user_file_read(upload)

    elif isinstance(cover_item, str) and cover_item.strip().startswith("template:"):
        old_cover_file = upload.cover_file
        upload.cover_file = None
        upload.cover_template = cover_item.strip()
        upload.is_edited = True
        db.add(upload)
        await db.commit()
        await db.refresh(upload)
        if old_cover_file:
            _remove_file_if_exists(_get_covers_dir() / old_cover_file)
        return _upload_to_user_file_read(upload)

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Необходимо передать файл изображения в поле 'file' или шаблон в поле 'cover'",
    )


@router.delete("/{upload_id}/cover", response_model=UserFileRead)
async def delete_upload_cover(
    upload_id: int,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserFileRead:
    """Remove cover image or template from an uploaded track."""
    assert current_user.id is not None
    upload = await _get_owned_upload(db, current_user.id, upload_id)

    old_cover_file = upload.cover_file
    upload.cover_file = None
    upload.cover_template = None
    upload.is_edited = True
    db.add(upload)
    await db.commit()
    await db.refresh(upload)

    if old_cover_file:
        _remove_file_if_exists(_get_covers_dir() / old_cover_file)

    return _upload_to_user_file_read(upload)


@router.delete("/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_upload(
    upload_id: int,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    """Delete an uploaded track and its files from disk and database."""
    assert current_user.id is not None
    upload = await _get_owned_upload(db, current_user.id, upload_id)

    audio_path = settings.upload_dir_path / upload.filename
    cover_path = _get_covers_dir() / upload.cover_file if upload.cover_file else None

    await db.exec(
        delete(UserTrackTrim).where(
            col(UserTrackTrim.user_id) == current_user.id,
            col(UserTrackTrim.service) == Service.LOCAL.value,
            col(UserTrackTrim.service_id) == str(upload_id),
        )
    )
    await db.exec(
        delete(UserPlaylistTrack).where(
            col(UserPlaylistTrack.playlist_id).in_(
                select(UserPlaylist.id).where(UserPlaylist.user_id == current_user.id)
            ),
            col(UserPlaylistTrack.service) == Service.LOCAL.value,
            col(UserPlaylistTrack.service_id) == str(upload_id),
        )
    )
    await db.exec(
        delete(UserLike).where(
            col(UserLike.user_id) == current_user.id,
            col(UserLike.service) == Service.LOCAL.value,
            col(UserLike.service_id) == str(upload_id),
        )
    )
    await db.exec(
        delete(UserListeningHistory).where(
            col(UserListeningHistory.user_id) == current_user.id,
            col(UserListeningHistory.service) == Service.LOCAL.value,
            col(UserListeningHistory.service_id) == str(upload_id),
        )
    )
    await db.delete(upload)
    await db.commit()

    _remove_file_if_exists(audio_path)
    if cover_path is not None:
        _remove_file_if_exists(cover_path)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _authorize_upload_access(
    upload: UserUpload,
    sig: str | None,
    token: str | None,
    access_token_cookie: str | None,
    current_user: User | None,
) -> None:
    if sig and verify_stream_signature(upload.id or 0, upload.user_id, sig):
        return
    if current_user and current_user.id == upload.user_id:
        return
    for raw_token in (token, access_token_cookie):
        if not raw_token:
            continue
        with contextlib.suppress(HTTPException, ValueError, TypeError):
            payload = decode_token(raw_token)
            if payload.get("type") == "access" and int(payload.get("sub", 0)) == upload.user_id:
                return
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Необходима авторизация или действительная подпись для доступа к файлу",
    )


@router.get("/{upload_id}/stream")
async def stream_upload_audio(
    upload_id: int,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    sig: str | None = Query(None, description="HMAC stream signature for unauthenticated HTML5 audio playback"),
    token: str | None = Query(None, description="Optional JWT access token via query string"),
    access_token_cookie: str | None = Cookie(None, alias="access_token"),
    current_user: Annotated[User | None, Depends(get_optional_current_user)] = None,
):
    """Streams audio file with HTTP Range (206 Partial Content) support.

    Accepts:
    1. Signed URL (?sig=...)
    2. Query string access token (?token=...)
    3. Authorization: Bearer <token>
    4. Cookie (access_token=...)
    """
    stmt = select(UserUpload).where(UserUpload.id == upload_id)
    res = await db.exec(stmt)
    upload = res.first()
    if not upload:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Аудиозапись не найдена",
        )

    _authorize_upload_access(upload, sig, token, access_token_cookie, current_user)

    audio_path = settings.upload_dir_path / upload.filename
    if not audio_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Файл на диске не найден",
        )

    return range_stream_response(
        audio_path,
        request,
        filename=f"{upload.title}.{upload.file_type.lower()}",
    )


@router.get("/{upload_id}/cover")
async def get_upload_cover(
    upload_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    sig: str | None = Query(None, description="HMAC signature for cover access"),
    token: str | None = Query(None, description="Optional JWT access token via query string"),
    access_token_cookie: str | None = Cookie(None, alias="access_token"),
    current_user: Annotated[User | None, Depends(get_optional_current_user)] = None,
) -> FileResponse:
    """Serve the cover image for an uploaded track."""
    stmt = select(UserUpload).where(UserUpload.id == upload_id)
    res = await db.exec(stmt)
    upload = res.first()
    if not upload or not upload.cover_file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Обложка не найдена",
        )

    _authorize_upload_access(upload, sig, token, access_token_cookie, current_user)

    cover_path = _get_covers_dir() / upload.cover_file
    if not cover_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Файл обложки на диске не найден",
        )

    content_type, _ = mimetypes.guess_type(str(cover_path))
    return FileResponse(cover_path, media_type=content_type or "image/jpeg")
