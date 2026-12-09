from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import delete
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.deps import get_current_active_user
from app.core.tracks import build_tracks_from_records, resolve_track_snapshot
from app.database import get_db
from app.models.history import UserListeningHistory, UserPlaylistHistory
from app.models.recommendation import UserTrackSignal, UserWaveCache
from app.models.user import User
from app.schemas.common import ServiceId, ServiceName
from app.schemas.history import PlaylistPlayRead, PlaylistPlayRequest
from app.schemas.music import TrackRead
from app.schemas.playlist import TrackRef

router = APIRouter(prefix="/api/history", tags=["history"])

MAX_HISTORY = 100


@router.get("/tracks", response_model=list[TrackRead])
async def get_listening_history(
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=100),
) -> list[TrackRead]:
    """Return the user's recent listening history ordered from newest to oldest."""
    assert current_user.id is not None
    stmt = (
        select(UserListeningHistory)
        .where(UserListeningHistory.user_id == current_user.id)
        .order_by(UserListeningHistory.played_at.desc(), UserListeningHistory.id.desc())  # type: ignore[attr-defined,union-attr]
        .offset(offset)
        .limit(limit)
    )
    rows = list((await db.exec(stmt)).all())
    return await build_tracks_from_records(db, current_user.id, rows)


@router.post("/tracks", status_code=status.HTTP_204_NO_CONTENT)
async def record_track_play(
    ref: TrackRef,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    """Record a track play in the user's listening history (deduplicated, capped at 100)."""
    assert current_user.id is not None
    srv, sid, title, artist, cover, duration = await resolve_track_snapshot(db, current_user, ref)
    now = datetime.now(UTC)

    existing_stmt = select(UserListeningHistory).where(
        UserListeningHistory.user_id == current_user.id,
        UserListeningHistory.service == srv,
        UserListeningHistory.service_id == sid,
    )
    existing = (await db.exec(existing_stmt)).first()
    if existing:
        existing.title = title
        existing.artist = artist
        existing.cover = cover
        existing.duration = duration
        existing.played_at = now
        db.add(existing)
    else:
        db.add(
            UserListeningHistory(
                user_id=current_user.id,
                service=srv,
                service_id=sid,
                title=title,
                artist=artist,
                cover=cover,
                duration=duration,
                played_at=now,
            )
        )

    await db.flush()

    overflow_stmt = (
        select(UserListeningHistory.id)
        .where(UserListeningHistory.user_id == current_user.id)
        .order_by(UserListeningHistory.played_at.desc(), UserListeningHistory.id.desc())  # type: ignore[attr-defined,union-attr]
        .offset(MAX_HISTORY)
    )
    overflow_ids = [row_id for row_id in (await db.exec(overflow_stmt)).all() if row_id is not None]
    if overflow_ids:
        await db.exec(
            delete(UserListeningHistory).where(col(UserListeningHistory.id).in_(overflow_ids))
        )

    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/tracks/{service}/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_track_from_history(
    service: ServiceName,
    service_id: ServiceId,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    """Remove a track from listening history and clear its recommendation signals and wave cache."""
    assert current_user.id is not None
    await db.exec(
        delete(UserListeningHistory).where(
            col(UserListeningHistory.user_id) == current_user.id,
            col(UserListeningHistory.service) == service,
            col(UserListeningHistory.service_id) == service_id,
        )
    )
    await db.exec(
        delete(UserTrackSignal).where(
            col(UserTrackSignal.user_id) == current_user.id,
            col(UserTrackSignal.service) == service,
            col(UserTrackSignal.service_id) == service_id,
        )
    )
    await db.exec(
        delete(UserWaveCache).where(col(UserWaveCache.user_id) == current_user.id)
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/tracks", status_code=status.HTTP_204_NO_CONTENT)
async def clear_listening_history(
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    """Clear all listening history, non-dislike track signals, and cached wave."""
    assert current_user.id is not None
    await db.exec(
        delete(UserListeningHistory).where(col(UserListeningHistory.user_id) == current_user.id)
    )
    await db.exec(
        delete(UserTrackSignal).where(
            col(UserTrackSignal.user_id) == current_user.id,
            col(UserTrackSignal.disliked) == False,
        )
    )
    await db.exec(
        delete(UserWaveCache).where(col(UserWaveCache.user_id) == current_user.id)
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/playlists", response_model=list[PlaylistPlayRead])
async def get_playlist_plays(
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[PlaylistPlayRead]:
    """Return last-played timestamps for playlists."""
    assert current_user.id is not None
    stmt = (
        select(UserPlaylistHistory)
        .where(UserPlaylistHistory.user_id == current_user.id)
        .order_by(UserPlaylistHistory.played_at.desc(), UserPlaylistHistory.id.desc())  # type: ignore[attr-defined,union-attr]
    )
    rows = list((await db.exec(stmt)).all())
    return [PlaylistPlayRead(playlist_id=row.playlist_key, played_at=row.played_at) for row in rows]


@router.post("/playlists", response_model=PlaylistPlayRead)
async def record_playlist_play(
    req: PlaylistPlayRequest,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> PlaylistPlayRead:
    """Record or update the last-played timestamp for a playlist."""
    assert current_user.id is not None
    playlist_key = req.playlist_id.strip()
    if not playlist_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Не указан идентификатор плейлиста",
        )

    now = datetime.now(UTC)
    stmt = select(UserPlaylistHistory).where(
        UserPlaylistHistory.user_id == current_user.id,
        UserPlaylistHistory.playlist_key == playlist_key,
    )
    existing = (await db.exec(stmt)).first()
    if existing:
        existing.played_at = now
        db.add(existing)
        await db.commit()
        await db.refresh(existing)
        return PlaylistPlayRead(playlist_id=existing.playlist_key, played_at=existing.played_at)

    entry = UserPlaylistHistory(
        user_id=current_user.id,
        playlist_key=playlist_key,
        played_at=now,
    )
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return PlaylistPlayRead(playlist_id=entry.playlist_key, played_at=entry.played_at)
