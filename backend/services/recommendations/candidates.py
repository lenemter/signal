from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.tracks import (
    TrackRecord,
    build_tracks_from_records,
    get_user_adapter,
    persist_refreshed_adapter,
)
from app.models.like import UserLike
from app.models.playlist import UserPlaylist, UserPlaylistTrack
from app.models.service_account import UserServiceAccount
from app.models.user import User
from app.schemas.music import TrackRead
from services.music.aggregator import aggregator
from services.music.base import BaseMusicAdapter
from services.music.dto import SearchType, Service, TrackDTO
from services.recommendations.profile import SeedTrack, UserTasteProfile

logger = logging.getLogger(__name__)

_YTM_TO_SPOTIFY_TTL = 1800.0
_SPOTIFY_RESOLVE_TTL = 3600.0
_ytm_to_spotify_cache: dict[str, tuple[float, list[TrackDTO]]] = {}
_spotify_resolve_cache: dict[str, tuple[float, TrackDTO | None]] = {}


def clear_recommendation_bridge_caches() -> None:
    _ytm_to_spotify_cache.clear()
    _spotify_resolve_cache.clear()


class CandidateSource(StrEnum):
    SIMILAR_TRACK = "similar_track"
    PERSONAL_FEED = "personal_feed"
    ARTIST_SEARCH = "artist_search"
    CO_OCCURRENCE = "co_occurrence"


@dataclass(slots=True)
class CandidateTrack:
    track: TrackRead
    source: CandidateSource
    extra_score: float = 0.0


def _dto_to_track_read(dto: TrackDTO, liked_keys: set[tuple[str, str]]) -> TrackRead:
    data = dto.to_frontend_dict()
    if (dto.service.value, dto.service_id) in liked_keys:
        data["liked"] = True
    return TrackRead(**data)


async def _load_user_adapters(
    db: AsyncSession,
    user: User,
) -> dict[Service, BaseMusicAdapter]:
    assert user.id is not None
    stmt = select(UserServiceAccount).where(
        UserServiceAccount.user_id == user.id,
        UserServiceAccount.is_active == True,
    )
    accounts = list((await db.exec(stmt)).all())
    adapters: dict[Service, BaseMusicAdapter] = {}
    for acc in accounts:
        adapter = await get_user_adapter(db, user, acc.service)
        if adapter is not None:
            adapters[acc.service] = adapter
    return adapters


def _active_external_services(user_adapters: dict[Service, BaseMusicAdapter]) -> list[Service]:
    connected: list[Service] = [s for s in user_adapters if s != Service.LOCAL]
    return connected or [Service.YOUTUBE]


async def _resolve_track_on_spotify(
    spotify_adapter: BaseMusicAdapter,
    artist: str,
    title: str,
    semaphore: asyncio.Semaphore,
) -> TrackDTO | None:
    cache_key = f"{artist.casefold().strip()}::{title.casefold().strip()}"
    now = time.monotonic()
    cached = _spotify_resolve_cache.get(cache_key)
    if cached and (now - cached[0]) < _SPOTIFY_RESOLVE_TTL:
        return cached[1]

    query = f"{artist} {title}".strip()
    if not query:
        return None
    async with semaphore:
        try:
            res = await asyncio.wait_for(
                asyncio.to_thread(spotify_adapter.search, query, frozenset({SearchType.TRACK}), 1, 0),
                timeout=8.0,
            )
            matched = res.tracks[0] if res.tracks else None
            if len(_spotify_resolve_cache) >= 1000:
                _spotify_resolve_cache.clear()
            _spotify_resolve_cache[cache_key] = (time.monotonic(), matched)
            return matched
        except Exception as exc:  # noqa: BLE001
            logger.debug("Spotify resolve failed for %r: %s", query, exc)
            return None


async def _expand_via_ytm_for_spotify(
    seed: SeedTrack,
    spotify_adapter: BaseMusicAdapter,
    *,
    limit: int = 12,
) -> list[TrackDTO]:
    """Use public YouTube Music radio as the similarity graph, then resolve tracks in Spotify."""
    query = f"{seed.artist} {seed.title}".strip()
    if not query:
        return []

    seed_cache_key = f"{seed.service.value}:{seed.service_id or query.casefold()}"
    now = time.monotonic()
    cached = _ytm_to_spotify_cache.get(seed_cache_key)
    if cached and (now - cached[0]) < _YTM_TO_SPOTIFY_TTL:
        return list(cached[1])[:limit]

    ytm_adapter = aggregator.get_adapter(Service.YOUTUBE)
    if ytm_adapter is None:
        return []

    try:
        ytm_search = await asyncio.wait_for(
            asyncio.to_thread(ytm_adapter.search, query, frozenset({SearchType.TRACK}), 1, 0),
            timeout=8.0,
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("YTM seed lookup failed for %r: %s", query, exc)
        return []

    if not ytm_search.tracks:
        return []

    ytm_seed_id = ytm_search.tracks[0].service_id
    ytm_similar = await aggregator.get_similar_tracks(
        Service.YOUTUBE,
        ytm_seed_id,
        limit=min(limit + 6, 20),
        adapter=ytm_adapter,
    )
    if not ytm_similar:
        return []

    seed_artist_norm = seed.artist.casefold().strip()
    seed_title_norm = seed.title.casefold().strip()
    picked: list[TrackDTO] = []
    artist_counts: dict[str, int] = {}

    # Prefer diverse artists different from the seed artist first, then allow up to 2 per artist
    for t in ytm_similar:
        if t.title.casefold().strip() == seed_title_norm and any(
            a.casefold().strip() == seed_artist_norm for a in t.artists
        ):
            continue
        primary_artist = (t.artists[0] if t.artists else "").casefold().strip()
        max_for_artist = 1 if primary_artist == seed_artist_norm else 2
        if primary_artist and artist_counts.get(primary_artist, 0) >= max_for_artist:
            continue
        if primary_artist:
            artist_counts[primary_artist] = artist_counts.get(primary_artist, 0) + 1
        picked.append(t)
        if len(picked) >= min(8, limit):
            break

    if not picked:
        return []

    semaphore = asyncio.Semaphore(3)
    resolved_list = await asyncio.gather(
        *(
            _resolve_track_on_spotify(
                spotify_adapter,
                t.artists[0] if t.artists else "",
                t.title,
                semaphore,
            )
            for t in picked
        ),
        return_exceptions=True,
    )

    out: list[TrackDTO] = []
    seen_ids: set[str] = {seed.service_id} if seed.service == Service.SPOTIFY and seed.service_id else set()
    for item in resolved_list:
        if isinstance(item, BaseException) or item is None:
            continue
        if item.service_id in seen_ids or not item.is_playable:
            continue
        seen_ids.add(item.service_id)
        out.append(item)

    if out:
        if len(_ytm_to_spotify_cache) >= 300:
            _ytm_to_spotify_cache.clear()
        _ytm_to_spotify_cache[seed_cache_key] = (time.monotonic(), out)
    return out[:limit]


async def _expand_seed_track(
    seed: SeedTrack,
    user_adapters: dict[Service, BaseMusicAdapter],
    liked_keys: set[tuple[str, str]],
    limit: int = 12,
) -> list[CandidateTrack]:
    """Expand a seed track via its native service or cross-service search fallback."""
    active_services = _active_external_services(user_adapters)

    target_service = seed.service
    target_id = seed.service_id

    if target_service == Service.LOCAL:
        query = f"{seed.artist} {seed.title}".strip()
        if not query:
            return []
        search_res = await aggregator.search(
            query=query,
            services=active_services,
            types=frozenset({SearchType.TRACK}),
            limit_per_service=1,
            user_adapters=user_adapters or None,
        )
        if not search_res.tracks:
            return []
        matched = search_res.tracks[0]
        target_service = matched.service
        target_id = matched.service_id

    dtos: list[TrackDTO] = []
    if target_service == Service.SPOTIFY and Service.SPOTIFY in active_services:
        spotify_adapter = user_adapters.get(Service.SPOTIFY)
        if spotify_adapter is not None:
            dtos = await _expand_via_ytm_for_spotify(seed, spotify_adapter, limit=limit)
    if target_service in active_services and len(dtos) < 3:
        fallback_dtos = await aggregator.get_similar_tracks(
            target_service,
            target_id,
            limit=limit,
            adapter=user_adapters.get(target_service),
        )
        seen = {(d.service, d.service_id) for d in dtos}
        dtos.extend(d for d in fallback_dtos if (d.service, d.service_id) not in seen)

    unique_artists = {
        a.casefold().strip()
        for d in dtos
        for a in (d.artists or ())
        if a and a.strip()
    }
    needs_cross_service = (not dtos) or (len(unique_artists) < 2)
    if needs_cross_service and target_service != Service.LOCAL:
        query = f"{seed.artist} {seed.title}".strip()
        fallback_services = [s for s in active_services if s != target_service]
        if query and fallback_services:
            search_res = await aggregator.search(
                query=query,
                services=fallback_services,
                types=frozenset({SearchType.TRACK}),
                limit_per_service=1,
                user_adapters=user_adapters or None,
            )
            if search_res.tracks:
                matched = search_res.tracks[0]
                if matched.service in active_services:
                    extra_dtos = await aggregator.get_similar_tracks(
                        matched.service,
                        matched.service_id,
                        limit=limit,
                        adapter=user_adapters.get(matched.service),
                    )
                    if extra_dtos:
                        seen = {(d.service, d.service_id) for d in dtos}
                        dtos.extend(d for d in extra_dtos if (d.service, d.service_id) not in seen)
    return [
        CandidateTrack(
            track=_dto_to_track_read(dto, liked_keys),
            source=CandidateSource.SIMILAR_TRACK,
            extra_score=min(seed.weight, 5.0) * 0.25,
        )
        for dto in dtos
        if dto.is_playable
    ]


async def _fetch_personal_feeds(
    user_adapters: dict[Service, BaseMusicAdapter],
    liked_keys: set[tuple[str, str]],
    limit_per_service: int = 20,
) -> list[CandidateTrack]:
    tasks = [
        aggregator.get_personal_recommendations(srv, limit=limit_per_service, adapter=adapter)
        for srv, adapter in user_adapters.items()
        if srv != Service.LOCAL
    ]
    if not tasks:
        return []
    results = await asyncio.gather(*tasks, return_exceptions=True)
    out: list[CandidateTrack] = []
    for res in results:
        if isinstance(res, BaseException):
            continue
        for dto in res:
            if dto.is_playable:
                out.append(
                    CandidateTrack(
                        track=_dto_to_track_read(dto, liked_keys),
                        source=CandidateSource.PERSONAL_FEED,
                    )
                )
    return out


async def _fetch_artist_search_candidates(
    artists: list[str],
    user_adapters: dict[Service, BaseMusicAdapter],
    liked_keys: set[tuple[str, str]],
    limit_per_artist: int = 8,
) -> list[CandidateTrack]:
    active_services = _active_external_services(user_adapters)
    if not artists or not active_services:
        return []
    tasks = [
        aggregator.search(
            query=artist,
            services=active_services,
            types=frozenset({SearchType.TRACK}),
            limit_per_service=limit_per_artist,
            user_adapters=user_adapters or None,
        )
        for artist in artists
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    out: list[CandidateTrack] = []
    for res in results:
        if isinstance(res, BaseException):
            continue
        for dto in res.tracks:
            if dto.is_playable:
                out.append(
                    CandidateTrack(
                        track=_dto_to_track_read(dto, liked_keys),
                        source=CandidateSource.ARTIST_SEARCH,
                    )
                )
    return out


async def _fetch_co_occurrence_candidates(
    db: AsyncSession,
    profile: UserTasteProfile,
    *,
    allowed_services: set[Service] | None = None,
    limit: int = 30,
) -> list[CandidateTrack]:
    """Find tracks from other users who share likes/playlist items with the current user."""
    if not profile.known_keys:
        return []

    seed_sids = [s.service_id for s in profile.seed_tracks if s.service_id]
    other_sids = [sid for _, sid in profile.known_keys if sid not in seed_sids]
    known_sids = (seed_sids + other_sids)[:50]
    if not known_sids:
        return []

    peer_likes = list(
        (
            await db.exec(
                select(UserLike.user_id, UserLike.service, UserLike.service_id)
                .where(
                    UserLike.user_id != profile.user_id,
                    col(UserLike.service_id).in_(known_sids),
                )
                .limit(100)
            )
        ).all()
    )
    peer_counts: dict[int, int] = {}
    for uid, srv, sid in peer_likes:
        if (srv, sid) in profile.known_keys:
            peer_counts[uid] = peer_counts.get(uid, 0) + 1

    # Require at least 2 overlapping tracks when possible, else take top peers
    strong_peers = [uid for uid, cnt in peer_counts.items() if cnt >= 2]
    target_peers = strong_peers[:10] if strong_peers else sorted(
        peer_counts, key=lambda u: peer_counts[u], reverse=True
    )[:5]
    if not target_peers:
        return []

    candidate_likes = list(
        (
            await db.exec(
                select(UserLike)
                .where(col(UserLike.user_id).in_(target_peers))
                .limit(limit * 2)
            )
        ).all()
    )
    candidate_pl = list(
        (
            await db.exec(
                select(UserPlaylistTrack)
                .join(UserPlaylist, UserPlaylistTrack.playlist_id == UserPlaylist.id)  # type: ignore[arg-type]
                .where(col(UserPlaylist.user_id).in_(target_peers))
                .limit(limit * 2)
            )
        ).all()
    )

    records: list[TrackRecord] = []
    overlap_scores: dict[tuple[str, str], float] = {}
    peer_records: list[TrackRecord] = [*candidate_likes, *candidate_pl]
    for row in peer_records:
        if allowed_services is not None and row.service not in allowed_services:
            continue
        key = (row.service.value, row.service_id)
        if key in profile.known_keys or key in profile.disliked_keys:
            continue
        if key not in overlap_scores:
            records.append(row)
        overlap_scores[key] = overlap_scores.get(key, 0.0) + 0.5

    if not records:
        return []

    track_reads = await build_tracks_from_records(db, profile.user_id, records[:limit])
    return [
        CandidateTrack(
            track=tr,
            source=CandidateSource.CO_OCCURRENCE,
            extra_score=min(overlap_scores.get((tr.service, tr.service_id), 0.5), 3.0),
        )
        for tr in track_reads
    ]


async def gather_candidates(
    db: AsyncSession,
    user: User,
    profile: UserTasteProfile,
    *,
    explicit_seed: SeedTrack | None = None,
    compact_next: bool = False,
) -> list[CandidateTrack]:
    """Gather recommendation candidates from external services and local co-occurrence."""
    user_adapters = await _load_user_adapters(db, user)
    try:
        if compact_next and explicit_seed is not None:
            extra_seeds = [
                s
                for s in profile.seed_tracks
                if (s.service, s.service_id) != (explicit_seed.service, explicit_seed.service_id)
            ][:2]
            seeds = [explicit_seed, *extra_seeds]
            tasks: list[Any] = [
                _expand_seed_track(seed, user_adapters, profile.liked_keys, limit=12)
                for seed in seeds
            ]
        else:
            seeds = [explicit_seed] if explicit_seed is not None else profile.seed_tracks[:3]
            seed_tasks = [
                _expand_seed_track(seed, user_adapters, profile.liked_keys, limit=12)
                for seed in seeds
            ]
            top_artists = profile.top_artists(limit=2)
            tasks = [
                _fetch_personal_feeds(user_adapters, profile.liked_keys, limit_per_service=20),
                _fetch_artist_search_candidates(top_artists, user_adapters, profile.liked_keys, limit_per_artist=8),
                *seed_tasks,
            ]

        all_results = await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        for srv, adapter in user_adapters.items():
            if user.id is not None:
                try:
                    await persist_refreshed_adapter(db, user.id, srv, adapter)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Failed to persist refreshed credentials for %s: %s", srv.value, exc)
            close_fn = getattr(adapter, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Failed to close adapter: %s", exc)

    candidates: list[CandidateTrack] = []
    for res in all_results:
        if isinstance(res, BaseException):
            logger.warning("Candidate source failed: %s", res)
            continue
        candidates.extend(res)

    allowed_services = set(_active_external_services(user_adapters)) | {Service.LOCAL}
    co_occ = await _fetch_co_occurrence_candidates(
        db,
        profile,
        allowed_services=allowed_services,
        limit=30,
    )
    candidates.extend(co_occ)
    return candidates
