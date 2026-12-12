from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.tracks import TrackRecord, build_tracks_from_records
from app.models.history import UserListeningHistory
from app.models.like import UserLike, UserServiceFavorite
from app.models.playlist import UserPlaylist, UserPlaylistTrack
from app.models.recommendation import UserTrackSignal
from app.models.service_account import UserServiceAccount
from app.schemas.music import TrackRead
from services.music.dto import Service

WEIGHT_LIKE = 3.0
WEIGHT_PLAYLIST = 2.5
WEIGHT_HISTORY_BASE = 1.0
WEIGHT_COMPLETE = 1.5
WEIGHT_SKIP = -1.5
RECENCY_HALF_LIFE_DAYS = 14.0
RECENT_COOLDOWN_HOURS = 48


def normalize_text(value: str) -> str:
    return " ".join(value.lower().strip().split())


def split_artists(artist_display: str) -> list[str]:
    if not artist_display:
        return []
    parts = [p.strip() for p in artist_display.split(",")]
    return [p for p in parts if p and normalize_text(p) != "неизвестный исполнитель"]


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def _parse_iso_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _recency_decay(dt: datetime, now: datetime) -> float:
    age_days = max(0.0, (now - _ensure_utc(dt)).total_seconds() / 86400.0)
    return math.exp(-math.log(2.0) * age_days / RECENCY_HALF_LIFE_DAYS)


@dataclass(slots=True)
class SeedTrack:
    service: Service
    service_id: str
    title: str
    artist: str
    weight: float


@dataclass(slots=True)
class UserTasteProfile:
    user_id: int
    artist_weights: dict[str, float] = field(default_factory=dict)
    seed_tracks: list[SeedTrack] = field(default_factory=list)
    disliked_keys: set[tuple[str, str]] = field(default_factory=set)
    recent_keys: set[tuple[str, str]] = field(default_factory=set)
    known_keys: set[tuple[str, str]] = field(default_factory=set)
    liked_keys: set[tuple[str, str]] = field(default_factory=set)
    fallback_pool: list[TrackRead] = field(default_factory=list)

    def top_artists(self, limit: int = 3) -> list[str]:
        sorted_artists = sorted(
            ((name, w) for name, w in self.artist_weights.items() if w > 0),
            key=lambda item: item[1],
            reverse=True,
        )
        return [name for name, _ in sorted_artists[:limit]]


async def build_user_taste_profile(
    db: AsyncSession,
    user_id: int,
    *,
    now: datetime | None = None,
) -> UserTasteProfile:
    """Aggregate likes, playlists, listening history, and implicit signals into a taste profile."""
    current_time = now or datetime.now(UTC)
    cooldown_cutoff = current_time - timedelta(hours=RECENT_COOLDOWN_HOURS)

    likes = list(
        (
            await db.exec(
                select(UserLike)
                .where(UserLike.user_id == user_id)
                .order_by(UserLike.created_at.desc())  # type: ignore[attr-defined]
                .limit(500)
            )
        ).all()
    )
    service_favorites = list(
        (
            await db.exec(
                select(UserServiceFavorite)
                .where(
                    UserServiceFavorite.user_id == user_id,
                    UserServiceFavorite.unliked == False,
                )
                .order_by(UserServiceFavorite.position.asc())  # type: ignore[attr-defined]
                .limit(300)
            )
        ).all()
    )
    history = list(
        (
            await db.exec(
                select(UserListeningHistory)
                .where(UserListeningHistory.user_id == user_id)
                .order_by(UserListeningHistory.played_at.desc())  # type: ignore[attr-defined]
                .limit(500)
            )
        ).all()
    )
    playlist_tracks = list(
        (
            await db.exec(
                select(UserPlaylistTrack)
                .join(UserPlaylist, UserPlaylistTrack.playlist_id == UserPlaylist.id)  # type: ignore[arg-type]
                .where(UserPlaylist.user_id == user_id)
                .order_by(UserPlaylistTrack.created_at.desc())  # type: ignore[attr-defined]
                .limit(500)
            )
        ).all()
    )
    recent_signals = list(
        (
            await db.exec(
                select(UserTrackSignal)
                .where(UserTrackSignal.user_id == user_id)
                .order_by(UserTrackSignal.last_event_at.desc())  # type: ignore[attr-defined]
                .limit(500)
            )
        ).all()
    )
    disliked_signals = list(
        (
            await db.exec(
                select(UserTrackSignal).where(
                    UserTrackSignal.user_id == user_id,
                    UserTrackSignal.disliked == True,
                )
            )
        ).all()
    )
    seen_signal_keys = {(s.service, s.service_id) for s in recent_signals}
    signals = recent_signals + [
        s for s in disliked_signals if (s.service, s.service_id) not in seen_signal_keys
    ]

    profile = UserTasteProfile(user_id=user_id)
    track_scores: dict[tuple[str, str], tuple[Service, str, str, str, float]] = {}

    def _add_artist_weight(artist_str: str, delta: float) -> None:
        for name in split_artists(artist_str):
            norm = normalize_text(name)
            if norm:
                profile.artist_weights[norm] = profile.artist_weights.get(norm, 0.0) + delta

    def _add_track_weight(
        srv: Service,
        sid: str,
        title: str,
        artist: str,
        delta: float,
    ) -> None:
        key = (srv.value, sid)
        prev = track_scores.get(key)
        if prev:
            _, _, p_title, p_artist, p_score = prev
            track_scores[key] = (
                srv,
                sid,
                title or p_title,
                artist or p_artist,
                p_score + delta,
            )
        else:
            track_scores[key] = (srv, sid, title, artist, delta)

    for like_row in likes:
        key = (like_row.service.value, like_row.service_id)
        profile.liked_keys.add(key)
        profile.known_keys.add(key)
        w = WEIGHT_LIKE * _recency_decay(like_row.created_at, current_time)
        _add_artist_weight(like_row.artist, w)
        _add_track_weight(like_row.service, like_row.service_id, like_row.title, like_row.artist, w)

    for fav_row in service_favorites:
        key = (fav_row.service.value, fav_row.service_id)
        if key in profile.liked_keys:
            continue
        profile.liked_keys.add(key)
        profile.known_keys.add(key)
        added_dt = _parse_iso_datetime(fav_row.added_at)
        decay = _recency_decay(added_dt, current_time) if added_dt else max(0.4, 0.9 - fav_row.position * 0.005)
        w = WEIGHT_LIKE * decay
        _add_artist_weight(fav_row.artist, w)
        _add_track_weight(fav_row.service, fav_row.service_id, fav_row.title, fav_row.artist, w)

    for pl_row in playlist_tracks:
        key = (pl_row.service.value, pl_row.service_id)
        profile.known_keys.add(key)
        w = WEIGHT_PLAYLIST * _recency_decay(pl_row.created_at, current_time)
        _add_artist_weight(pl_row.artist, w)
        _add_track_weight(pl_row.service, pl_row.service_id, pl_row.title, pl_row.artist, w)

    for hist_row in history:
        key = (hist_row.service.value, hist_row.service_id)
        profile.known_keys.add(key)
        if _ensure_utc(hist_row.played_at) >= cooldown_cutoff:
            profile.recent_keys.add(key)
        w = WEIGHT_HISTORY_BASE * _recency_decay(hist_row.played_at, current_time)
        _add_artist_weight(hist_row.artist, w)
        _add_track_weight(hist_row.service, hist_row.service_id, hist_row.title, hist_row.artist, w)

    for sig in signals:
        key = (sig.service.value, sig.service_id)
        if sig.disliked:
            profile.disliked_keys.add(key)
            _add_artist_weight(sig.artist, -2.0)
            continue
        delta = sig.complete_count * WEIGHT_COMPLETE + sig.skip_count * WEIGHT_SKIP
        if delta != 0.0:
            decay = _recency_decay(sig.last_event_at, current_time)
            _add_artist_weight(sig.artist, delta * decay)
            _add_track_weight(sig.service, sig.service_id, sig.title, sig.artist, delta * decay)

    seeds: list[SeedTrack] = []
    for key, (srv, sid, title, artist, score) in track_scores.items():
        if key in profile.disliked_keys or score <= 0:
            continue
        seeds.append(SeedTrack(service=srv, service_id=sid, title=title, artist=artist, weight=score))
    seeds.sort(key=lambda s: s.weight, reverse=True)
    profile.seed_tracks = seeds[:10]

    # Build fallback pool from user's own non-disliked records for currently active services
    active_accounts = list(
        (
            await db.exec(
                select(UserServiceAccount).where(
                    UserServiceAccount.user_id == user_id,
                    UserServiceAccount.is_active == True,
                )
            )
        ).all()
    )
    connected_external = {
        acc.service
        for acc in active_accounts
        if acc.service != Service.LOCAL and (acc.token or acc.extra_data)
    }
    allowed_services = (connected_external or {Service.YOUTUBE}) | {Service.LOCAL}

    fallback_records: list[TrackRecord] = []
    seen_fallback: set[tuple[str, str]] = set()
    all_records: list[TrackRecord] = [*likes, *service_favorites, *playlist_tracks, *history]
    for rec in all_records:
        if rec.service not in allowed_services:
            continue
        key = (rec.service.value, rec.service_id)
        if key in profile.disliked_keys or key in seen_fallback:
            continue
        seen_fallback.add(key)
        fallback_records.append(rec)

    if fallback_records:
        profile.fallback_pool = await build_tracks_from_records(
            db,
            user_id,
            fallback_records[:60],
        )

    return profile
