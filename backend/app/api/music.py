import asyncio
import logging
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse, StreamingResponse
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.deps import get_current_active_user, get_optional_current_user
from app.config import settings
from app.core.crypto import decrypt_secret
from app.core.streaming import verify_service_stream_signature
from app.core.tracks import (
    build_tracks_from_records,
    decrypt_service_account,
    get_local_adapter,
    get_source_code,
    get_user_adapter,
    get_user_liked_keys,
    persist_refreshed_adapter,
    yandex_proxy_url,
)
from app.database import get_db
from app.models.like import UserLike, UserServiceFavorite, UserServiceFavoriteSync
from app.models.playlist import (
    HiddenServicePlaylist,
    UserSavedAlbum,
    UserServiceAlbumSync,
    UserServicePlaylist,
    UserServicePlaylistSync,
)
from app.models.service_account import UserServiceAccount
from app.models.user import User
from app.schemas.common import (
    SearchTypeSetParam,
    ServiceId,
    ServiceListParam,
    ServiceName,
)
from app.schemas.music import (
    AlbumRead,
    ArtistAlbumRead,
    ArtistAlbumSourceRead,
    ArtistProfileRead,
    ArtistRadioResponse,
    ArtistRead,
    ArtistSourceRead,
    LikeRequest,
    MusicSearchResponse,
    MyFavoritesResponse,
    MyPlaylistsResponse,
    PlaybackInfo,
    PlaylistRead,
    SaveAlbumRequest,
    ServiceErrorRead,
    TrackRead,
)
from services.music.aggregator import aggregator
from services.music.base import AdapterError, BaseMusicAdapter
from services.music.dto import (
    ErrorKind,
    PlaylistDTO,
    SearchType,
    Service,
    ServiceErrorDTO,
    TrackDTO,
    stable_numeric_id,
)
from services.music.local import LocalFilesAdapter
from services.recommendations.service import invalidate_wave_cache

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/music", tags=["music"])

_LIBRARY_CACHE_TTL = 60.0
_MAX_SYNC_ALBUMS = 1000
_LIKED_FAVORITES_CACHE: dict[
    tuple[int, str, tuple[tuple[str, str | None, str | None], ...]],
    tuple[float, int, list[TrackDTO]],
] = {}


async def _get_hidden_playlist_keys(
    db: AsyncSession, user_id: int | None
) -> set[tuple[str, str]]:
    """Return set of (service, service_id) hidden by user in local database."""
    if not user_id:
        return set()
    stmt = select(
        HiddenServicePlaylist.service, HiddenServicePlaylist.service_id
    ).where(HiddenServicePlaylist.user_id == user_id)
    res = await db.exec(stmt)
    return {(s, sid) for s, sid in res.all()}


@router.get("/search", response_model=MusicSearchResponse)
async def search_music(
    db: Annotated[AsyncSession, Depends(get_db)],
    q: str = Query(..., min_length=1, description="Search query string"),
    services: Annotated[
        ServiceListParam,
        Query(
            description="Comma-separated services: yandex,youtube,vk,spotify,soundcloud"
        ),
    ] = None,
    types: Annotated[
        SearchTypeSetParam,
        Query(description="Comma-separated types: track,album,artist,playlist"),
    ] = frozenset({SearchType.TRACK, SearchType.ALBUM}),
    limit: int = Query(
        settings.DEFAULT_SEARCH_LIMIT,
        ge=1,
        le=settings.MAX_SEARCH_LIMIT,
        description="Results limit per service",
    ),
    offset: int = Query(
        0,
        ge=0,
        le=1000,
        description="Pagination offset per service",
    ),
    current_user: Annotated[User | None, Depends(get_optional_current_user)] = None,
) -> MusicSearchResponse:
    """Search for tracks, albums, artists, and playlists across enabled music services."""
    target_services: list[Service] = list(services) if services else []
    user_adapters: dict[Service, BaseMusicAdapter] = {}

    if current_user and current_user.id:
        stmt = select(UserServiceAccount).where(
            UserServiceAccount.user_id == current_user.id
        )
        res = await db.exec(stmt)
        user_accounts = {acc.service: acc for acc in res.all()}

        # Build custom user adapters
        for s_enum, acc in user_accounts.items():
            if acc.is_active:
                adapter = aggregator.create_user_adapter(
                    s_enum,
                    token=decrypt_secret(acc.token),
                    extra_data=decrypt_secret(acc.extra_data),
                )
                if adapter:
                    user_adapters[s_enum] = adapter

        if not services and user_accounts:
            # Filter default services to those active in user settings
            target_services = [
                acc.service for acc in user_accounts.values() if acc.is_active
            ]

    local_adapter = await get_local_adapter(db, current_user)
    if local_adapter:
        user_adapters[Service.LOCAL] = local_adapter
        if target_services and not services:
            target_services.append(Service.LOCAL)

    # Query music services via aggregator
    agg_result = await aggregator.search(
        query=q,
        services=target_services or None,
        types=types,
        limit_per_service=limit,
        user_adapters=user_adapters or None,
        offset=offset,
    )

    liked_keys = await get_user_liked_keys(
        db, current_user.id if current_user else None
    )

    tracks_out: list[TrackRead] = []
    for track_item in agg_result.tracks:
        t_dict = track_item.to_frontend_dict()
        if (
            t_dict.get("service", "").lower(),
            str(t_dict.get("service_id", "")),
        ) in liked_keys:
            t_dict["liked"] = True
        tracks_out.append(TrackRead(**t_dict))
    albums_out = [AlbumRead(**alb.to_frontend_dict()) for alb in agg_result.albums]
    artists_out = [
        ArtistRead(
            service=a.service.value,
            service_id=a.service_id,
            name=a.name,
            genres=list(a.genres),
            cover=str(a.artwork_url) if a.artwork_url else None,
            artwork_url=str(a.artwork_url) if a.artwork_url else None,
            external_url=str(a.external_url) if a.external_url else None,
            sources=list(a.sources),
            source_keys=list(a.source_keys),
        )
        for a in agg_result.artists
    ]
    playlists_out = [PlaylistRead(**p.to_frontend_dict()) for p in agg_result.playlists]
    errors_out = [
        ServiceErrorRead(
            service=err.service.value,
            kind=err.kind.value,
            message=err.message,
            status_code=err.status_code,
        )
        for err in agg_result.errors
    ]

    return MusicSearchResponse(
        query=q,
        tracks=tracks_out,
        albums=albums_out,
        artists=artists_out,
        playlists=playlists_out,
        errors=errors_out,
        has_more=agg_result.has_more,
    )


def _service_playlist_to_read(
    row: UserServicePlaylist,
    hidden_keys: set[tuple[str, str]],
) -> PlaylistRead:
    key = f"{row.service.value}:{row.service_id}"
    return PlaylistRead(
        id=stable_numeric_id(key),
        service=row.service.value,
        service_id=row.service_id,
        name=row.title,
        title=row.title,
        cover=row.cover or "",
        artwork_url=row.cover,
        description=row.description,
        owner_name=row.owner_name,
        tracks_count=row.tracks_count,
        external_url=row.external_url,
        hidden=(row.service.value, row.service_id) in hidden_keys,
        tracks=None,
    )


async def _sync_user_service_playlists(
    db: AsyncSession,
    user_id: int,
    accounts: list[SimpleNamespace],
) -> list[ServiceErrorDTO]:
    """Sync user's external service playlists into local DB with TTL and persist refreshed OAuth tokens."""
    if not accounts:
        return []

    sync_stmt = select(UserServicePlaylistSync).where(
        UserServicePlaylistSync.user_id == user_id,
    )
    sync_rows = {row.service: row for row in (await db.exec(sync_stmt)).all()}
    now_dt = datetime.now(UTC)

    accounts_to_sync: list[SimpleNamespace] = []
    for acc in accounts:
        sync_row = sync_rows.get(acc.service)
        is_fresh = False
        if sync_row is not None:
            synced_at = sync_row.synced_at
            if synced_at.tzinfo is None:
                synced_at = synced_at.replace(tzinfo=UTC)
            is_fresh = (now_dt - synced_at).total_seconds() < _LIBRARY_CACHE_TTL
        if not is_fresh:
            accounts_to_sync.append(acc)

    if not accounts_to_sync:
        return []

    adapters_by_service: dict[Service, BaseMusicAdapter | None] = {
        acc.service: aggregator.create_user_adapter(
            acc.service,
            token=acc.token,
            extra_data=acc.extra_data,
        )
        for acc in accounts_to_sync
    }
    pls, errors = await aggregator.get_all_user_playlists(
        accounts_to_sync,
        adapters=adapters_by_service,
    )

    for acc in accounts_to_sync:
        adapter = adapters_by_service.get(acc.service)
        if adapter is not None:
            await persist_refreshed_adapter(db, user_id, acc.service, adapter)

    failed_services = {err.service for err in errors}
    pls_by_service: dict[Service, list[PlaylistDTO]] = {
        acc.service: [] for acc in accounts_to_sync if acc.service not in failed_services
    }
    for p in pls:
        if p.service in pls_by_service:
            pls_by_service[p.service].append(p)

    for srv, srv_pls in pls_by_service.items():
        await db.exec(
            delete(UserServicePlaylist).where(
                col(UserServicePlaylist.user_id) == user_id,
                col(UserServicePlaylist.service) == srv,
            )
        )
        seen_sids: set[str] = set()
        for pos, p in enumerate(srv_pls):
            if p.service_id in seen_sids:
                continue
            seen_sids.add(p.service_id)
            cover_val = str(p.artwork_url)[:1000] if p.artwork_url else None
            ext_url = str(p.external_url)[:1000] if p.external_url else None
            db.add(
                UserServicePlaylist(
                    user_id=user_id,
                    service=srv,
                    service_id=p.service_id[:255],
                    title=p.title[:255],
                    cover=cover_val,
                    description=p.description[:1000] if p.description else None,
                    owner_name=p.owner_name[:255] if p.owner_name else None,
                    tracks_count=p.tracks_count,
                    external_url=ext_url,
                    position=pos,
                )
            )

        sync_row = sync_rows.get(srv)
        if sync_row is None:
            db.add(
                UserServicePlaylistSync(
                    user_id=user_id,
                    service=srv,
                    synced_at=now_dt,
                )
            )
        else:
            sync_row.synced_at = now_dt
            db.add(sync_row)

        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            logger.warning(
                "Concurrent playlist sync conflict for user=%s service=%s",
                user_id,
                srv.value,
            )

    return errors


@router.get("/me/playlists", response_model=MyPlaylistsResponse)
async def get_my_playlists(
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> MyPlaylistsResponse:
    """Retrieve user's library playlists from all connected external services."""
    stmt = select(UserServiceAccount).where(
        UserServiceAccount.user_id == current_user.id,
        UserServiceAccount.is_active == True,
    )
    res = await db.exec(stmt)
    accounts = [decrypt_service_account(acc) for acc in res.all()]

    assert current_user.id is not None
    errors = await _sync_user_service_playlists(db, current_user.id, accounts)
    active_services = [acc.service for acc in accounts]
    hidden_keys = await _get_hidden_playlist_keys(db, current_user.id)

    if not active_services:
        return MyPlaylistsResponse(items=[], errors=[])

    cached_stmt = (
        select(UserServicePlaylist)
        .where(
            UserServicePlaylist.user_id == current_user.id,
            col(UserServicePlaylist.service).in_(active_services),
        )
        .order_by(UserServicePlaylist.position.asc(), UserServicePlaylist.id.asc())  # type: ignore[attr-defined,union-attr]
    )
    cached_rows = list((await db.exec(cached_stmt)).all())

    return MyPlaylistsResponse(
        items=[_service_playlist_to_read(row, hidden_keys) for row in cached_rows],
        errors=[
            ServiceErrorRead(
                service=err.service.value,
                kind=err.kind.value,
                message=err.message,
                status_code=err.status_code,
            )
            for err in errors
        ],
    )


@router.get("/me/favorites", response_model=MyFavoritesResponse)
async def get_my_favorites(
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(50, ge=1, le=100),
) -> MyFavoritesResponse:
    """Retrieve user's favorite / liked tracks from all connected external services."""
    stmt = select(UserServiceAccount).where(
        UserServiceAccount.user_id == current_user.id,
        UserServiceAccount.is_active == True,
    )
    res = await db.exec(stmt)
    accounts = [decrypt_service_account(acc) for acc in res.all()]

    tracks, errors = await aggregator.get_all_user_favorites(accounts, limit=limit)
    all_tracks: list[TrackRead] = []
    for t in tracks:
        t_dict = t.to_frontend_dict()
        t_dict["liked"] = True
        all_tracks.append(TrackRead(**t_dict))

    return MyFavoritesResponse(
        items=all_tracks,
        errors=[
            ServiceErrorRead(
                service=err.service.value,
                kind=err.kind.value,
                message=err.message,
                status_code=err.status_code,
            )
            for err in errors
        ],
    )


_CACHED_FAVORITES_SERVICES = (
    Service.SPOTIFY,
    Service.YOUTUBE,
    Service.YANDEX,
    Service.VK,
)


def _parse_liked_at(value: datetime | str | None) -> datetime | None:
    """Normalize a like timestamp (`datetime` or ISO-8601 string) to timezone-aware UTC."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def _sync_cached_service_favorites(
    db: AsyncSession,
    user_id: int,
    account: SimpleNamespace,
) -> list[tuple[TrackRead, str | None]] | None:
    """Incrementally sync favorites for services supporting `sync_user_favorites` into local DB."""
    service = account.service
    sync_stmt = select(UserServiceFavoriteSync).where(
        UserServiceFavoriteSync.user_id == user_id,
        UserServiceFavoriteSync.service == service,
    )
    sync_row = (await db.exec(sync_stmt)).first()

    now_dt = datetime.now(UTC)
    is_fresh = False
    if sync_row is not None:
        synced_at = sync_row.synced_at
        if synced_at.tzinfo is None:
            synced_at = synced_at.replace(tzinfo=UTC)
        is_fresh = (now_dt - synced_at).total_seconds() < _LIBRARY_CACHE_TTL

    if not is_fresh:
        adapter = aggregator.create_user_adapter(
            service,
            token=getattr(account, "token", None),
            extra_data=getattr(account, "extra_data", None),
        )
        sync_fn = getattr(adapter, "sync_user_favorites", None)
        if not callable(sync_fn):
            return None
        try:
            max_sync_items = 5000 if service == Service.YOUTUBE else 500
            sync_kwargs: dict[str, Any] = {
                "known_latest_track_id": sync_row.latest_track_id if sync_row else None,
            }
            if service == Service.VK:
                sync_kwargs["account_id"] = getattr(account, "account_id", None)
            sync_result = await asyncio.to_thread(
                sync_fn,
                sync_row.latest_added_at if sync_row else None,
                sync_row.remote_total if sync_row else None,
                max_sync_items,
                **sync_kwargs,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "%s favorites sync failed, using local copy: %s", service.value, exc
            )
        else:
            if sync_result is None:
                return None
            items, new_latest_track_id, new_latest_added_at, new_total, is_full_sync = sync_result
            existing_rows = list(
                (
                    await db.exec(
                        select(UserServiceFavorite).where(
                            UserServiceFavorite.user_id == user_id,
                            UserServiceFavorite.service == service,
                        )
                    )
                ).all()
            )
            by_sid = {r.service_id: r for r in existing_rows}

            if is_full_sync:
                unliked_ids = {r.service_id for r in existing_rows if r.unliked}
                for r in existing_rows:
                    await db.delete(r)
                await db.flush()
                seen_sids: set[str] = set()
                for idx, (t, added_at) in enumerate(items):
                    if t.service_id in seen_sids:
                        continue
                    seen_sids.add(t.service_id)
                    db.add(
                        UserServiceFavorite(
                            user_id=user_id,
                            service=service,
                            service_id=t.service_id,
                            title=t.title,
                            artist=t.artist_display,
                            cover=str(t.artwork_url) if t.artwork_url else None,
                            duration=t.duration_seconds,
                            added_at=added_at,
                            position=idx,
                            unliked=t.service_id in unliked_ids,
                        )
                    )
            elif items:
                shift = len(items)
                for r in existing_rows:
                    r.position += shift
                seen_new: set[str] = set()
                for idx, (t, added_at) in enumerate(items):
                    if t.service_id in seen_new:
                        continue
                    seen_new.add(t.service_id)
                    if t.service_id in by_sid:
                        row = by_sid[t.service_id]
                        row.title = t.title
                        row.artist = t.artist_display
                        row.cover = str(t.artwork_url) if t.artwork_url else None
                        row.duration = t.duration_seconds
                        row.added_at = added_at
                        row.position = idx
                    else:
                        db.add(
                            UserServiceFavorite(
                                user_id=user_id,
                                service=service,
                                service_id=t.service_id,
                                title=t.title,
                                artist=t.artist_display,
                                cover=str(t.artwork_url) if t.artwork_url else None,
                                duration=t.duration_seconds,
                                added_at=added_at,
                                position=idx,
                                unliked=False,
                            )
                        )

            if sync_row is None:
                db.add(
                    UserServiceFavoriteSync(
                        user_id=user_id,
                        service=service,
                        latest_track_id=new_latest_track_id,
                        latest_added_at=new_latest_added_at,
                        remote_total=new_total,
                        synced_at=now_dt,
                    )
                )
            else:
                sync_row.latest_track_id = new_latest_track_id
                sync_row.latest_added_at = new_latest_added_at
                sync_row.remote_total = new_total
                sync_row.synced_at = now_dt
            await db.commit()

    fav_rows = list(
        (
            await db.exec(
                select(UserServiceFavorite)
                .where(
                    UserServiceFavorite.user_id == user_id,
                    UserServiceFavorite.service == service,
                    UserServiceFavorite.unliked == False,
                )
                .order_by(UserServiceFavorite.position)  # type: ignore[arg-type]
            )
        ).all()
    )
    tracks = await build_tracks_from_records(db, user_id, fav_rows, force_liked=True)
    return [(tr, row.added_at) for tr, row in zip(tracks, fav_rows, strict=False)]


@router.get("/me/liked", response_model=list[TrackRead])
async def get_my_liked(
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> list[TrackRead]:
    """Retrieve unified list of liked tracks sorted by like timestamp (newest first), without duplicates."""
    stmt = (
        select(UserLike)
        .where(UserLike.user_id == current_user.id)
        .order_by(UserLike.created_at.desc())  # type: ignore[attr-defined]
    )
    res = await db.exec(stmt)
    local_likes = list(res.all())

    assert current_user.id is not None
    local_tracks = await build_tracks_from_records(
        db, current_user.id, local_likes, force_liked=True
    )

    merged_items: list[tuple[TrackRead, datetime | None, int]] = []
    idx_by_key: dict[str, int] = {}

    def _add_liked(track: TrackRead, liked_at: datetime | None) -> None:
        existing_idx = idx_by_key.get(track.track_key)
        if existing_idx is not None:
            existing_track, existing_dt, existing_order = merged_items[existing_idx]
            if liked_at is not None and (existing_dt is None or liked_at > existing_dt):
                merged_items[existing_idx] = (existing_track, liked_at, existing_order)
            return
        idx_by_key[track.track_key] = len(merged_items)
        merged_items.append((track, liked_at, len(merged_items)))

    for tr, like_row in zip(local_tracks, local_likes, strict=False):
        _add_liked(tr, _parse_liked_at(like_row.created_at))

    stmt_acc = select(UserServiceAccount).where(
        UserServiceAccount.user_id == current_user.id,
        UserServiceAccount.is_active == True,
    )
    res_acc = await db.exec(stmt_acc)
    accounts = [decrypt_service_account(acc) for acc in res_acc.all()]

    non_cached_accounts: list[SimpleNamespace] = []
    for acc in accounts:
        if acc.service in _CACHED_FAVORITES_SERVICES:
            synced_tracks = await _sync_cached_service_favorites(
                db, current_user.id, acc
            )
            if synced_tracks is not None:
                for tr, added_at in synced_tracks:
                    _add_liked(tr, _parse_liked_at(added_at))
                continue
        non_cached_accounts.append(acc)

    if non_cached_accounts:
        unliked_rows = (
            await db.exec(
                select(
                    UserServiceFavorite.service, UserServiceFavorite.service_id
                ).where(
                    UserServiceFavorite.user_id == current_user.id,
                    UserServiceFavorite.unliked == True,
                )
            )
        ).all()
        unliked_keys = {(str(s), sid) for s, sid in unliked_rows}

        cache_key = (
            current_user.id,
            current_user.email,
            tuple(
                (a.service.value, a.account_id, a.token) for a in non_cached_accounts
            ),
        )
        now = time.monotonic()
        cached = _LIKED_FAVORITES_CACHE.get(cache_key)
        needed = limit + offset
        if (
            cached
            and (now - cached[0]) < _LIBRARY_CACHE_TTL
            and (cached[1] >= needed or len(cached[2]) < cached[1])
        ):
            service_tracks = cached[2]
        else:
            fetch_limit = max(needed, 500) if offset == 0 else needed
            service_tracks, _ = await aggregator.get_all_user_favorites(
                non_cached_accounts, limit=fetch_limit
            )
            if len(_LIKED_FAVORITES_CACHE) > 200:
                _LIKED_FAVORITES_CACHE.clear()
            _LIKED_FAVORITES_CACHE[cache_key] = (now, fetch_limit, service_tracks)

        for t in service_tracks:
            if (t.service.value, t.service_id) in unliked_keys:
                continue
            key = f"{t.service.value}:{t.service_id}"
            if key not in idx_by_key:
                t_dict = t.to_frontend_dict()
                t_dict["liked"] = True
                _add_liked(TrackRead(**t_dict), None)

    merged_items.sort(
        key=lambda item: (
            0 if item[1] is not None else 1,
            -item[1].timestamp() if item[1] is not None else 0.0,
            item[2],
        )
    )
    return [tr for tr, _, _ in merged_items[offset : offset + limit]]


@router.put("/tracks/{service}/{service_id}/like", response_model=TrackRead)
async def like_track(
    service: ServiceName,
    service_id: ServiceId,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    body: LikeRequest | None = None,
) -> TrackRead:
    """Like a track: saves to user's favorites in database and syncs with external service if connected."""
    assert current_user.id is not None
    stmt = select(UserLike).where(
        UserLike.user_id == current_user.id,
        UserLike.service == service,
        UserLike.service_id == service_id,
    )
    res = await db.exec(stmt)
    existing = res.first()

    title = body.title if body and body.title else None
    artist = body.artist if body and body.artist else None
    cover = body.cover if body and body.cover else None
    duration = (body.duration if body and body.duration else 0) or 0

    user_adapter = await get_user_adapter(db, current_user, service)
    t_dto: TrackDTO | None = None

    if not existing:
        if not title or not artist:
            try:
                t_dto = await aggregator.get_track(
                    service, service_id, adapter=user_adapter
                )
                if t_dto:
                    title = title or t_dto.title
                    artist = artist or t_dto.artist_display
                    cover = cover or (
                        str(t_dto.artwork_url) if t_dto.artwork_url else None
                    )
                    duration = duration or t_dto.duration_seconds
            except Exception as e:  # noqa: BLE001
                logger.warning(
                    "Could not fetch metadata for liked track %s:%s: %s",
                    service,
                    service_id,
                    e,
                )

        title = title or f"Track {service_id}"
        artist = artist or "Неизвестный исполнитель"

        like_entry = UserLike(
            user_id=current_user.id,
            service=service,
            service_id=service_id,
            title=title,
            artist=artist,
            cover=cover,
            duration=duration,
        )
        db.add(like_entry)
        await invalidate_wave_cache(db, current_user.id)
        await db.commit()
    else:
        title = existing.title
        artist = existing.artist
        cover = existing.cover
        duration = existing.duration

    svc_fav = (
        await db.exec(
            select(UserServiceFavorite).where(
                UserServiceFavorite.user_id == current_user.id,
                UserServiceFavorite.service == service,
                UserServiceFavorite.service_id == service_id,
            )
        )
    ).first()
    if svc_fav and svc_fav.unliked:
        svc_fav.unliked = False
        await invalidate_wave_cache(db, current_user.id)
        await db.commit()

    if t_dto is None and isinstance(user_adapter, LocalFilesAdapter):
        t_dto = await aggregator.get_track(service, service_id, adapter=user_adapter)

    source_code = get_source_code(service)
    numeric_id = stable_numeric_id(f"{service}:{service_id}")
    stream_url = yandex_proxy_url(service, service_id, current_user.id) or (
        str(t_dto.direct_audio_url) if t_dto and t_dto.direct_audio_url else None
    )

    return TrackRead(
        id=numeric_id,
        track_key=f"{service}:{service_id}",
        service=service,
        service_id=service_id,
        title=title,
        artist=artist,
        artists=[artist] if artist else [],
        cover=cover or "",
        artwork_url=cover,
        duration=duration,
        duration_ms=duration * 1000,
        sources=[source_code],
        source=source_code,
        is_playable=True,
        liked=True,
        direct_audio_url=stream_url,
        stream_url=stream_url,
        external_url=None,
    )


@router.delete("/tracks/{service}/{service_id}/like", response_model=TrackRead)
async def unlike_track(
    service: ServiceName,
    service_id: ServiceId,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TrackRead:
    """Unlike a track: removes from user's favorites in database and syncs with external service if connected."""
    assert current_user.id is not None
    stmt = select(UserLike).where(
        UserLike.user_id == current_user.id,
        UserLike.service == service,
        UserLike.service_id == service_id,
    )
    res = await db.exec(stmt)
    existing = res.first()

    title = existing.title if existing else f"Track {service_id}"
    artist = existing.artist if existing else ""
    cover = existing.cover if existing else None
    duration = existing.duration if existing else 0

    if existing:
        await db.delete(existing)

    svc_fav = (
        await db.exec(
            select(UserServiceFavorite).where(
                UserServiceFavorite.user_id == current_user.id,
                UserServiceFavorite.service == service,
                UserServiceFavorite.service_id == service_id,
            )
        )
    ).first()
    if svc_fav:
        svc_fav.unliked = True
        title = title if existing else svc_fav.title
        artist = artist if existing else svc_fav.artist
        cover = cover if existing else svc_fav.cover
        duration = duration if existing else svc_fav.duration
    elif service != Service.LOCAL:
        db.add(
            UserServiceFavorite(
                user_id=current_user.id,
                service=service,
                service_id=service_id,
                title=title,
                artist=artist,
                cover=cover,
                duration=duration,
                unliked=True,
            )
        )
    await invalidate_wave_cache(db, current_user.id)
    await db.commit()

    source_code = get_source_code(service)
    numeric_id = stable_numeric_id(f"{service}:{service_id}")

    return TrackRead(
        id=numeric_id,
        track_key=f"{service}:{service_id}",
        service=service,
        service_id=service_id,
        title=title,
        artist=artist,
        artists=[artist] if artist else [],
        cover=cover or "",
        artwork_url=cover,
        duration=duration,
        duration_ms=duration * 1000,
        sources=[source_code],
        source=source_code,
        is_playable=True,
        liked=False,
        external_url=None,
    )


@router.get("/tracks/{service}/{service_id}", response_model=TrackRead)
async def get_track(
    service: ServiceName,
    service_id: ServiceId,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User | None, Depends(get_optional_current_user)] = None,
) -> TrackRead:
    """Retrieve full track metadata and playback parameters by service and service ID."""
    # YouTube get_track is public and benefits from the shared adapter's metadata cache
    user_adapter = (
        None
        if service == Service.YOUTUBE
        else await get_user_adapter(db, current_user, service)
    )
    try:
        try:
            track_dto = await aggregator.get_track(
                service, service_id, adapter=user_adapter
            )
        except AdapterError as exc:
            status_map = {
                ErrorKind.RATE_LIMIT: status.HTTP_429_TOO_MANY_REQUESTS,
                ErrorKind.QUOTA_EXCEEDED: status.HTTP_429_TOO_MANY_REQUESTS,
                ErrorKind.AUTH_FAILED: status.HTTP_401_UNAUTHORIZED,
                ErrorKind.TIMEOUT: status.HTTP_504_GATEWAY_TIMEOUT,
            }
            raise HTTPException(
                status_code=status_map.get(
                    exc.kind, status.HTTP_503_SERVICE_UNAVAILABLE
                ),
                detail=str(exc),
            ) from exc
    finally:
        close_fn = getattr(user_adapter, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception as exc:  # noqa: BLE001
                logger.debug("Failed to close user adapter: %s", exc)
    if not track_dto:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Track '{service_id}' on service '{service}' not found",
        )

    t_dict = track_dto.to_frontend_dict()
    liked_keys = await get_user_liked_keys(
        db, current_user.id if current_user else None
    )
    if (track_dto.service.value, track_dto.service_id) in liked_keys:
        t_dict["liked"] = True
    if track_dto.direct_audio_url and track_dto.service == Service.YANDEX:
        # Yandex CDN blocks browser origins (CORS 403 Forbidden). Route through stream proxy.
        stream_url = yandex_proxy_url(
            track_dto.service,
            track_dto.service_id,
            current_user.id if current_user else None,
        )
        t_dict["direct_audio_url"] = stream_url
        if t_dict.get("playback"):
            t_dict["playback"]["direct_audio_url"] = stream_url
        t_dict["stream_url"] = stream_url

    return TrackRead(**t_dict)


@router.get("/playback/{service}/{service_id}", response_model=PlaybackInfo)
async def get_playback_info(
    service: ServiceName,
    service_id: ServiceId,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User | None, Depends(get_optional_current_user)] = None,
) -> PlaybackInfo:
    """Retrieve playback parameters (iframe ref, SDK ref, direct audio url) for a track."""
    user_adapter = (
        None
        if service == Service.YOUTUBE
        else await get_user_adapter(db, current_user, service)
    )
    try:
        try:
            track_dto = await aggregator.get_track(
                service, service_id, adapter=user_adapter
            )
        except AdapterError as exc:
            status_map = {
                ErrorKind.RATE_LIMIT: status.HTTP_429_TOO_MANY_REQUESTS,
                ErrorKind.QUOTA_EXCEEDED: status.HTTP_429_TOO_MANY_REQUESTS,
                ErrorKind.AUTH_FAILED: status.HTTP_401_UNAUTHORIZED,
                ErrorKind.TIMEOUT: status.HTTP_504_GATEWAY_TIMEOUT,
            }
            raise HTTPException(
                status_code=status_map.get(
                    exc.kind, status.HTTP_503_SERVICE_UNAVAILABLE
                ),
                detail=str(exc),
            ) from exc
    finally:
        close_fn = getattr(user_adapter, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception as exc:  # noqa: BLE001
                logger.debug("Failed to close user adapter: %s", exc)
    if not track_dto:
        # Fallback ref based on known service format if track metadata cannot be resolved
        if service == Service.YOUTUBE:
            return PlaybackInfo(kind="youtube_iframe", ref=service_id)
        elif service == Service.SOUNDCLOUD:
            return PlaybackInfo(
                kind="soundcloud_widget",
                ref=f"https://soundcloud.com/track/{service_id}",
            )
        elif service == Service.SPOTIFY:
            return PlaybackInfo(kind="spotify_sdk", ref=f"spotify:track:{service_id}")
        elif service == Service.YANDEX:
            return PlaybackInfo(kind="yandex_iframe", ref=service_id)
        elif service == Service.VK:
            return PlaybackInfo(kind="direct_url", ref=service_id)

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Track '{service_id}' on service '{service}' not found",
        )

    if track_dto.playback:
        return PlaybackInfo(
            kind=track_dto.playback.kind.value,
            ref=track_dto.playback.ref,
            direct_audio_url=(
                str(track_dto.direct_audio_url) if track_dto.direct_audio_url else None
            ),
        )

    if track_dto.direct_audio_url:
        return PlaybackInfo(
            kind="direct_url",
            ref=str(track_dto.direct_audio_url),
            direct_audio_url=str(track_dto.direct_audio_url),
        )

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Playback information not available for track '{service_id}' on service '{service}'",
    )


@router.get("/tracks/{service}/{service_id}/stream")
async def stream_track_audio(
    service: ServiceName,
    service_id: ServiceId,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    redirect: bool = Query(False, description="Redirect directly to CDN audio URL"),
    u: int | None = Query(None, description="User ID for signed stream"),
    sig: str | None = Query(None, description="HMAC stream signature"),
    current_user: Annotated[User | None, Depends(get_optional_current_user)] = None,
):
    """Stream audio content for a track with HTTP Range header support or redirect to direct audio URL."""
    # Authenticate user from Authorization header OR verified time-limited HMAC stream signature
    effective_user: User | None = current_user
    if (
        not effective_user
        and u is not None
        and sig
        and verify_service_stream_signature(service, service_id, u, sig)
    ):
        effective_user = await db.get(User, u)

    user_adapter = await get_user_adapter(db, effective_user, service)
    track_dto = await aggregator.get_track(service, service_id, adapter=user_adapter)
    if not track_dto or not track_dto.direct_audio_url:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Audio stream not available for track '{service_id}' on service '{service}'",
        )

    audio_url = str(track_dto.direct_audio_url)

    if redirect or audio_url.startswith("/"):
        return RedirectResponse(
            url=audio_url, status_code=status.HTTP_307_TEMPORARY_REDIRECT
        )

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }
    range_header = request.headers.get("range")
    if range_header:
        headers["Range"] = range_header

    shared_client: httpx.AsyncClient | None = getattr(
        request.app.state, "http_client", None
    )
    client = shared_client or httpx.AsyncClient(timeout=30.0, follow_redirects=True)
    owns_client = shared_client is None

    req = client.build_request("GET", audio_url, headers=headers)
    r = await client.send(req, stream=True)

    if r.status_code >= 400:
        await r.aclose()
        if owns_client:
            await client.aclose()
        raise HTTPException(
            status_code=r.status_code,
            detail="Failed to stream audio from provider CDN",
        )

    async def aiter_stream():
        try:
            async for chunk in r.aiter_bytes():
                yield chunk
        finally:
            await r.aclose()
            if owns_client:
                await client.aclose()

    resp_headers = {
        "Accept-Ranges": "bytes",
        "Content-Disposition": f'inline; filename="{track_dto.service_id}.mp3"',
    }
    for h in ("content-range", "content-length", "content-type"):
        if h in r.headers:
            resp_headers[h.title()] = r.headers[h]

    return StreamingResponse(
        aiter_stream(),
        status_code=r.status_code,
        media_type=r.headers.get("content-type", "audio/mpeg"),
        headers=resp_headers,
    )


def _paginate_and_mark_liked_tracks(
    container_dict: dict[str, Any],
    liked_keys: set[tuple[str, str]],
    offset: int,
    limit: int | None,
) -> None:
    tracks = container_dict.get("tracks")
    if not tracks:
        return
    if container_dict.get("tracks_count") is None:
        container_dict["tracks_count"] = len(tracks)
    sliced = tracks[offset : offset + limit] if limit is not None else tracks[offset:]
    if liked_keys:
        for tr in sliced:
            if (
                tr.get("service", "").lower(),
                str(tr.get("service_id", "")),
            ) in liked_keys:
                tr["liked"] = True
    container_dict["tracks"] = sliced


@router.get("/albums/{service}/{service_id}", response_model=AlbumRead)
async def get_album(
    service: ServiceName,
    service_id: ServiceId,
    db: Annotated[AsyncSession, Depends(get_db)],
    offset: int = Query(0, ge=0),
    limit: int | None = Query(None, ge=1, le=500),
    current_user: Annotated[User | None, Depends(get_optional_current_user)] = None,
) -> AlbumRead:
    """Retrieve album details and tracklist by service and album ID."""
    user_adapter = await get_user_adapter(db, current_user, service)
    alb_dto = await aggregator.get_album(service, service_id, adapter=user_adapter)
    if current_user and current_user.id and user_adapter:
        await persist_refreshed_adapter(db, current_user.id, service, user_adapter)
    if not alb_dto:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Album '{service_id}' on service '{service}' not found",
        )
    a_dict = alb_dto.to_frontend_dict()
    liked_keys = await get_user_liked_keys(
        db, current_user.id if current_user else None
    )
    _paginate_and_mark_liked_tracks(a_dict, liked_keys, offset, limit)
    return AlbumRead(**a_dict)


async def _build_artist_profile_response(
    db: AsyncSession,
    current_user: User | None,
    services: ServiceListParam | None,
    *,
    primary_service: Service | None = None,
    primary_service_id: str | None = None,
    artist_name: str | None = None,
) -> ArtistProfileRead:
    target_services: list[Service] = list(services) if services else [Service.YANDEX, Service.YOUTUBE]
    user_adapters: dict[Service, BaseMusicAdapter] = {}

    if current_user and current_user.id:
        stmt = select(UserServiceAccount).where(UserServiceAccount.user_id == current_user.id)
        res = await db.exec(stmt)
        user_accounts = {acc.service: acc for acc in res.all()}
        for s_enum, acc in user_accounts.items():
            if acc.is_active:
                adapter = aggregator.create_user_adapter(
                    s_enum,
                    token=decrypt_secret(acc.token),
                    extra_data=decrypt_secret(acc.extra_data),
                )
                if adapter:
                    user_adapters[s_enum] = adapter
        if not services and user_accounts:
            target_services = [acc.service for acc in user_accounts.values() if acc.is_active]

    local_adapter = await get_local_adapter(db, current_user)
    if local_adapter:
        user_adapters[Service.LOCAL] = local_adapter
        if target_services and not services:
            target_services.append(Service.LOCAL)

    profile = await aggregator.get_artist_profile_aggregated(
        primary_service=primary_service,
        primary_service_id=primary_service_id,
        artist_name=artist_name,
        services=target_services,
        adapters_by_service=user_adapters,
    )
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Artist not found",
        )

    liked_keys = await get_user_liked_keys(db, current_user.id if current_user else None)
    top_tracks_out: list[TrackRead] = []
    for t in profile.top_tracks:
        t_dict = t.to_frontend_dict()
        if (t.service.value, t.service_id) in liked_keys:
            t_dict["liked"] = True
        top_tracks_out.append(TrackRead(**t_dict))

    albums_out = [
        ArtistAlbumRead(
            **item.album.to_frontend_dict(),
            sources=[
                ArtistAlbumSourceRead(
                    service=srv.value,
                    service_id=sid,
                    external_url=ext,
                )
                for srv, sid, ext in item.sources
            ],
        )
        for item in profile.albums
    ]

    return ArtistProfileRead(
        name=profile.name,
        service=profile.service.value,
        service_id=profile.service_id,
        genres=list(profile.genres),
        cover=str(profile.artwork_url) if profile.artwork_url else None,
        artwork_url=str(profile.artwork_url) if profile.artwork_url else None,
        external_url=str(profile.external_url) if profile.external_url else None,
        description=profile.description,
        sources=[
            ArtistSourceRead(
                service=src.service.value,
                service_id=src.service_id,
                name=src.name,
                cover=str(src.artwork_url) if src.artwork_url else None,
                external_url=str(src.external_url) if src.external_url else None,
            )
            for src in profile.sources
        ],
        albums=albums_out,
        top_tracks=top_tracks_out,
        related_artists=[
            ArtistRead(
                service=rel.service.value,
                service_id=rel.service_id,
                name=rel.name,
                genres=list(rel.genres),
                cover=str(rel.artwork_url) if rel.artwork_url else None,
                artwork_url=str(rel.artwork_url) if rel.artwork_url else None,
                external_url=str(rel.external_url) if rel.external_url else None,
            )
            for rel in profile.related_artists
        ],
        errors=[
            ServiceErrorRead(
                service=e.service.value,
                kind=e.kind.value,
                message=e.message,
                status_code=e.status_code,
            )
            for e in profile.errors
        ],
    )


async def _resolve_radio_context(
    db: AsyncSession,
    current_user: User | None,
    services: Sequence[Service] | None,
) -> tuple[list[Service], dict[Service, BaseMusicAdapter]]:
    target_services: list[Service] = (
        list(services) if services else [Service.YANDEX, Service.YOUTUBE]
    )
    user_adapters: dict[Service, BaseMusicAdapter] = {}

    if current_user and current_user.id:
        stmt = select(UserServiceAccount).where(UserServiceAccount.user_id == current_user.id)
        res = await db.exec(stmt)
        user_accounts = {acc.service: acc for acc in res.all()}
        for s_enum, acc in user_accounts.items():
            if acc.is_active:
                adapter = aggregator.create_user_adapter(
                    s_enum,
                    token=decrypt_secret(acc.token),
                    extra_data=decrypt_secret(acc.extra_data),
                )
                if adapter:
                    user_adapters[s_enum] = adapter
        if not services and user_accounts:
            target_services = [acc.service for acc in user_accounts.values() if acc.is_active]
    return target_services, user_adapters


async def _build_radio_response(
    db: AsyncSession,
    current_user: User | None,
    tracks: Sequence[TrackDTO],
    errors: Sequence[ServiceErrorDTO],
) -> ArtistRadioResponse:
    liked_keys = await get_user_liked_keys(db, current_user.id if current_user else None)
    tracks_out: list[TrackRead] = []
    for t in tracks:
        t_dict = t.to_frontend_dict()
        if (t.service.value, t.service_id) in liked_keys:
            t_dict["liked"] = True
        tracks_out.append(TrackRead(**t_dict))

    return ArtistRadioResponse(
        tracks=tracks_out,
        errors=[
            ServiceErrorRead(
                service=e.service.value,
                kind=e.kind.value,
                message=e.message,
                status_code=e.status_code,
            )
            for e in errors
        ],
    )


@router.get("/artists/radio", response_model=ArtistRadioResponse)
async def get_artist_radio(
    db: Annotated[AsyncSession, Depends(get_db)],
    name: str = Query(..., min_length=1, description="Artist name"),
    source: Annotated[list[str] | None, Query(description="Known artist service:service_id pairs")] = None,
    seed_track: Annotated[list[str] | None, Query(description="Optional seed service:track_id pairs")] = None,
    services: Annotated[ServiceListParam | None, Query(description="Comma-separated services")] = None,
    exclude: Annotated[list[str] | None, Query(description="Track keys service:service_id to exclude")] = None,
    limit: int = Query(20, ge=1, le=50),
    current_user: Annotated[User | None, Depends(get_optional_current_user)] = None,
) -> ArtistRadioResponse:
    """Build an endless artist-radio track batch across enabled services."""
    from services.music.dto import Service as MusicService

    target_services, user_adapters = await _resolve_radio_context(db, current_user, services)

    def _parse_pairs(raw_items: list[str] | None) -> dict[MusicService, str]:
        parsed: dict[MusicService, str] = {}
        for raw in raw_items or []:
            srv_str, sep, sid = raw.partition(":")
            if not sep or not sid:
                continue
            try:
                parsed[MusicService(srv_str)] = sid
            except ValueError:
                continue
        return parsed

    tracks, errors = await aggregator.get_artist_radio_aggregated(
        artist_name=name,
        known_sources=_parse_pairs(source),
        seed_tracks=_parse_pairs(seed_track),
        services=target_services,
        adapters_by_service=user_adapters,
        exclude=set(exclude or ()),
        limit=limit,
    )
    return await _build_radio_response(db, current_user, tracks, errors)


@router.get("/artists/tracks", response_model=ArtistRadioResponse)
async def get_artist_tracks(
    db: Annotated[AsyncSession, Depends(get_db)],
    name: str = Query(..., min_length=1, description="Artist name"),
    source: Annotated[list[str] | None, Query(description="Known artist service:service_id pairs")] = None,
    services: Annotated[ServiceListParam | None, Query(description="Comma-separated services")] = None,
    limit: int = Query(200, ge=1, le=300),
    current_user: Annotated[User | None, Depends(get_optional_current_user)] = None,
) -> ArtistRadioResponse:
    """Return the artist's full track list merged across enabled services."""
    from services.music.dto import Service as MusicService

    target_services, user_adapters = await _resolve_radio_context(db, current_user, services)
    known: dict[MusicService, str] = {}
    for raw in source or []:
        srv_str, sep, sid = raw.partition(":")
        if not sep or not sid:
            continue
        try:
            known.setdefault(MusicService(srv_str), sid)
        except ValueError:
            continue

    tracks, errors = await aggregator.get_artist_tracks_aggregated(
        artist_name=name,
        known_sources=known,
        services=target_services,
        adapters_by_service=user_adapters,
        limit=limit,
    )
    return await _build_radio_response(db, current_user, tracks, errors)


@router.get("/tracks/radio", response_model=ArtistRadioResponse)
async def get_track_radio(
    db: Annotated[AsyncSession, Depends(get_db)],
    service: Annotated[ServiceName, Query(description="Seed track service")],
    service_id: str = Query(..., min_length=1, description="Seed track ID in the service"),
    title: str = Query("", description="Track title (used for cross-service matching)"),
    artist: str = Query("", description="Track artist (used for cross-service matching)"),
    services: Annotated[ServiceListParam | None, Query(description="Comma-separated services")] = None,
    exclude: Annotated[list[str] | None, Query(description="Track keys service:service_id to exclude")] = None,
    limit: int = Query(20, ge=1, le=50),
    current_user: Annotated[User | None, Depends(get_optional_current_user)] = None,
) -> ArtistRadioResponse:
    """Build an endless track-radio batch seeded by a specific track."""
    target_services, user_adapters = await _resolve_radio_context(db, current_user, services)
    tracks, errors = await aggregator.get_track_radio_aggregated(
        seed_service=service,
        seed_service_id=service_id,
        title=title,
        artist=artist,
        services=target_services,
        adapters_by_service=user_adapters,
        exclude=set(exclude or ()),
        limit=limit,
    )
    return await _build_radio_response(db, current_user, tracks, errors)


@router.get("/artists/lookup/profile", response_model=ArtistProfileRead)
async def lookup_artist_profile(
    db: Annotated[AsyncSession, Depends(get_db)],
    name: str = Query(..., min_length=1, description="Artist name"),
    services: Annotated[ServiceListParam | None, Query(description="Comma-separated services")] = None,
    current_user: Annotated[User | None, Depends(get_optional_current_user)] = None,
) -> ArtistProfileRead:
    """Retrieve aggregated artist profile across services by artist name."""
    return await _build_artist_profile_response(
        db,
        current_user,
        services,
        artist_name=name,
    )


@router.get("/artists/{service}/{service_id}/profile", response_model=ArtistProfileRead)
async def get_artist_profile(
    service: ServiceName,
    service_id: ServiceId,
    db: Annotated[AsyncSession, Depends(get_db)],
    name: str | None = Query(None, description="Optional artist name hint"),
    services: Annotated[ServiceListParam | None, Query(description="Comma-separated services")] = None,
    current_user: Annotated[User | None, Depends(get_optional_current_user)] = None,
) -> ArtistProfileRead:
    """Retrieve aggregated artist profile, albums, and top tracks across services."""
    return await _build_artist_profile_response(
        db,
        current_user,
        services,
        primary_service=service,
        primary_service_id=service_id,
        artist_name=name,
    )


@router.get("/artists/{service}/{service_id}", response_model=ArtistRead)
async def get_artist(service: ServiceName, service_id: ServiceId) -> ArtistRead:
    """Retrieve artist profile and details by service and artist ID."""
    art_dto = await aggregator.get_artist(service, service_id)
    if not art_dto:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Artist '{service_id}' on service '{service}' not found",
        )
    return ArtistRead(
        service=art_dto.service.value,
        service_id=art_dto.service_id,
        name=art_dto.name,
        genres=list(art_dto.genres),
        cover=str(art_dto.artwork_url) if art_dto.artwork_url else None,
        artwork_url=str(art_dto.artwork_url) if art_dto.artwork_url else None,
        external_url=str(art_dto.external_url) if art_dto.external_url else None,
    )


@router.get("/playlists/{service}/{service_id}", response_model=PlaylistRead)
async def get_playlist(
    service: ServiceName,
    service_id: ServiceId,
    db: Annotated[AsyncSession, Depends(get_db)],
    offset: int = Query(0, ge=0),
    limit: int | None = Query(None, ge=1, le=500),
    current_user: Annotated[User | None, Depends(get_optional_current_user)] = None,
) -> PlaylistRead:
    """Retrieve playlist details and tracklist by service and playlist ID (private ones need a linked account)."""
    user_adapter = await get_user_adapter(db, current_user, service)
    pl_dto = await aggregator.get_playlist(service, service_id, adapter=user_adapter)
    if current_user and current_user.id and user_adapter:
        await persist_refreshed_adapter(db, current_user.id, service, user_adapter)
    if not pl_dto:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Playlist '{service_id}' on service '{service}' not found",
        )
    p_dict = pl_dto.to_frontend_dict()
    liked_keys = await get_user_liked_keys(
        db, current_user.id if current_user else None
    )
    _paginate_and_mark_liked_tracks(p_dict, liked_keys, offset, limit)
    return PlaylistRead(**p_dict)


@router.post(
    "/playlists/{service}/{service_id}/hide", status_code=status.HTTP_204_NO_CONTENT
)
async def hide_service_playlist(
    service: ServiceName,
    service_id: ServiceId,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Hide an external service playlist from the user's visible library."""
    if current_user.id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized"
        )

    stmt = select(HiddenServicePlaylist).where(
        HiddenServicePlaylist.user_id == current_user.id,
        HiddenServicePlaylist.service == service,
        HiddenServicePlaylist.service_id == service_id,
    )
    res = await db.exec(stmt)
    if not res.first():
        db.add(
            HiddenServicePlaylist(
                user_id=current_user.id, service=service, service_id=service_id
            )
        )
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()


@router.delete(
    "/playlists/{service}/{service_id}/hide", status_code=status.HTTP_204_NO_CONTENT
)
async def unhide_service_playlist(
    service: ServiceName,
    service_id: ServiceId,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Unhide a previously hidden external service playlist."""
    if current_user.id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized"
        )

    stmt = select(HiddenServicePlaylist).where(
        HiddenServicePlaylist.user_id == current_user.id,
        HiddenServicePlaylist.service == service,
        HiddenServicePlaylist.service_id == service_id,
    )
    res = await db.exec(stmt)
    existing = res.first()
    if existing:
        await db.delete(existing)
        await db.commit()


def _saved_album_to_read(saved: UserSavedAlbum) -> AlbumRead:
    album_key = f"{saved.service.value}:{saved.service_id}"
    return AlbumRead(
        id=stable_numeric_id(album_key),
        service=saved.service.value,
        service_id=saved.service_id,
        title=saved.title,
        subtitle=saved.subtitle,
        artist=saved.artist,
        year=saved.year,
        cover=saved.cover or "",
        artwork_url=saved.cover,
        external_url=saved.external_url,
        tracks_count=saved.tracks_count,
        tracks=None,
    )


async def _sync_user_service_albums(
    db: AsyncSession,
    user_id: int,
) -> None:
    """Sync saved albums from connected external services into local DB with TTL."""
    stmt = select(UserServiceAccount).where(
        UserServiceAccount.user_id == user_id,
        UserServiceAccount.is_active == True,
    )
    res = await db.exec(stmt)
    accounts = [decrypt_service_account(acc) for acc in res.all()]
    if not accounts:
        return

    sync_stmt = select(UserServiceAlbumSync).where(
        UserServiceAlbumSync.user_id == user_id,
    )
    sync_rows = {
        row.service: row for row in (await db.exec(sync_stmt)).all()
    }
    now_dt = datetime.now(UTC)

    accounts_to_sync: list[SimpleNamespace] = []
    for acc in accounts:
        sync_row = sync_rows.get(acc.service)
        is_fresh = False
        if sync_row is not None:
            synced_at = sync_row.synced_at
            if synced_at.tzinfo is None:
                synced_at = synced_at.replace(tzinfo=UTC)
            is_fresh = (now_dt - synced_at).total_seconds() < _LIBRARY_CACHE_TTL
        if not is_fresh:
            accounts_to_sync.append(acc)

    if not accounts_to_sync:
        return

    adapters_by_service: dict[Service, BaseMusicAdapter | None] = {
        acc.service: aggregator.create_user_adapter(
            acc.service,
            token=acc.token,
            extra_data=acc.extra_data,
        )
        for acc in accounts_to_sync
    }

    async def _fetch_albums(acc: SimpleNamespace) -> Any:
        return await asyncio.wait_for(
            aggregator.get_user_albums(
                service=acc.service,
                token=acc.token,
                extra_data=acc.extra_data,
                account_id=acc.account_id,
                limit=_MAX_SYNC_ALBUMS,
                adapter=adapters_by_service.get(acc.service),
            ),
            timeout=aggregator.REQUEST_TIMEOUT_SECONDS,
        )

    fetched_results = await asyncio.gather(
        *(_fetch_albums(acc) for acc in accounts_to_sync),
        return_exceptions=True,
    )

    for acc, result in zip(accounts_to_sync, fetched_results, strict=True):
        adapter = adapters_by_service.get(acc.service)
        if adapter is not None:
            await persist_refreshed_adapter(db, user_id, acc.service, adapter)
        if isinstance(result, BaseException):
            logger.warning(
                "%s albums sync failed, using local copy: %s", acc.service.value, result
            )
            continue

        remote_albums = result
        existing_rows = list(
            (
                await db.exec(
                    select(UserSavedAlbum).where(
                        UserSavedAlbum.user_id == user_id,
                        UserSavedAlbum.service == acc.service,
                    )
                )
            ).all()
        )
        by_sid = {r.service_id: r for r in existing_rows}
        remote_sids: set[str] = set()

        for alb_dto in remote_albums:
            a_dict = alb_dto.to_frontend_dict()
            sid = str(a_dict["service_id"])
            remote_sids.add(sid)
            cover_val = a_dict.get("artwork_url") or a_dict.get("cover") or None
            title_val = str(a_dict["title"])[:255]
            subtitle_val = str(a_dict["subtitle"])[:255]
            artist_val = str(a_dict["artist"])[:255] if a_dict.get("artist") else None
            cover_str = str(cover_val)[:1000] if cover_val else None
            ext_url = str(a_dict["external_url"])[:1000] if a_dict.get("external_url") else None

            if sid in by_sid:
                row = by_sid[sid]
                row.title = title_val
                row.subtitle = subtitle_val
                row.artist = artist_val
                row.year = a_dict.get("year")
                row.cover = cover_str
                row.tracks_count = a_dict.get("tracks_count") or 0
                row.external_url = ext_url
                row.from_service = True
                db.add(row)
            else:
                db.add(
                    UserSavedAlbum(
                        user_id=user_id,
                        service=acc.service,
                        service_id=sid,
                        title=title_val,
                        subtitle=subtitle_val,
                        artist=artist_val,
                        year=a_dict.get("year"),
                        cover=cover_str,
                        tracks_count=a_dict.get("tracks_count") or 0,
                        external_url=ext_url,
                        from_service=True,
                        removed=False,
                    )
                )

        if len(remote_albums) < _MAX_SYNC_ALBUMS:
            for row in existing_rows:
                if row.from_service and row.service_id not in remote_sids:
                    await db.delete(row)

        sync_row = sync_rows.get(acc.service)
        if sync_row is None:
            db.add(
                UserServiceAlbumSync(
                    user_id=user_id,
                    service=acc.service,
                    synced_at=now_dt,
                )
            )
        else:
            sync_row.synced_at = now_dt
            db.add(sync_row)

        srv_value = acc.service.value
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            logger.warning("Concurrent album sync conflict for user=%s service=%s", user_id, srv_value)


@router.get("/me/albums", response_model=list[AlbumRead])
async def get_my_albums(
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[AlbumRead]:
    """Retrieve albums saved in the user's library (synced from services + manually added)."""
    if current_user.id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized"
        )
    await _sync_user_service_albums(db, current_user.id)
    stmt = (
        select(UserSavedAlbum)
        .where(
            UserSavedAlbum.user_id == current_user.id,
            UserSavedAlbum.removed == False,
        )
        .order_by(UserSavedAlbum.created_at.desc(), UserSavedAlbum.id.desc())  # type: ignore[attr-defined,union-attr]
    )
    res = await db.exec(stmt)
    return [_saved_album_to_read(item) for item in res.all()]


@router.put("/albums/{service}/{service_id}/library", response_model=AlbumRead)
async def save_album_to_library(
    service: ServiceName,
    service_id: ServiceId,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    body: SaveAlbumRequest | None = None,
) -> AlbumRead:
    """Save an album to the user's library."""
    if current_user.id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized"
        )

    title = (body.title or "").strip() if body and body.title else ""
    subtitle = body.subtitle if body else None
    artist = body.artist if body else None
    year = body.year if body else None
    cover = body.cover if body else None
    tracks_count = body.tracks_count if body else None
    external_url = body.external_url if body else None

    if not title:
        user_adapter = await get_user_adapter(db, current_user, service)
        alb_dto = await aggregator.get_album(service, service_id, adapter=user_adapter)
        if user_adapter:
            await persist_refreshed_adapter(db, current_user.id, service, user_adapter)
        if not alb_dto:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Album '{service_id}' on service '{service}' not found",
            )
        a_dict = alb_dto.to_frontend_dict()
        title = str(a_dict["title"])[:255]
        subtitle = subtitle or str(a_dict["subtitle"])[:255]
        artist = artist or (str(a_dict["artist"])[:255] if a_dict.get("artist") else None)
        year = year or a_dict.get("year")
        raw_cover = cover or a_dict.get("artwork_url") or a_dict.get("cover") or None
        cover = str(raw_cover)[:1000] if raw_cover else None
        tracks_count = tracks_count if tracks_count is not None else a_dict.get("tracks_count", 0)
        raw_ext = external_url or a_dict.get("external_url")
        external_url = str(raw_ext)[:1000] if raw_ext else None

    final_subtitle = (subtitle or (f"{artist} · альбом" if artist else "Альбом"))[:255]

    stmt = select(UserSavedAlbum).where(
        UserSavedAlbum.user_id == current_user.id,
        UserSavedAlbum.service == service,
        UserSavedAlbum.service_id == service_id,
    )
    res = await db.exec(stmt)
    existing = res.first()
    if existing:
        existing.title = title
        existing.subtitle = final_subtitle
        existing.artist = artist
        existing.year = year
        existing.cover = cover
        existing.tracks_count = tracks_count or 0
        existing.external_url = external_url
        existing.removed = False
        db.add(existing)
        await db.commit()
        await db.refresh(existing)
        return _saved_album_to_read(existing)

    saved = UserSavedAlbum(
        user_id=current_user.id,
        service=service,
        service_id=service_id,
        title=title,
        subtitle=final_subtitle,
        artist=artist,
        year=year,
        cover=cover,
        tracks_count=tracks_count or 0,
        external_url=external_url,
    )
    db.add(saved)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing_after = (await db.exec(stmt)).first()
        if existing_after:
            return _saved_album_to_read(existing_after)
        raise
    await db.refresh(saved)
    return _saved_album_to_read(saved)


@router.delete(
    "/albums/{service}/{service_id}/library", status_code=status.HTTP_204_NO_CONTENT
)
async def remove_album_from_library(
    service: ServiceName,
    service_id: ServiceId,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Remove an album from the user's library."""
    if current_user.id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized"
        )
    stmt = select(UserSavedAlbum).where(
        UserSavedAlbum.user_id == current_user.id,
        UserSavedAlbum.service == service,
        UserSavedAlbum.service_id == service_id,
    )
    res = await db.exec(stmt)
    existing = res.first()
    if existing:
        if existing.from_service:
            existing.removed = True
            db.add(existing)
        else:
            await db.delete(existing)
        await db.commit()
