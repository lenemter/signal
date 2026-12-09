from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.deps import get_current_active_user
from app.core.tracks import get_user_adapter, get_user_liked_keys
from app.database import get_db
from app.models.user import User
from app.schemas.common import ServiceId, ServiceName
from app.schemas.music import TrackRead
from app.schemas.recommendation import (
    RecommendationFeedbackRequest,
    RecommendationFeedbackResponse,
    WaveNextResponse,
    WaveResponse,
)
from services.music.aggregator import aggregator
from services.recommendations.service import (
    get_daily_wave,
    get_next_wave_tracks,
    record_feedback,
)

router = APIRouter(prefix="/api/recommendations", tags=["recommendations"])


def _parse_exclude_keys(raw_exclude: list[str] | None) -> set[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()
    if not raw_exclude:
        return keys
    for item in raw_exclude:
        if ":" in item:
            srv, sid = item.split(":", 1)
            if srv and sid:
                keys.add((srv.strip().lower(), sid.strip()))
    return keys


@router.get("/wave", response_model=WaveResponse)
async def get_my_wave(
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(30, ge=1, le=100),
    refresh: bool = Query(False),
) -> WaveResponse:
    """Return the user's personalized daily wave ('Моя волна')."""
    return await get_daily_wave(db, current_user, limit=limit, refresh=refresh)


@router.get("/next", response_model=WaveNextResponse)
async def get_wave_next(
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(15, ge=1, le=50),
    exclude: Annotated[list[str] | None, Query()] = None,
    seed_service: Annotated[ServiceName | None, Query()] = None,
    seed_service_id: Annotated[str | None, Query()] = None,
) -> WaveNextResponse:
    """Return the next batch of recommended tracks for endless wave playback."""
    exclude_keys = _parse_exclude_keys(exclude)
    tracks = await get_next_wave_tracks(
        db,
        current_user,
        exclude_keys=exclude_keys,
        seed_service=seed_service,
        seed_service_id=seed_service_id,
        limit=limit,
    )
    return WaveNextResponse(tracks=tracks)


@router.get("/similar/{service}/{service_id}", response_model=list[TrackRead])
async def get_similar_tracks_endpoint(
    service: ServiceName,
    service_id: ServiceId,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(20, ge=1, le=50),
) -> list[TrackRead]:
    """Return tracks similar to a given track using service adapters."""
    user_adapter = await get_user_adapter(db, current_user, service)
    dtos = await aggregator.get_similar_tracks(
        service,
        service_id,
        limit=limit,
        adapter=user_adapter,
    )
    liked_keys = await get_user_liked_keys(db, current_user.id)
    out: list[TrackRead] = []
    for dto in dtos:
        data = dto.to_frontend_dict()
        if (dto.service.value, dto.service_id) in liked_keys:
            data["liked"] = True
        out.append(TrackRead(**data))
    return out


@router.post("/feedback", response_model=RecommendationFeedbackResponse)
async def submit_recommendation_feedback(
    req: RecommendationFeedbackRequest,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> RecommendationFeedbackResponse:
    """Record implicit or explicit feedback (play_start, play_complete, skip, dislike, undislike)."""
    signal = await record_feedback(db, current_user, req)
    return RecommendationFeedbackResponse(
        service=signal.service.value,
        service_id=signal.service_id,
        play_count=signal.play_count,
        complete_count=signal.complete_count,
        skip_count=signal.skip_count,
        disliked=signal.disliked,
    )
