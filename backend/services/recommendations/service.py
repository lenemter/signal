from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlmodel import delete, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.tracks import resolve_track_snapshot
from app.models.recommendation import UserTrackSignal, UserWaveCache
from app.models.user import User
from app.schemas.music import TrackRead
from app.schemas.playlist import TrackRef
from app.schemas.recommendation import (
    FeedbackAction,
    RecommendationFeedbackRequest,
    WaveResponse,
)
from services.music.dto import Service
from services.recommendations.candidates import gather_candidates
from services.recommendations.profile import SeedTrack, build_user_taste_profile
from services.recommendations.ranker import rank_and_mix

logger = logging.getLogger(__name__)


async def invalidate_wave_cache(db: AsyncSession, user_id: int) -> None:
    """Remove cached daily wave for a user so the next request rebuilds it."""
    await db.exec(delete(UserWaveCache).where(UserWaveCache.user_id == user_id))  # type: ignore[arg-type]


def _wave_title_for_hour(hour: int) -> str:
    if 5 <= hour < 12:
        return "Утренний эфир"
    if 12 <= hour < 17:
        return "Дневной эфир"
    if 17 <= hour < 22:
        return "Эфир на закате"
    return "Ночной эфир"


def _build_wave_description(tracks: list[TrackRead]) -> str:
    if not tracks:
        return "Поставьте лайки, соберите плейлист или послушайте пару треков — ваша персональная волна соберётся автоматически."
    sources = list(dict.fromkeys(t.source for t in tracks if t.source))
    src_part = f" Источники: {', '.join(sources)}." if sources else ""
    return f"Персональная волна на основе ваших вкусов и похожей музыки.{src_part}"


async def get_daily_wave(
    db: AsyncSession,
    user: User,
    *,
    limit: int = 30,
    refresh: bool = False,
    now: datetime | None = None,
) -> WaveResponse:
    """Return the user's personalized daily wave, using daily cache unless refresh=True."""
    assert user.id is not None
    current_time = now or datetime.now(UTC)
    today_iso = current_time.strftime("%Y-%m-%d")
    display_date = current_time.strftime("%d.%m")
    seed = current_time.strftime("%d.%m.%Y")

    cache_stmt = select(UserWaveCache).where(UserWaveCache.user_id == user.id)
    cached_row = (await db.exec(cache_stmt)).first()

    if not refresh and cached_row and cached_row.wave_date == today_iso:
        try:
            raw_list = json.loads(cached_row.tracks_json)
            if len(raw_list) >= limit or len(raw_list) < 30:
                tracks = [TrackRead(**item) for item in raw_list][:limit]
                if tracks:
                    total_duration = sum(max(0, t.duration) for t in tracks)
                    return WaveResponse(
                        seed=cached_row.seed,
                        date=display_date,
                        title=_wave_title_for_hour(current_time.hour),
                        description=_build_wave_description(tracks),
                        tracks=tracks,
                        duration=total_duration,
                        cached=True,
                    )
        except Exception as e:  # noqa: BLE001
            logger.warning("Failed to parse cached wave for user %s: %s", user.id, e)

    profile = await build_user_taste_profile(db, user.id, now=current_time)
    effective_seed = f"{seed}:{int(current_time.timestamp())}" if refresh else seed
    candidates = await gather_candidates(db, user, profile)
    cache_limit = max(limit, 30)
    all_tracks = rank_and_mix(
        candidates,
        profile,
        seed=effective_seed,
        limit=cache_limit,
        include_anchors=True,
    )
    tracks = all_tracks[:limit]

    serialized = json.dumps([t.model_dump() for t in all_tracks], ensure_ascii=False)
    if cached_row:
        cached_row.wave_date = today_iso
        cached_row.seed = effective_seed
        cached_row.tracks_json = serialized
        cached_row.updated_at = current_time
        db.add(cached_row)
    else:
        db.add(
            UserWaveCache(
                user_id=user.id,
                wave_date=today_iso,
                seed=effective_seed,
                tracks_json=serialized,
                updated_at=current_time,
            )
        )
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = (
            await db.exec(select(UserWaveCache).where(UserWaveCache.user_id == user.id))
        ).first()
        if existing:
            existing.wave_date = today_iso
            existing.seed = effective_seed
            existing.tracks_json = serialized
            existing.updated_at = current_time
            db.add(existing)
            await db.commit()

    total_duration = sum(max(0, t.duration) for t in tracks)
    return WaveResponse(
        seed=effective_seed,
        date=display_date,
        title=_wave_title_for_hour(current_time.hour),
        description=_build_wave_description(tracks),
        tracks=tracks,
        duration=total_duration,
        cached=False,
    )


async def get_next_wave_tracks(
    db: AsyncSession,
    user: User,
    *,
    exclude_keys: set[tuple[str, str]] | None = None,
    seed_service: Service | None = None,
    seed_service_id: str | None = None,
    limit: int = 15,
    now: datetime | None = None,
) -> list[TrackRead]:
    """Generate the next batch of tracks for endless wave playback."""
    assert user.id is not None
    current_time = now or datetime.now(UTC)
    profile = await build_user_taste_profile(db, user.id, now=current_time)

    explicit_seed: SeedTrack | None = None
    if seed_service and seed_service_id:
        seed_title = ""
        seed_artist = ""
        for item in profile.fallback_pool:
            if item.service == seed_service.value and item.service_id == seed_service_id:
                seed_title = item.title
                seed_artist = item.artist
                break
        if not seed_title and not seed_artist:
            for s in profile.seed_tracks:
                if s.service == seed_service and s.service_id == seed_service_id:
                    seed_title = s.title
                    seed_artist = s.artist
                    break
        explicit_seed = SeedTrack(
            service=seed_service,
            service_id=seed_service_id,
            title=seed_title,
            artist=seed_artist,
            weight=4.0,
        )

    candidates = await gather_candidates(
        db,
        user,
        profile,
        explicit_seed=explicit_seed,
        compact_next=(explicit_seed is not None),
    )
    dynamic_seed = f"next:{int(current_time.timestamp())}"
    return rank_and_mix(
        candidates,
        profile,
        seed=dynamic_seed,
        limit=limit,
        exclude_keys=exclude_keys,
        include_anchors=True,
    )


def _apply_feedback_to_signal(
    signal: UserTrackSignal,
    req: RecommendationFeedbackRequest,
    current_time: datetime,
) -> None:
    if req.title:
        signal.title = req.title
    if req.artist:
        signal.artist = req.artist
    signal.last_event_at = current_time

    if req.listened_ms > 0:
        signal.last_listened_ms = req.listened_ms
    if req.duration_ms > 0:
        signal.last_duration_ms = req.duration_ms

    if req.action == FeedbackAction.PLAY_START:
        signal.play_count += 1
    elif req.action == FeedbackAction.PLAY_COMPLETE:
        signal.complete_count += 1
    elif req.action == FeedbackAction.SKIP:
        signal.skip_count += 1
    elif req.action == FeedbackAction.DISLIKE:
        signal.disliked = True
    elif req.action == FeedbackAction.UNDISLIKE:
        signal.disliked = False


async def record_feedback(
    db: AsyncSession,
    user: User,
    req: RecommendationFeedbackRequest,
    *,
    now: datetime | None = None,
) -> UserTrackSignal:
    """Persist implicit/explicit track feedback and invalidate wave cache on dislike."""
    assert user.id is not None
    current_time = now or datetime.now(UTC)

    stmt = select(UserTrackSignal).where(
        UserTrackSignal.user_id == user.id,
        UserTrackSignal.service == req.service,
        UserTrackSignal.service_id == req.service_id,
    )
    signal = (await db.exec(stmt)).first()

    target_srv = req.service
    target_sid = req.service_id
    if signal is None:
        ref = TrackRef(
            service=req.service,
            service_id=req.service_id,
            title=req.title,
            artist=req.artist,
        )
        target_srv, target_sid, title, artist, _, _ = await resolve_track_snapshot(db, user, ref)
        # Re-check in case snapshot resolved to another key or was inserted concurrently
        signal = (
            await db.exec(
                select(UserTrackSignal).where(
                    UserTrackSignal.user_id == user.id,
                    UserTrackSignal.service == target_srv,
                    UserTrackSignal.service_id == target_sid,
                )
            )
        ).first()
        if signal is None:
            signal = UserTrackSignal(
                user_id=user.id,
                service=target_srv,
                service_id=target_sid,
                title=title,
                artist=artist,
                last_event_at=current_time,
            )

    _apply_feedback_to_signal(signal, req, current_time)
    db.add(signal)

    if req.action == FeedbackAction.DISLIKE:
        await invalidate_wave_cache(db, user.id)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = (
            await db.exec(
                select(UserTrackSignal).where(
                    UserTrackSignal.user_id == user.id,
                    UserTrackSignal.service == target_srv,
                    UserTrackSignal.service_id == target_sid,
                )
            )
        ).first()
        if existing is None:
            raise
        _apply_feedback_to_signal(existing, req, current_time)
        db.add(existing)
        if req.action == FeedbackAction.DISLIKE:
            await invalidate_wave_cache(db, user.id)
        await db.commit()
        signal = existing

    await db.refresh(signal)
    return signal
