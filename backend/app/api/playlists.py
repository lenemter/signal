from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import delete, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.deps import get_current_active_user
from app.core.tracks import (
    build_tracks_from_records,
    get_user_adapter,
    resolve_track_snapshot,
)
from app.database import get_db
from app.models.history import UserPlaylistHistory
from app.models.playlist import UserPlaylist, UserPlaylistTrack
from app.models.user import User
from app.schemas.common import ServiceId, ServiceName
from app.schemas.music import TrackRead
from app.schemas.playlist import (
    PlaylistCreateRequest,
    PlaylistUpdateRequest,
    TrackRef,
    UserPlaylistRead,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/playlists", tags=["playlists"])

RESERVED_PLAYLIST_NAME = "понравившиеся"


def _normalize_playlist_name(raw_name: str) -> tuple[str, str]:
    """Trim playlist name, reject empty or reserved names, and return (clean, normalized)."""
    cleaned = raw_name.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Название плейлиста не может быть пустым",
        )
    normalized = cleaned.casefold()
    if normalized == RESERVED_PLAYLIST_NAME:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Название «Понравившиеся» зарезервировано",
        )
    return cleaned, normalized


async def _ensure_unique_name(
    db: AsyncSession,
    user_id: int,
    cleaned_name: str,
    normalized_name: str,
    exclude_playlist_id: int | None = None,
) -> None:
    stmt = select(UserPlaylist).where(
        UserPlaylist.user_id == user_id,
        UserPlaylist.normalized_name == normalized_name,
    )
    if exclude_playlist_id is not None:
        stmt = stmt.where(UserPlaylist.id != exclude_playlist_id)
    res = await db.exec(stmt)
    if res.first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Плейлист «{cleaned_name}» уже существует",
        )


async def _get_owned_playlist(
    db: AsyncSession,
    user_id: int,
    playlist_id: int,
) -> UserPlaylist:
    stmt = select(UserPlaylist).where(
        UserPlaylist.id == playlist_id,
        UserPlaylist.user_id == user_id,
    )
    res = await db.exec(stmt)
    playlist = res.first()
    if not playlist:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Плейлист не найден",
        )
    return playlist


def _serialize_playlist(
    playlist: UserPlaylist,
    tracks: list[UserPlaylistTrack],
) -> UserPlaylistRead:
    assert playlist.id is not None
    covers: list[str] = []
    total_duration = 0
    for tr in tracks:
        total_duration += tr.duration
        if tr.cover and len(covers) < 4:
            covers.append(tr.cover)

    return UserPlaylistRead(
        id=playlist.id,
        name=playlist.name,
        tracks_count=len(tracks),
        duration=total_duration,
        covers=covers,
        created_at=playlist.created_at,
        updated_at=playlist.updated_at,
    )


async def _build_playlist_read(
    db: AsyncSession,
    playlist: UserPlaylist,
) -> UserPlaylistRead:
    assert playlist.id is not None
    stmt = (
        select(UserPlaylistTrack)
        .where(UserPlaylistTrack.playlist_id == playlist.id)
        .order_by(UserPlaylistTrack.position.asc(), UserPlaylistTrack.id.asc())  # type: ignore[attr-defined,union-attr]
    )
    res = await db.exec(stmt)
    tracks = list(res.all())
    return _serialize_playlist(playlist, tracks)


@router.get("", response_model=list[UserPlaylistRead])
async def list_playlists(
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[UserPlaylistRead]:
    """List user's custom playlists with track count, total duration, and up to 4 cover URLs."""
    assert current_user.id is not None
    stmt = (
        select(UserPlaylist)
        .where(UserPlaylist.user_id == current_user.id)
        .order_by(UserPlaylist.created_at.desc(), UserPlaylist.id.desc())  # type: ignore[attr-defined,union-attr]
    )
    res = await db.exec(stmt)
    playlists = list(res.all())
    if not playlists:
        return []

    playlist_ids = [p.id for p in playlists if p.id is not None]

    stats_stmt = (
        select(
            UserPlaylistTrack.playlist_id,
            func.count(col(UserPlaylistTrack.id)),
            func.coalesce(func.sum(col(UserPlaylistTrack.duration)), 0),
        )
        .where(col(UserPlaylistTrack.playlist_id).in_(playlist_ids))
        .group_by(col(UserPlaylistTrack.playlist_id))
    )
    stats_by_playlist: dict[int, tuple[int, int]] = {
        pid: (int(cnt), int(dur))
        for pid, cnt, dur in (await db.exec(stats_stmt)).all()
    }

    rn = (
        func.row_number()
        .over(
            partition_by=col(UserPlaylistTrack.playlist_id),
            order_by=(
                col(UserPlaylistTrack.position).asc(),
                col(UserPlaylistTrack.id).asc(),
            ),
        )
        .label("rn")
    )
    covers_subq = (
        select(
            col(UserPlaylistTrack.playlist_id).label("playlist_id"),
            col(UserPlaylistTrack.cover).label("cover"),
            rn,
        )
        .where(
            col(UserPlaylistTrack.playlist_id).in_(playlist_ids),
            col(UserPlaylistTrack.cover).is_not(None),
            col(UserPlaylistTrack.cover) != "",
        )
        .subquery()
    )
    covers_stmt = (
        select(covers_subq.c.playlist_id, covers_subq.c.cover)
        .where(covers_subq.c.rn <= 4)
        .order_by(covers_subq.c.playlist_id.asc(), covers_subq.c.rn.asc())
    )
    covers_by_playlist: dict[int, list[str]] = {}
    for pid, cover in (await db.exec(covers_stmt)).all():
        if cover:
            covers_by_playlist.setdefault(pid, []).append(cover)

    result: list[UserPlaylistRead] = []
    for p in playlists:
        assert p.id is not None
        cnt, total_dur = stats_by_playlist.get(p.id, (0, 0))
        result.append(
            UserPlaylistRead(
                id=p.id,
                name=p.name,
                tracks_count=cnt,
                duration=total_dur,
                covers=covers_by_playlist.get(p.id, []),
                created_at=p.created_at,
                updated_at=p.updated_at,
            )
        )
    return result


@router.post("", response_model=UserPlaylistRead, status_code=status.HTTP_201_CREATED)
async def create_playlist(
    req: PlaylistCreateRequest,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserPlaylistRead:
    """Create a new custom playlist for the current user."""
    assert current_user.id is not None
    cleaned_name, normalized_name = _normalize_playlist_name(req.name)
    await _ensure_unique_name(db, current_user.id, cleaned_name, normalized_name)

    playlist = UserPlaylist(
        user_id=current_user.id,
        name=cleaned_name,
        normalized_name=normalized_name,
    )
    db.add(playlist)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Плейлист «{cleaned_name}» уже существует",
        ) from exc
    assert playlist.id is not None

    unique_refs: list[TrackRef] = []
    seen_keys: set[tuple[str, str]] = set()
    for ref in req.tracks:
        key = (ref.service.value, ref.service_id)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        unique_refs.append(ref)

    if unique_refs:
        services_needing_lookup = {
            ref.service
            for ref in unique_refs
            if not (
                ref.title and ref.title.strip()
                and ref.artist and ref.artist.strip()
                and ref.cover and ref.cover.strip()
                and ref.duration
            )
        }
        adapters = {
            srv: await get_user_adapter(db, current_user, srv)
            for srv in services_needing_lookup
        }
        snapshots = await asyncio.gather(
            *(
                resolve_track_snapshot(
                    db,
                    current_user,
                    ref,
                    adapter=adapters.get(ref.service),
                    use_provided_adapter=True,
                )
                for ref in unique_refs
            )
        )
        for position, (srv, sid, title, artist, cover, duration) in enumerate(snapshots):
            db.add(
                UserPlaylistTrack(
                    playlist_id=playlist.id,
                    position=position,
                    service=srv,
                    service_id=sid,
                    title=title,
                    artist=artist,
                    cover=cover,
                    duration=duration,
                )
            )

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Плейлист «{cleaned_name}» уже существует",
        ) from exc
    await db.refresh(playlist)
    return await _build_playlist_read(db, playlist)


@router.patch("/{playlist_id}", response_model=UserPlaylistRead)
async def rename_playlist(
    playlist_id: int,
    req: PlaylistUpdateRequest,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserPlaylistRead:
    """Rename a user's custom playlist."""
    assert current_user.id is not None
    playlist = await _get_owned_playlist(db, current_user.id, playlist_id)
    cleaned_name, normalized_name = _normalize_playlist_name(req.name)
    await _ensure_unique_name(
        db,
        current_user.id,
        cleaned_name,
        normalized_name,
        exclude_playlist_id=playlist_id,
    )

    playlist.name = cleaned_name
    playlist.normalized_name = normalized_name
    playlist.updated_at = datetime.now(UTC)
    db.add(playlist)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Плейлист «{cleaned_name}» уже существует",
        ) from exc
    await db.refresh(playlist)
    return await _build_playlist_read(db, playlist)


@router.delete("/{playlist_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_playlist(
    playlist_id: int,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    """Delete a user's custom playlist and all its tracks."""
    assert current_user.id is not None
    playlist = await _get_owned_playlist(db, current_user.id, playlist_id)
    await db.exec(delete(UserPlaylistTrack).where(col(UserPlaylistTrack.playlist_id) == playlist_id))
    await db.exec(
        delete(UserPlaylistHistory).where(
            col(UserPlaylistHistory.user_id) == current_user.id,
            col(UserPlaylistHistory.playlist_key) == f"user:{playlist_id}",
        )
    )
    await db.delete(playlist)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{playlist_id}/tracks", response_model=list[TrackRead])
async def get_playlist_tracks(
    playlist_id: int,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
) -> list[TrackRead]:
    """Get tracks of a user's custom playlist in order of addition."""
    assert current_user.id is not None
    await _get_owned_playlist(db, current_user.id, playlist_id)

    stmt = (
        select(UserPlaylistTrack)
        .where(UserPlaylistTrack.playlist_id == playlist_id)
        .order_by(UserPlaylistTrack.position.asc(), UserPlaylistTrack.id.asc())  # type: ignore[attr-defined,union-attr]
        .offset(offset)
        .limit(limit)
    )
    res = await db.exec(stmt)
    rows = list(res.all())
    return await build_tracks_from_records(db, current_user.id, rows)


@router.post("/{playlist_id}/tracks", response_model=UserPlaylistRead)
async def add_track_to_playlist(
    playlist_id: int,
    ref: TrackRef,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserPlaylistRead:
    """Add a track to a user's custom playlist (idempotent)."""
    assert current_user.id is not None
    playlist = await _get_owned_playlist(db, current_user.id, playlist_id)

    existing_stmt = select(UserPlaylistTrack).where(
        UserPlaylistTrack.playlist_id == playlist_id,
        UserPlaylistTrack.service == ref.service,
        UserPlaylistTrack.service_id == ref.service_id,
    )
    existing_res = await db.exec(existing_stmt)
    if existing_res.first():
        return await _build_playlist_read(db, playlist)

    _, _, title, artist, cover, duration = await resolve_track_snapshot(db, current_user, ref)

    max_pos_stmt = select(func.max(UserPlaylistTrack.position)).where(
        UserPlaylistTrack.playlist_id == playlist_id
    )
    max_pos_res = await db.exec(max_pos_stmt)
    max_pos = max_pos_res.first()
    next_pos = (max_pos + 1) if max_pos is not None else 0

    db.add(
        UserPlaylistTrack(
            playlist_id=playlist_id,
            position=next_pos,
            service=ref.service,
            service_id=ref.service_id,
            title=title,
            artist=artist,
            cover=cover,
            duration=duration,
        )
    )
    user_id = current_user.id
    assert user_id is not None
    playlist.updated_at = datetime.now(UTC)
    db.add(playlist)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        playlist = await _get_owned_playlist(db, user_id, playlist_id)
        return await _build_playlist_read(db, playlist)
    await db.refresh(playlist)
    return await _build_playlist_read(db, playlist)


@router.delete("/{playlist_id}/tracks/{service}/{service_id}", response_model=UserPlaylistRead)
async def remove_track_from_playlist(
    playlist_id: int,
    service: ServiceName,
    service_id: ServiceId,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserPlaylistRead:
    """Remove a track from a user's custom playlist."""
    assert current_user.id is not None
    playlist = await _get_owned_playlist(db, current_user.id, playlist_id)

    stmt = select(UserPlaylistTrack).where(
        UserPlaylistTrack.playlist_id == playlist_id,
        UserPlaylistTrack.service == service,
        UserPlaylistTrack.service_id == service_id,
    )
    res = await db.exec(stmt)
    track = res.first()
    if track:
        await db.delete(track)
        playlist.updated_at = datetime.now(UTC)
        db.add(playlist)
        await db.commit()
        await db.refresh(playlist)

    return await _build_playlist_read(db, playlist)
