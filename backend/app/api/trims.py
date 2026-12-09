from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.deps import get_current_active_user
from app.database import get_db
from app.models.trim import UserTrackTrim
from app.models.user import User
from app.schemas.common import ServiceId, ServiceName
from app.schemas.trim import TrackTrimRead, TrackTrimRequest

router = APIRouter(prefix="/api/trims", tags=["trims"])


def _serialize_trim(row: UserTrackTrim) -> TrackTrimRead:
    return TrackTrimRead(
        track_key=f"{row.service}:{row.service_id}",
        service=row.service,
        service_id=row.service_id,
        start=row.start_seconds,
        end=row.end_seconds,
        updated_at=row.updated_at,
    )


async def _update_existing_trim(
    db: AsyncSession,
    existing: UserTrackTrim,
    start: float,
    end: float,
    updated_at: datetime,
) -> TrackTrimRead:
    existing.start_seconds = start
    existing.end_seconds = end
    existing.updated_at = updated_at
    db.add(existing)
    await db.commit()
    await db.refresh(existing)
    return _serialize_trim(existing)


@router.get("", response_model=list[TrackTrimRead])
async def list_trims(
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[TrackTrimRead]:
    """Return all saved track trims for the current user."""
    assert current_user.id is not None
    stmt = (
        select(UserTrackTrim)
        .where(UserTrackTrim.user_id == current_user.id)
        .order_by(UserTrackTrim.updated_at.desc(), UserTrackTrim.id.desc())  # type: ignore[attr-defined,union-attr]
    )
    rows = list((await db.exec(stmt)).all())
    return [_serialize_trim(row) for row in rows]


@router.put("/{service}/{service_id}", response_model=TrackTrimRead)
async def upsert_trim(
    service: ServiceName,
    service_id: ServiceId,
    req: TrackTrimRequest,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TrackTrimRead:
    """Create or update a playback trim for a track."""
    assert current_user.id is not None
    now = datetime.now(UTC)

    stmt = select(UserTrackTrim).where(
        UserTrackTrim.user_id == current_user.id,
        UserTrackTrim.service == service,
        UserTrackTrim.service_id == service_id,
    )
    existing = (await db.exec(stmt)).first()
    if existing:
        return await _update_existing_trim(db, existing, req.start, req.end, now)

    entry = UserTrackTrim(
        user_id=current_user.id,
        service=service,
        service_id=service_id,
        start_seconds=req.start,
        end_seconds=req.end,
        updated_at=now,
    )
    db.add(entry)
    try:
        await db.commit()
        await db.refresh(entry)
        return _serialize_trim(entry)
    except IntegrityError:
        await db.rollback()
        existing = (await db.exec(stmt)).first()
        if not existing:
            raise
        return await _update_existing_trim(db, existing, req.start, req.end, now)


@router.delete("/{service}/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_trim(
    service: ServiceName,
    service_id: ServiceId,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    """Remove a saved playback trim for a track (idempotent)."""
    assert current_user.id is not None

    stmt = select(UserTrackTrim).where(
        UserTrackTrim.user_id == current_user.id,
        UserTrackTrim.service == service,
        UserTrackTrim.service_id == service_id,
    )
    existing = (await db.exec(stmt)).first()
    if existing:
        await db.delete(existing)
        await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
