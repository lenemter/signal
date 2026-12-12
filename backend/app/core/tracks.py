from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any, Protocol

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.streaming import create_service_stream_signature, create_stream_signature
from app.models.like import UserLike, UserServiceFavorite
from app.models.service_account import UserServiceAccount
from app.models.upload import UserUpload
from app.models.user import User
from app.schemas.common import ServiceId
from app.schemas.music import PlaybackInfo, TrackRead
from app.schemas.playlist import TrackRef
from services.music.aggregator import aggregator
from services.music.base import BaseMusicAdapter
from services.music.dto import SERVICE_CODE_MAP, Service, stable_numeric_id
from services.music.local import LocalFilesAdapter, LocalUpload

logger = logging.getLogger(__name__)


class TrackRecord(Protocol):
    service: Service
    service_id: str
    title: str
    artist: str
    cover: str | None
    duration: int


def get_source_code(service: Service | str) -> str:
    try:
        srv = Service(service)
        return SERVICE_CODE_MAP.get(srv, srv.value.upper()[:2])
    except ValueError:
        return str(service).upper()[:2]


async def get_user_liked_keys(db: AsyncSession, user_id: int | None) -> set[tuple[str, str]]:
    """Return set of (service, service_id) liked by user in local database."""
    if not user_id:
        return set()
    stmt = select(UserLike.service, UserLike.service_id).where(UserLike.user_id == user_id)
    res = await db.exec(stmt)
    keys = {(str(s), sid) for s, sid in res.all()}
    stmt_svc = select(UserServiceFavorite.service, UserServiceFavorite.service_id).where(
        UserServiceFavorite.user_id == user_id,
        UserServiceFavorite.unliked == False,
    )
    res_svc = await db.exec(stmt_svc)
    keys.update((str(s), sid) for s, sid in res_svc.all())
    return keys


def yandex_proxy_url(service: Service | str, service_id: ServiceId, user_id: int | None) -> str | None:
    if service != Service.YANDEX:
        return None
    url = f"/api/music/tracks/{service}/{service_id}/stream"
    if user_id:
        sig = create_service_stream_signature(str(service), service_id, user_id)
        url = f"{url}?u={user_id}&sig={sig}"
    return url


def decrypt_service_account(acc: UserServiceAccount) -> SimpleNamespace:
    """Return a lightweight credentials object with decrypted token/extra_data."""
    return SimpleNamespace(
        service=acc.service,
        token=decrypt_secret(acc.token),
        extra_data=decrypt_secret(acc.extra_data),
        account_id=acc.account_id,
    )


async def get_local_adapter(db: AsyncSession, user: User | None) -> LocalFilesAdapter | None:
    if not user or not user.id:
        return None
    res = await db.exec(select(UserUpload).where(UserUpload.user_id == user.id))
    items = []
    for u in res.all():
        sig = create_stream_signature(u.id or 0, u.user_id)
        cover = u.cover_template or (f"/api/uploads/{u.id}/cover?sig={sig}" if u.cover_file else None)
        items.append(
            LocalUpload(
                id=u.id or 0,
                title=u.title,
                artist=u.artist,
                duration_seconds=u.duration_seconds,
                audio_url=f"/api/uploads/{u.id}/stream?sig={sig}",
                cover=cover,
            )
        )
    return LocalFilesAdapter(items)


async def get_user_adapter(
    db: AsyncSession,
    user: User | None,
    service: Service,
) -> BaseMusicAdapter | None:
    """Adapter with the user's own credentials (full tracks instead of previews), if the service is linked."""
    if not user or not user.id:
        return None
    if service == Service.LOCAL:
        return await get_local_adapter(db, user)
    stmt = select(UserServiceAccount).where(
        UserServiceAccount.user_id == user.id,
        UserServiceAccount.service == service,
    )
    res = await db.exec(stmt)
    acc = res.first()
    if not acc or not acc.is_active or not (acc.token or acc.extra_data):
        return None
    return aggregator.create_user_adapter(
        service,
        token=decrypt_secret(acc.token),
        extra_data=decrypt_secret(acc.extra_data),
    )


async def persist_refreshed_adapter(
    db: AsyncSession,
    user_id: int,
    service: Service,
    adapter: BaseMusicAdapter,
) -> None:
    """Persist refreshed OAuth credentials (e.g. Spotify) back to UserServiceAccount."""
    pop_fn = getattr(adapter, "pop_refreshed_credentials", None)
    if not callable(pop_fn):
        return
    creds = pop_fn()
    if not creds:
        return
    new_token, new_refresh_token, new_expires_at = creds
    stmt = select(UserServiceAccount).where(
        UserServiceAccount.user_id == user_id,
        UserServiceAccount.service == service,
    )
    acc = (await db.exec(stmt)).first()
    if not acc:
        return

    extra: dict[str, Any] = {}
    raw_extra = decrypt_secret(acc.extra_data)
    if raw_extra:
        try:
            parsed = json.loads(raw_extra)
            if isinstance(parsed, dict):
                extra = parsed
        except json.JSONDecodeError:
            extra = {}

    if new_refresh_token:
        extra["refresh_token"] = new_refresh_token
        acc.refresh_token = encrypt_secret(new_refresh_token)
    if new_expires_at is not None:
        extra["expires_at"] = new_expires_at
    acc.token = encrypt_secret(new_token)
    acc.extra_data = encrypt_secret(json.dumps(extra))
    db.add(acc)
    await db.commit()


async def resolve_track_snapshot(
    db: AsyncSession,
    user: User,
    ref: TrackRef,
    *,
    adapter: BaseMusicAdapter | None = None,
    use_provided_adapter: bool = False,
) -> tuple[Service, str, str, str, str | None, int]:
    """Resolve missing track metadata from the service adapter before saving a snapshot."""
    srv = ref.service
    sid = ref.service_id

    title = ref.title.strip() if ref.title and ref.title.strip() else None
    artist = ref.artist.strip() if ref.artist and ref.artist.strip() else None
    cover = ref.cover.strip() if ref.cover and ref.cover.strip() else None
    duration = ref.duration if ref.duration is not None else 0

    if not title or not artist or not cover or not duration:
        try:
            user_adapter = adapter if use_provided_adapter else await get_user_adapter(db, user, srv)
            t_dto = await aggregator.get_track(srv, sid, adapter=user_adapter)
            if t_dto:
                title = title or t_dto.title
                artist = artist or t_dto.artist_display
                cover = cover or (str(t_dto.artwork_url) if t_dto.artwork_url else None)
                duration = duration or t_dto.duration_seconds
        except Exception as e:  # noqa: BLE001
            logger.warning("Could not fetch metadata for track %s:%s: %s", srv, sid, e)

    return (
        srv,
        sid,
        (title or f"Track {sid}")[:255],
        (artist or "Неизвестный исполнитель")[:255],
        cover[:1000] if cover else None,
        max(0, duration),
    )


async def build_tracks_from_records(
    db: AsyncSession,
    user_id: int,
    rows: Sequence[TrackRecord],
    *,
    force_liked: bool | None = None,
) -> list[TrackRead]:
    """Convert stored track snapshot rows into TrackRead objects, enriching local uploads and Yandex streams."""
    if not rows:
        return []

    liked_keys = set() if force_liked is not None else await get_user_liked_keys(db, user_id)

    local_ids = [
        int(r.service_id)
        for r in rows
        if r.service == Service.LOCAL.value and r.service_id.isdigit()
    ]
    local_uploads: dict[int, UserUpload] = {}
    if local_ids:
        up_res = await db.exec(
            select(UserUpload).where(
                UserUpload.user_id == user_id,
                col(UserUpload.id).in_(local_ids),
            )
        )
        local_uploads = {u.id: u for u in up_res.all() if u.id is not None}

    tracks_out: list[TrackRead] = []
    for row in rows:
        srv = row.service
        key = f"{srv.value}:{row.service_id}"
        numeric_id = stable_numeric_id(key)
        source_code = get_source_code(srv)
        is_liked = force_liked if force_liked is not None else (srv.value, row.service_id) in liked_keys

        stream_url: str | None = None
        cover = row.cover or ""
        title = row.title
        artist = row.artist
        duration = row.duration
        is_playable = True

        if srv == Service.LOCAL and row.service_id.isdigit():
            upload = local_uploads.get(int(row.service_id))
            if upload and upload.id is not None:
                sig = create_stream_signature(upload.id, upload.user_id)
                stream_url = f"/api/uploads/{upload.id}/stream?sig={sig}"
                cover = upload.cover_template or (
                    f"/api/uploads/{upload.id}/cover?sig={sig}" if upload.cover_file else cover
                )
                title = upload.title
                artist = upload.artist
                duration = upload.duration_seconds
            else:
                is_playable = False
        elif srv == Service.YANDEX:
            stream_url = yandex_proxy_url(srv, row.service_id, user_id)

        external_url: str | None = None
        if srv == Service.YOUTUBE:
            external_url = f"https://music.youtube.com/watch?v={row.service_id}"
        elif srv == Service.SPOTIFY:
            external_url = f"https://open.spotify.com/track/{row.service_id}"
        elif srv == Service.YANDEX:
            parts = row.service_id.split(":", 1)
            if len(parts) == 2 and parts[0] and parts[1]:
                yandex_track_id, yandex_album_id = parts
                external_url = f"https://music.yandex.ru/album/{yandex_album_id}/track/{yandex_track_id}"
            elif parts[0]:
                external_url = f"https://music.yandex.ru/track/{parts[0]}"
        elif srv == Service.VK:
            external_url = row.service_id
        elif srv == Service.LOCAL:
            pass
        else:
            logger.warning(f"Service {srv} is not yet available")

        tracks_out.append(
            TrackRead(
                id=numeric_id,
                track_key=key,
                service=srv.value,
                service_id=row.service_id,
                title=title,
                artist=artist,
                artists=[artist] if artist else [],
                cover=cover,
                artwork_url=cover or None,
                duration=duration,
                duration_ms=duration * 1000,
                sources=[source_code],
                source=source_code,
                is_playable=is_playable,
                liked=is_liked,
                direct_audio_url=stream_url,
                stream_url=stream_url,
                external_url=external_url,
                playback=PlaybackInfo(
                    kind="direct_url",
                    ref=stream_url,
                    direct_audio_url=stream_url,
                )
                if stream_url
                else None,
            )
        )

    return tracks_out
