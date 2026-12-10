from __future__ import annotations

import asyncio
import logging
import random
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar, Protocol, TypeVar

from app.config import settings

from .base import AdapterError, BaseMusicAdapter
from .dto import (
    SERVICE_CODE_MAP,
    AlbumDTO,
    ArtistDTO,
    ArtistProfileDTO,
    ErrorKind,
    PlaylistDTO,
    SearchResultDTO,
    SearchType,
    Service,
    ServiceErrorDTO,
    TrackDTO,
)
from .spotify import SpotifyAdapter
from .vk import VkMusicAdapter
from .yandex import YandexMusicAdapter
from .youtube_music import YouTubeMusicAdapter

log = logging.getLogger(__name__)

_FRIENDLY_ERROR_MESSAGES: dict[ErrorKind, str] = {
    ErrorKind.TIMEOUT: "Сервис не ответил вовремя",
    ErrorKind.AUTH_FAILED: "Нужно подключить аккаунт заново",
    ErrorKind.RATE_LIMIT: "Слишком много запросов, попробуйте позже",
    ErrorKind.QUOTA_EXCEEDED: "Исчерпан лимит запросов к сервису",
    ErrorKind.NOT_SUPPORTED: "Сервис не поддерживается",
    ErrorKind.UNAVAILABLE: "Сервис временно недоступен",
    ErrorKind.UNKNOWN: "Не удалось загрузить данные",
}


def _friendly_error_message(kind: ErrorKind) -> str:
    return _FRIENDLY_ERROR_MESSAGES.get(kind, "Не удалось загрузить данные")

_K = TypeVar("_K")
_R = TypeVar("_R")


class ServiceCredentials(Protocol):
    @property
    def service(self) -> Service: ...
    token: str | None
    extra_data: str | None
    account_id: str | None


_ARTIST_INDEX_TTL = 3600.0
_ARTIST_PROFILE_TTL = 1200.0
_ALBUM_EDITION_RE = re.compile(r"\s*[\(\[](?:deluxe|remaster(?:ed)?|explicit|expanded|bonus|anniversary|special)[^\)\]]*[\)\]]", re.IGNORECASE)


@dataclass(frozen=True)
class AggregatedArtistAlbum:
    album: AlbumDTO
    sources: tuple[tuple[Service, str, str | None], ...]


@dataclass(frozen=True)
class AggregatedArtistProfile:
    service: Service
    service_id: str
    name: str
    genres: tuple[str, ...]
    artwork_url: str | None
    external_url: str | None
    description: str | None
    sources: tuple[ArtistDTO, ...]
    albums: tuple[AggregatedArtistAlbum, ...]
    top_tracks: tuple[TrackDTO, ...]
    related_artists: tuple[ArtistDTO, ...]
    errors: tuple[ServiceErrorDTO, ...]


class MusicAggregator:
    """Aggregates searches and track/media retrieval across music services.

    Supports dynamic adapter registration, user-scoped adapters with individual
    authorization credentials, and personal library retrieval (playlists, favorites).
    """

    REQUEST_TIMEOUT_SECONDS: float = 10.0

    ADAPTER_CLASSES: ClassVar[dict[Service, type[BaseMusicAdapter]]] = {
        Service.YANDEX: YandexMusicAdapter,
        Service.YOUTUBE: YouTubeMusicAdapter,
        Service.VK: VkMusicAdapter,
        Service.SPOTIFY: SpotifyAdapter,
    }

    def __init__(self) -> None:
        self._adapters: dict[Service, BaseMusicAdapter] = {}
        self._artist_id_index: dict[tuple[Service, str], tuple[float, str | None]] = {}
        self._artist_profile_cache: dict[str, tuple[float, AggregatedArtistProfile]] = {}
        self._artist_profile_inflight: dict[str, asyncio.Future[AggregatedArtistProfile | None]] = {}
        self._artist_radio_cache: dict[str, tuple[float, list[TrackDTO]]] = {}
        self._artist_tracks_cache: dict[str, tuple[float, list[TrackDTO]]] = {}
        self._artist_radio_used_seeds: dict[str, set[str]] = {}
        self._track_radio_cache: dict[str, tuple[float, list[TrackDTO]]] = {}
        self._track_radio_used_seeds: dict[str, set[str]] = {}
        self._init_adapters()

    def _init_adapters(self) -> None:
        # 1. Initialize Yandex Music adapter
        try:
            self._adapters[Service.YANDEX] = YandexMusicAdapter(token=settings.YANDEX_MUSIC_TOKEN)
            log.info("YandexMusicAdapter initialized successfully.")
        except Exception as e:  # noqa: BLE001
            log.warning("Could not initialize Yandex adapter: %s", e)

        # 2. Initialize YouTube Music adapter
        try:
            self._adapters[Service.YOUTUBE] = YouTubeMusicAdapter()
            log.info("YouTubeMusicAdapter initialized successfully.")
        except Exception as e:  # noqa: BLE001
            log.warning("Could not initialize YouTube adapter: %s", e)

    def register_adapter(self, adapter: BaseMusicAdapter) -> None:
        """Register an adapter for a service dynamically."""
        self._adapters[adapter.service] = adapter
        log.info("Registered adapter for %s", adapter.service)

    def unregister_adapter(self, service: Service) -> None:
        """Unregister an adapter for a service."""
        if service in self._adapters:
            del self._adapters[service]

    def get_adapter(self, service: Service) -> BaseMusicAdapter | None:
        return self._adapters.get(service)

    def is_service_online(self, service: Service) -> bool:
        return self.get_adapter(service) is not None

    def get_services_status(self, enabled_services: set[str] | None = None) -> list[dict[str, Any]]:
        """Returns the list of supported services and their availability status matching frontend `Service[]`."""
        all_supported = [
            (Service.YANDEX, "ЯМ", "Яндекс Музыка", "Яндекс"),
            (Service.YOUTUBE, "YT", "YouTube", "YouTube"),
            (Service.VK, "VK", "VK Музыка", "VK"),
            (Service.SPOTIFY, "SP", "Spotify", "Spotify"),
            (Service.SOUNDCLOUD, "SC", "SoundCloud", "SoundCloud"),
        ]

        result = []
        for s_enum, code, name, short_name in all_supported:
            adapter = self._adapters.get(s_enum)
            is_online = adapter is not None
            if enabled_services is not None:
                is_online = is_online and (code in enabled_services or s_enum.value in enabled_services)

            result.append({
                "code": code,
                "name": name,
                "shortName": short_name,
                "service": s_enum.value,
                "online": is_online,
            })
        return result

    def create_user_adapter(
        self,
        service: Service,
        token: str | None = None,
        extra_data: str | None = None,
    ) -> BaseMusicAdapter | None:
        """Creates or returns an adapter instance configured with the user's specific credentials."""
        adapter_cls = self.ADAPTER_CLASSES.get(service)
        if adapter_cls:
            user_adapter = adapter_cls.create_from_credentials(token=token, extra_data=extra_data)
            if user_adapter:
                return user_adapter

        return self.get_adapter(service)

    async def _gather_with_timeout(
        self,
        items: Sequence[_K],
        worker: Callable[[_K], Awaitable[_R]],
        service_of: Callable[[_K], Service],
        error_result: Callable[[Service, ErrorKind, str], _R],
        action_label: str,
    ) -> list[_R]:
        """Run per-service async calls concurrently with a per-service timeout and error capture."""
        if not items:
            return []

        async def _run_one(item: _K) -> _R:
            srv = service_of(item)
            try:
                return await asyncio.wait_for(
                    worker(item),
                    timeout=self.REQUEST_TIMEOUT_SECONDS,
                )
            except TimeoutError:
                log.warning("Timed out during %s for service %s", action_label, srv.value)
                return error_result(srv, ErrorKind.TIMEOUT, _friendly_error_message(ErrorKind.TIMEOUT))
            except AdapterError as e:
                log.warning("%s failed for service %s (%s): %s", action_label, srv.value, e.kind.value, e)
                return error_result(srv, e.kind, _friendly_error_message(e.kind))
            except Exception as e:  # noqa: BLE001
                log.warning("%s failed for service %s: %s", action_label, srv.value, e)
                return error_result(srv, ErrorKind.UNAVAILABLE, _friendly_error_message(ErrorKind.UNAVAILABLE))

        return list(await asyncio.gather(*(_run_one(item) for item in items), return_exceptions=False))

    async def get_all_user_playlists(
        self,
        accounts: Sequence[ServiceCredentials],
        limit: int = 50,
        adapters: Mapping[Service, BaseMusicAdapter | None] | None = None,
    ) -> tuple[list[PlaylistDTO], list[ServiceErrorDTO]]:
        """Fetch playlists concurrently across all given user service accounts."""
        async def _fetch(acc: ServiceCredentials) -> tuple[list[PlaylistDTO], ServiceErrorDTO | None]:
            items = await self.get_user_playlists(
                service=acc.service,
                token=acc.token,
                extra_data=acc.extra_data,
                account_id=acc.account_id,
                limit=limit,
                adapter=adapters.get(acc.service) if adapters else None,
            )
            return items, None

        results = await self._gather_with_timeout(
            accounts,
            _fetch,
            lambda acc: acc.service,
            lambda srv, kind, msg: ([], ServiceErrorDTO(service=srv, kind=kind, message=msg)),
            "get_user_playlists",
        )
        playlists: list[PlaylistDTO] = []
        errors: list[ServiceErrorDTO] = []
        for batch, err in results:
            playlists.extend(batch)
            if err:
                errors.append(err)
        return playlists, errors

    async def get_all_user_favorites(
        self,
        accounts: Sequence[ServiceCredentials],
        limit: int = 50,
    ) -> tuple[list[TrackDTO], list[ServiceErrorDTO]]:
        """Fetch favorite tracks concurrently across all given user service accounts."""
        async def _fetch(acc: ServiceCredentials) -> tuple[list[TrackDTO], ServiceErrorDTO | None]:
            items = await self.get_user_favorites(
                service=acc.service,
                token=acc.token,
                extra_data=acc.extra_data,
                account_id=acc.account_id,
                limit=limit,
            )
            return items, None

        results = await self._gather_with_timeout(
            accounts,
            _fetch,
            lambda acc: acc.service,
            lambda srv, kind, msg: ([], ServiceErrorDTO(service=srv, kind=kind, message=msg)),
            "get_user_favorites",
        )
        tracks: list[TrackDTO] = []
        errors: list[ServiceErrorDTO] = []
        for batch, err in results:
            tracks.extend(batch)
            if err:
                errors.append(err)
        return tracks, errors

    async def get_user_playlists(
        self,
        service: Service,
        token: str | None = None,
        extra_data: str | None = None,
        account_id: str | None = None,
        limit: int = 50,
        adapter: BaseMusicAdapter | None = None,
    ) -> list[PlaylistDTO]:
        adapter = adapter or self.create_user_adapter(service, token=token, extra_data=extra_data)
        if not adapter:
            return []
        return await asyncio.to_thread(adapter.get_user_playlists, account_id=account_id, limit=limit)

    async def get_user_albums(
        self,
        service: Service,
        token: str | None = None,
        extra_data: str | None = None,
        account_id: str | None = None,
        limit: int = 50,
        adapter: BaseMusicAdapter | None = None,
    ) -> list[AlbumDTO]:
        adapter = adapter or self.create_user_adapter(service, token=token, extra_data=extra_data)
        if not adapter:
            return []
        return await asyncio.to_thread(adapter.get_user_albums, account_id=account_id, limit=limit)

    async def get_user_favorites(
        self,
        service: Service,
        token: str | None = None,
        extra_data: str | None = None,
        account_id: str | None = None,
        limit: int = 50,
    ) -> list[TrackDTO]:
        adapter = self.create_user_adapter(service, token=token, extra_data=extra_data)
        if not adapter:
            return []
        return await asyncio.to_thread(adapter.get_user_favorites, account_id=account_id, limit=limit)

    async def set_track_like(
        self,
        service: Service,
        service_id: str,
        liked: bool,
        token: str | None = None,
        extra_data: str | None = None,
        account_id: str | None = None,
        adapter: BaseMusicAdapter | None = None,
    ) -> bool:
        """Sync like / unlike state with external service. Returns True if sync succeeded."""
        adapter = adapter or self.create_user_adapter(service, token=token, extra_data=extra_data)
        if not adapter:
            return False
        return await asyncio.to_thread(adapter.set_track_like, service_id, liked)

    async def search(
        self,
        query: str,
        services: list[Service] | None = None,
        types: frozenset[SearchType] = frozenset({SearchType.TRACK}),
        limit_per_service: int = 10,
        user_adapters: dict[Service, BaseMusicAdapter] | None = None,
        offset: int = 0,
    ) -> SearchResultDTO:
        # If no specific services requested, try all supported services
        if not services:
            services = [Service.YANDEX, Service.YOUTUBE, Service.VK, Service.SPOTIFY, Service.SOUNDCLOUD]
            services += [s for s in (user_adapters or {}) if s not in services]

        # Resolve requested services
        target_services: list[Service] = []
        missing_services: list[Service] = []
        for resolved in services:
            # Check if user has a custom adapter or global adapter is registered
            adapter = (user_adapters and user_adapters.get(resolved)) or self._adapters.get(resolved)
            if adapter and resolved not in target_services:
                target_services.append(resolved)
            elif not adapter and resolved not in missing_services:
                missing_services.append(resolved)

        async def _query_service(srv: Service) -> SearchResultDTO:
            adapter = (user_adapters and user_adapters.get(srv)) or self._adapters[srv]
            return await asyncio.to_thread(adapter.search, query, types, limit_per_service, offset)

        results = await self._gather_with_timeout(
            target_services,
            _query_service,
            lambda srv: srv,
            lambda srv, kind, msg: SearchResultDTO(
                query=query,
                errors=(ServiceErrorDTO(service=srv, kind=kind, message=msg),),
            ),
            "search",
        )

        all_tracks: list[TrackDTO] = []
        all_artists: list[ArtistDTO] = []
        all_albums: list[AlbumDTO] = []
        all_playlists: list[PlaylistDTO] = []
        all_errors: list[ServiceErrorDTO] = []
        best_track_ranks: dict[str, dict[Service, int]] = {}
        best_artist_ranks: dict[str, dict[Service, int]] = {}

        # Record missing adapter errors
        for m in missing_services:
            all_errors.append(
                ServiceErrorDTO(
                    service=m,
                    kind=ErrorKind.NOT_SUPPORTED,
                    message=f"Адаптер для сервиса {m.value} ещё не подключён или недоступен",
                )
            )

        for r in results:
            for rank, t in enumerate(r.tracks):
                key = self._track_key(t)
                svc_ranks = best_track_ranks.setdefault(key, {})
                if t.service not in svc_ranks or rank < svc_ranks[t.service]:
                    svc_ranks[t.service] = rank

            for rank, a in enumerate(r.artists):
                key = self._norm_text(a.name)
                svc_ranks = best_artist_ranks.setdefault(key, {})
                if a.service not in svc_ranks or rank < svc_ranks[a.service]:
                    svc_ranks[a.service] = rank

            all_tracks.extend(r.tracks)
            all_artists.extend(r.artists)
            all_albums.extend(r.albums)
            all_playlists.extend(r.playlists)
            all_errors.extend(r.errors)

        merged_tracks = self._rank_tracks(self._aggregate_tracks(all_tracks), query, best_track_ranks)
        merged_artists = self._rank_artists(self._aggregate_artists(all_artists), query, best_artist_ranks)
        self._index_artists_from_results(all_artists, all_tracks)

        return SearchResultDTO(
            query=query,
            tracks=tuple(merged_tracks),
            artists=tuple(merged_artists),
            albums=tuple(all_albums),
            playlists=tuple(all_playlists),
            errors=tuple(all_errors),
            has_more=any(r.has_more for r in results),
        )

    @staticmethod
    def _norm_text(value: str) -> str:
        return " ".join("".join(ch for ch in value.casefold() if ch.isalnum() or ch.isspace()).split())

    @classmethod
    def _track_key(cls, track: TrackDTO) -> str:
        return f"{cls._norm_text(track.title)}::{cls._norm_text(track.artist_display)}"

    def _rank_tracks(
        self,
        tracks: list[TrackDTO],
        query: str,
        best_ranks: dict[str, dict[Service, int]],
    ) -> list[TrackDTO]:
        """Rank merged tracks by multi-service RRF position and text match to `query`."""
        norm_q = self._norm_text(query)
        q_tokens = norm_q.split()

        def _score(track: TrackDTO) -> float:
            norm_title = self._norm_text(track.title)
            norm_artist = self._norm_text(track.artist_display)
            combined = f"{norm_title} {norm_artist}"

            if norm_q and (norm_title == norm_q or norm_artist == norm_q):
                text_score = 3.0
            elif norm_q and (norm_title.startswith(norm_q) or norm_artist.startswith(norm_q)):
                text_score = 2.0
            elif q_tokens and all(tok in combined for tok in q_tokens):
                text_score = 1.2
            elif q_tokens and any(tok in combined for tok in q_tokens):
                text_score = 0.4
            else:
                text_score = 0.0

            svc_ranks = best_ranks.get(self._track_key(track), {})
            rrf = sum(1.0 / (5 + rank) for rank in svc_ranks.values())
            meta = (0.05 if track.is_playable else 0.0) + (0.02 if track.artwork_url else 0.0) + (0.01 if track.duration_ms else 0.0)
            return text_score + rrf + meta

        return sorted(tracks, key=_score, reverse=True)

    def _aggregate_tracks(self, tracks: list[TrackDTO]) -> list[TrackDTO]:
        """Groups matching tracks across services to combine `sources` tags (e.g. ['ЯМ', 'YT'])."""
        by_key: dict[str, list[TrackDTO]] = {}
        for t in tracks:
            by_key.setdefault(self._track_key(t), []).append(t)

        merged: list[TrackDTO] = []
        for group in by_key.values():
            primary = group[0]
            sources: list[str] = []
            source_keys: list[str] = []
            for item in group:
                code = SERVICE_CODE_MAP.get(item.service, str(item.service.value).upper()[:2])
                if code not in sources:
                    sources.append(code)
                    source_keys.append(item.track_key)

            updated = TrackDTO(
                service=primary.service,
                service_id=primary.service_id,
                title=primary.title,
                artists=primary.artists,
                is_playable=primary.is_playable,
                artist_ids=primary.artist_ids,
                duration_ms=primary.duration_ms,
                album=primary.album,
                playback=primary.playback,
                direct_audio_url=primary.direct_audio_url,
                external_url=primary.external_url,
                artwork_url=primary.artwork_url,
                sources=tuple(sources),
                source_keys=tuple(source_keys),
                edited=primary.edited,
                liked=primary.liked,
            )
            merged.append(updated)

        return merged

    def _rank_artists(
        self,
        artists: list[ArtistDTO],
        query: str,
        best_ranks: dict[str, dict[Service, int]],
    ) -> list[ArtistDTO]:
        """Rank merged artists by multi-service RRF position and text match to `query`."""
        norm_q = self._norm_text(query)
        q_tokens = norm_q.split()

        def _score(artist: ArtistDTO) -> float:
            norm_name = self._norm_text(artist.name)

            if norm_q and norm_name == norm_q:
                text_score = 3.0
            elif norm_q and norm_name.startswith(norm_q):
                text_score = 2.0
            elif q_tokens and all(tok in norm_name for tok in q_tokens):
                text_score = 1.2
            elif q_tokens and any(tok in norm_name for tok in q_tokens):
                text_score = 0.4
            else:
                text_score = 0.0

            svc_ranks = best_ranks.get(self._norm_text(artist.name), {})
            rrf = sum(1.0 / (5 + rank) for rank in svc_ranks.values())
            # meta = (0.05 if artist.is_playable else 0.0) + (0.02 if artist.artwork_url else 0.0) + (0.01 if artist.duration_ms else 0.0)
            meta = 0.02 if artist.artwork_url else 0.0
            return text_score + rrf + meta

        return sorted(artists, key=_score, reverse=True)

    def _aggregate_artists(self, artists: list[ArtistDTO]) -> list[ArtistDTO]:
        """Groups matching artists across services to combine `sources` tags (e.g. ['ЯМ', 'YT'])."""
        by_key: dict[str, list[ArtistDTO]] = {}
        for a in artists:
            by_key.setdefault(self._norm_text(a.name), []).append(a)

        merged: list[ArtistDTO] = []
        for group in by_key.values():
            primary = group[0]
            sources: list[str] = []
            source_keys: list[str] = []
            for item in group:
                code = SERVICE_CODE_MAP.get(item.service, str(item.service.value).upper()[:2])
                if code not in sources:
                    sources.append(code)
                    source_keys.append(item.artist_key)

            updated = ArtistDTO(
                service=primary.service,
                service_id=primary.service_id,
                name=primary.name,
                genres=primary.genres,
                artwork_url=primary.artwork_url,
                external_url=primary.external_url,
                sources=tuple(sources),
                source_keys=tuple(source_keys),
            )
            merged.append(updated)

        return merged

    async def get_track(
        self,
        service: Service,
        service_id: str,
        adapter: BaseMusicAdapter | None = None,
    ) -> TrackDTO | None:
        adapter = adapter or self.get_adapter(service)
        if not adapter:
            return None
        return await asyncio.to_thread(adapter.get_track, service_id)

    async def get_album(
        self,
        service: Service,
        service_id: str,
        adapter: BaseMusicAdapter | None = None,
    ) -> AlbumDTO | None:
        adapter = adapter or self.get_adapter(service)
        if not adapter:
            return None
        return await asyncio.to_thread(adapter.get_album, service_id)

    async def get_artist(self, service: Service, service_id: str) -> ArtistDTO | None:
        adapter = self.get_adapter(service)
        if not adapter:
            return None
        return await asyncio.to_thread(adapter.get_artist, service_id)

    def _index_artist_id(self, service: Service, name: str, service_id: str | None) -> None:
        norm = self._norm_text(name)
        if not norm:
            return
        if len(self._artist_id_index) >= 2000:
            self._artist_id_index.clear()
        self._artist_id_index[(service, norm)] = (time.monotonic(), service_id)

    def _lookup_indexed_artist_id(self, service: Service, norm_name: str) -> tuple[bool, str | None]:
        entry = self._artist_id_index.get((service, norm_name))
        if not entry:
            return False, None
        ts, sid = entry
        if (time.monotonic() - ts) >= _ARTIST_INDEX_TTL:
            self._artist_id_index.pop((service, norm_name), None)
            return False, None
        return True, sid

    def _index_artists_from_results(self, artists: Sequence[ArtistDTO], tracks: Sequence[TrackDTO]) -> None:
        for a in artists:
            self._index_artist_id(a.service, a.name, a.service_id)
        for t in tracks:
            if t.artist_ids and len(t.artist_ids) == len(t.artists):
                for name, aid in zip(t.artists, t.artist_ids, strict=False):
                    if aid:
                        self._index_artist_id(t.service, name, aid)

    @classmethod
    def _album_dedup_key(cls, album: AlbumDTO) -> tuple[str, int | None]:
        cleaned = _ALBUM_EDITION_RE.sub("", album.title).strip()
        return cls._norm_text(cleaned or album.title), album.year

    async def _fetch_single_artist_profile(
        self,
        service: Service,
        service_id: str,
        adapter: BaseMusicAdapter,
    ) -> ArtistProfileDTO | None:
        fn = getattr(adapter, "get_artist_profile", None)
        if callable(fn):
            profile = await asyncio.wait_for(
                asyncio.to_thread(fn, service_id),
                timeout=self.REQUEST_TIMEOUT_SECONDS,
            )
            if isinstance(profile, ArtistProfileDTO):
                self._index_artist_id(service, profile.artist.name, profile.artist.service_id)
                return profile
        dto = await asyncio.wait_for(
            asyncio.to_thread(adapter.get_artist, service_id),
            timeout=self.REQUEST_TIMEOUT_SECONDS,
        )
        if dto is None:
            return None
        self._index_artist_id(service, dto.name, dto.service_id)
        return ArtistProfileDTO(artist=dto)

    async def _resolve_artist_profile_by_name(
        self,
        service: Service,
        artist_name: str,
        adapter: BaseMusicAdapter,
    ) -> tuple[ArtistProfileDTO | None, ServiceErrorDTO | None]:
        norm = self._norm_text(artist_name)
        hit, cached_id = self._lookup_indexed_artist_id(service, norm)
        try:
            if not hit:
                res = await asyncio.wait_for(
                    asyncio.to_thread(adapter.search, artist_name, frozenset({SearchType.ARTIST}), 3, 0),
                    timeout=self.REQUEST_TIMEOUT_SECONDS,
                )
                exact = next((a for a in res.artists if self._norm_text(a.name) == norm), None)
                matched = exact or (res.artists[0] if res.artists and norm in self._norm_text(res.artists[0].name) else None)
                cached_id = matched.service_id if matched else None
                self._index_artist_id(service, artist_name, cached_id)
            if not cached_id:
                return None, None
            profile = await self._fetch_single_artist_profile(service, cached_id, adapter)
            return profile, None
        except AdapterError as e:
            return None, ServiceErrorDTO(
                service=service,
                kind=e.kind,
                message=_friendly_error_message(e.kind),
                status_code=e.status_code,
            )
        except TimeoutError:
            return None, ServiceErrorDTO(
                service=service,
                kind=ErrorKind.TIMEOUT,
                message=_friendly_error_message(ErrorKind.TIMEOUT),
            )
        except Exception as e:  # noqa: BLE001
            log.warning("Artist lookup failed on %s for %r: %s", service.value, artist_name, e)
            return None, None

    async def get_artist_profile_aggregated(
        self,
        *,
        primary_service: Service | None = None,
        primary_service_id: str | None = None,
        artist_name: str | None = None,
        services: Sequence[Service] = (),
        adapters_by_service: Mapping[Service, BaseMusicAdapter] | None = None,
    ) -> AggregatedArtistProfile | None:
        adapters = dict(adapters_by_service or {})
        service_list = tuple(dict.fromkeys(services))
        cache_key = (
            f"{primary_service.value if primary_service else 'none'}:"
            f"{primary_service_id or ''}:{self._norm_text(artist_name or '')}:"
            f"{','.join(sorted(s.value for s in service_list))}"
        )

        cached = self._artist_profile_cache.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < _ARTIST_PROFILE_TTL:
            return cached[1]

        inflight = self._artist_profile_inflight.get(cache_key)
        if inflight is not None:
            return await inflight

        loop = asyncio.get_running_loop()
        future: asyncio.Future[AggregatedArtistProfile | None] = loop.create_future()
        self._artist_profile_inflight[cache_key] = future
        try:
            result = await self._build_artist_profile_aggregated(
                primary_service=primary_service,
                primary_service_id=primary_service_id,
                artist_name=artist_name,
                services=service_list,
                adapters=adapters,
            )
            if result is not None:
                if len(self._artist_profile_cache) >= 150:
                    self._artist_profile_cache.clear()
                self._artist_profile_cache[cache_key] = (time.monotonic(), result)
            future.set_result(result)
            return result
        except BaseException as exc:
            if not future.done():
                future.set_exception(exc)
            raise
        finally:
            self._artist_profile_inflight.pop(cache_key, None)

    async def _build_artist_profile_aggregated(
        self,
        *,
        primary_service: Service | None,
        primary_service_id: str | None,
        artist_name: str | None,
        services: tuple[Service, ...],
        adapters: dict[Service, BaseMusicAdapter],
    ) -> AggregatedArtistProfile | None:
        profiles: list[ArtistProfileDTO] = []
        errors: list[ServiceErrorDTO] = []

        if primary_service and primary_service_id and primary_service not in (Service.VK, Service.LOCAL):
            primary_adapter = adapters.get(primary_service) or self.get_adapter(primary_service)
            if primary_adapter is not None:
                try:
                    primary_profile = await self._fetch_single_artist_profile(
                        primary_service, primary_service_id, primary_adapter,
                    )
                    if primary_profile is not None:
                        profiles.append(primary_profile)
                except AdapterError as e:
                    errors.append(
                        ServiceErrorDTO(
                            service=primary_service,
                            kind=e.kind,
                            message=_friendly_error_message(e.kind),
                            status_code=e.status_code,
                        )
                    )
                except TimeoutError:
                    errors.append(
                        ServiceErrorDTO(
                            service=primary_service,
                            kind=ErrorKind.TIMEOUT,
                            message=_friendly_error_message(ErrorKind.TIMEOUT),
                        )
                    )

        canonical_name = (
            profiles[0].artist.name
            if profiles
            else (artist_name.strip() if artist_name else "")
        )
        if not canonical_name:
            return None

        secondary_tasks = []
        for svc in services:
            if svc in (Service.VK, Service.LOCAL, Service.SOUNDCLOUD):
                continue
            if profiles and svc == profiles[0].artist.service:
                continue
            adapter = adapters.get(svc) or self.get_adapter(svc)
            if adapter is None:
                continue
            secondary_tasks.append(self._resolve_artist_profile_by_name(svc, canonical_name, adapter))

        if secondary_tasks:
            secondary_results = await asyncio.gather(*secondary_tasks)
            for prof, err in secondary_results:
                if prof is not None:
                    profiles.append(prof)
                if err is not None:
                    errors.append(err)

        local_tracks: list[TrackDTO] = []
        local_adapter = adapters.get(Service.LOCAL)
        if local_adapter is not None:
            norm_target = self._norm_text(canonical_name)
            try:
                local_res = local_adapter.search(canonical_name, frozenset({SearchType.TRACK}), 20, 0)
                local_tracks = [
                    t for t in local_res.tracks
                    if any(self._norm_text(a) == norm_target for a in t.artists)
                ]
            except Exception:  # noqa: BLE001
                local_tracks = []

        if not profiles and not local_tracks:
            return None

        primary_artist = profiles[0].artist if profiles else ArtistDTO(
            service=Service.LOCAL,
            service_id=canonical_name,
            name=canonical_name,
        )

        # Merge genres
        genres_out: list[str] = []
        seen_genres: set[str] = set()
        for p in profiles:
            for g in p.artist.genres:
                gl = g.strip().casefold()
                if gl and gl not in seen_genres:
                    seen_genres.add(gl)
                    genres_out.append(g.strip())

        artwork_url = next((p.artist.artwork_url for p in profiles if p.artist.artwork_url), None)
        description = next((p.description for p in profiles if p.description), None)

        # Merge albums across services
        album_groups: dict[tuple[str, int | None], list[AlbumDTO]] = {}
        album_order: list[tuple[str, int | None]] = []
        for p in profiles:
            for alb in p.albums:
                key = self._album_dedup_key(alb)
                if key not in album_groups:
                    album_groups[key] = []
                    album_order.append(key)
                if not any(existing.service == alb.service for existing in album_groups[key]):
                    album_groups[key].append(alb)

        merged_albums: list[AggregatedArtistAlbum] = []
        for key in album_order:
            group = album_groups[key]
            best = next((a for a in group if a.artwork_url), group[0])
            sources = tuple((a.service, a.service_id, a.external_url) for a in group)
            merged_albums.append(AggregatedArtistAlbum(album=best, sources=sources))

        merged_albums.sort(key=lambda item: (item.album.year or 0, item.album.title.casefold()), reverse=True)

        # Merge top tracks across services + local uploads
        all_tracks: list[TrackDTO] = list(local_tracks)
        for p in profiles:
            all_tracks.extend(p.top_tracks)
        merged_tracks = tuple(self._aggregate_tracks(all_tracks)[:25])

        # Merge related artists
        related_out: list[ArtistDTO] = []
        seen_related: set[str] = {self._norm_text(canonical_name)}
        for p in profiles:
            for rel in p.related_artists:
                rn = self._norm_text(rel.name)
                if rn and rn not in seen_related:
                    seen_related.add(rn)
                    related_out.append(rel)

        return AggregatedArtistProfile(
            service=primary_artist.service,
            service_id=primary_artist.service_id,
            name=primary_artist.name,
            genres=tuple(genres_out),
            artwork_url=artwork_url,
            external_url=primary_artist.external_url,
            description=description,
            sources=tuple(p.artist for p in profiles),
            albums=tuple(merged_albums),
            top_tracks=merged_tracks,
            related_artists=tuple(related_out[:12]),
            errors=tuple(errors),
        )

    async def get_playlist(
        self,
        service: Service,
        service_id: str,
        adapter: BaseMusicAdapter | None = None,
    ) -> PlaylistDTO | None:
        adapter = adapter or self.get_adapter(service)
        if not adapter:
            return None
        return await asyncio.to_thread(adapter.get_playlist, service_id)

    async def get_similar_tracks(
        self,
        service: Service,
        service_id: str,
        limit: int = 20,
        adapter: BaseMusicAdapter | None = None,
    ) -> list[TrackDTO]:
        adapter = adapter or self.get_adapter(service)
        if not adapter:
            return []
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(adapter.get_similar_tracks, service_id, limit),
                timeout=self.REQUEST_TIMEOUT_SECONDS,
            )
        except Exception as e:  # noqa: BLE001
            log.warning("Similar tracks failed for %s:%s: %s", service.value, service_id, e)
            return []

    async def get_personal_recommendations(
        self,
        service: Service,
        limit: int = 30,
        adapter: BaseMusicAdapter | None = None,
    ) -> list[TrackDTO]:
        adapter = adapter or self.get_adapter(service)
        if not adapter:
            return []
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(adapter.get_personal_recommendations, limit),
                timeout=self.REQUEST_TIMEOUT_SECONDS,
            )
        except Exception as e:  # noqa: BLE001
            log.warning("Personal recommendations failed for %s: %s", service.value, e)
            return []

    def _pick_next_radio_seeds(
        self,
        used_seeds_map: dict[str, set[str]],
        cache_key: str,
        pool: list[TrackDTO],
        initial_seeds: Mapping[Service, str] | None = None,
        avoid_artist_norm: str | None = None,
    ) -> dict[Service, str]:
        used = used_seeds_map.setdefault(cache_key, set())
        for sid in (initial_seeds or {}).values():
            used.add(sid)
        next_seeds: dict[Service, str] = {}
        pool_by_svc: dict[Service, list[TrackDTO]] = {}
        for t in pool:
            if t.service_id not in used:
                pool_by_svc.setdefault(t.service, []).append(t)
        for svc, candidates in pool_by_svc.items():
            preferred = (
                [t for t in candidates if all(self._norm_text(a) != avoid_artist_norm for a in t.artists)]
                if avoid_artist_norm
                else candidates
            )
            pick = random.choice(preferred or candidates)
            next_seeds[svc] = pick.service_id
            used.add(pick.service_id)
        return next_seeds

    def _update_radio_pool(
        self,
        cache: dict[str, tuple[float, list[TrackDTO]]],
        used_seeds_map: dict[str, set[str]],
        cache_key: str,
        existing_pool: list[TrackDTO],
        raw_tracks: list[TrackDTO],
        now: float,
        excluded: set[str],
        limit: int,
    ) -> list[TrackDTO]:
        merged = self._aggregate_tracks(raw_tracks)
        if len(merged) > 2:
            random.shuffle(merged)

        seen_keys = {f"{t.service.value}:{t.service_id}" for t in existing_pool}
        updated_pool = list(existing_pool)
        for t in merged:
            key = f"{t.service.value}:{t.service_id}"
            if key not in seen_keys:
                seen_keys.add(key)
                updated_pool.append(t)

        if updated_pool:
            if len(cache) >= 100:
                cache.clear()
                used_seeds_map.clear()
            cache[cache_key] = (now, updated_pool)

        return [
            t for t in updated_pool
            if f"{t.service.value}:{t.service_id}" not in excluded
        ][:limit]

    async def get_artist_tracks_aggregated(
        self,
        *,
        artist_name: str,
        known_sources: Mapping[Service, str] | None = None,
        services: Sequence[Service] = (),
        adapters_by_service: Mapping[Service, BaseMusicAdapter] | None = None,
        limit: int = 200,
    ) -> tuple[list[TrackDTO], list[ServiceErrorDTO]]:
        adapters = dict(adapters_by_service or {})
        sources_map = dict(known_sources or {})
        norm_name = self._norm_text(artist_name)
        ordered = [*sources_map.keys(), *services]
        service_list = [
            s for s in dict.fromkeys(ordered)
            if s in services and s not in (Service.VK, Service.LOCAL, Service.SOUNDCLOUD)
        ]
        cache_key = (
            f"{norm_name}:{limit}:"
            + ",".join(f"{s.value}={sources_map.get(s, '')}" for s in service_list)
        )
        cached = self._artist_tracks_cache.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < 900.0:
            return cached[1], []

        errors: list[ServiceErrorDTO] = []

        async def _fetch_one(svc: Service) -> list[TrackDTO]:
            adapter = adapters.get(svc) or self.get_adapter(svc)
            if adapter is None:
                return []
            artist_id = sources_map.get(svc)
            if not artist_id:
                hit, indexed_id = self._lookup_indexed_artist_id(svc, norm_name)
                artist_id = indexed_id if hit else None
            if not artist_id:
                return []
            try:
                return await asyncio.wait_for(
                    asyncio.to_thread(adapter.get_artist_tracks, artist_id, limit),
                    timeout=self.REQUEST_TIMEOUT_SECONDS * 2,
                )
            except AdapterError as e:
                errors.append(
                    ServiceErrorDTO(
                        service=svc,
                        kind=e.kind,
                        message=_friendly_error_message(e.kind),
                        status_code=e.status_code,
                    )
                )
            except TimeoutError:
                errors.append(
                    ServiceErrorDTO(
                        service=svc,
                        kind=ErrorKind.TIMEOUT,
                        message=_friendly_error_message(ErrorKind.TIMEOUT),
                    )
                )
            except Exception as e:  # noqa: BLE001
                log.warning("Artist tracks failed on %s for %r: %s", svc.value, artist_name, e)
            return []

        results = await asyncio.gather(*(_fetch_one(svc) for svc in service_list))
        merged = self._aggregate_tracks([t for batch in results for t in batch])[:limit]
        if merged and not errors:
            if len(self._artist_tracks_cache) >= 100:
                self._artist_tracks_cache.clear()
            self._artist_tracks_cache[cache_key] = (time.monotonic(), merged)
        return merged, errors

    async def get_artist_radio_aggregated(
        self,
        *,
        artist_name: str,
        known_sources: Mapping[Service, str] | None = None,
        seed_tracks: Mapping[Service, str] | None = None,
        services: Sequence[Service] = (),
        adapters_by_service: Mapping[Service, BaseMusicAdapter] | None = None,
        exclude: set[str] | None = None,
        limit: int = 20,
    ) -> tuple[list[TrackDTO], list[ServiceErrorDTO]]:
        adapters = dict(adapters_by_service or {})
        service_list = tuple(dict.fromkeys(services))
        norm_name = self._norm_text(artist_name)
        if not norm_name or limit <= 0:
            return [], []

        excluded = exclude or set()
        cache_key = f"{norm_name}:{','.join(sorted(s.value for s in service_list))}"
        now = time.monotonic()

        cached = self._artist_radio_cache.get(cache_key)
        existing_pool = cached[1] if cached and (now - cached[0]) < 900.0 else []
        if existing_pool:
            available = [
                t for t in existing_pool
                if f"{t.service.value}:{t.service_id}" not in excluded
            ]
            if len(available) >= min(limit, 6) or not excluded:
                return available[:limit], []

        sources_map = dict(known_sources or {})
        seeds_map = dict(seed_tracks or {})
        errors: list[ServiceErrorDTO] = []

        # If continuing an endless stream and cached pool ran low, walk to a fresh seed track
        # (preferring tracks by other artists so radio expands outward instead of repeating)
        if excluded and existing_pool:
            seeds_map = self._pick_next_radio_seeds(
                self._artist_radio_used_seeds,
                cache_key,
                existing_pool,
                initial_seeds=seeds_map,
                avoid_artist_norm=norm_name,
            )

        async def _fetch_one(svc: Service) -> list[TrackDTO]:
            adapter = adapters.get(svc) or self.get_adapter(svc)
            if adapter is None:
                return []
            artist_id = sources_map.get(svc)
            if not artist_id:
                hit, indexed_id = self._lookup_indexed_artist_id(svc, norm_name)
                if hit and indexed_id:
                    artist_id = indexed_id
            seed_track_id = seeds_map.get(svc)
            try:
                if excluded and seed_track_id:
                    return await asyncio.wait_for(
                        asyncio.to_thread(adapter.get_similar_tracks, seed_track_id, limit),
                        timeout=self.REQUEST_TIMEOUT_SECONDS,
                    )
                return await asyncio.wait_for(
                    asyncio.to_thread(
                        adapter.get_artist_radio,
                        artist_id or "",
                        artist_name=artist_name,
                        seed_track_id=seed_track_id,
                        limit=limit,
                    ),
                    timeout=self.REQUEST_TIMEOUT_SECONDS,
                )
            except AdapterError as e:
                errors.append(
                    ServiceErrorDTO(
                        service=svc,
                        kind=e.kind,
                        message=_friendly_error_message(e.kind),
                        status_code=e.status_code,
                    )
                )
                return []
            except TimeoutError:
                errors.append(
                    ServiceErrorDTO(
                        service=svc,
                        kind=ErrorKind.TIMEOUT,
                        message=_friendly_error_message(ErrorKind.TIMEOUT),
                    )
                )
                return []
            except Exception as e:  # noqa: BLE001
                log.warning("Artist radio failed for %s (%r): %s", svc.value, artist_name, e)
                return []

        tasks = [
            _fetch_one(svc)
            for svc in service_list
            if svc not in (Service.LOCAL, Service.SOUNDCLOUD)
        ]
        batches = await asyncio.gather(*tasks) if tasks else []

        raw_tracks: list[TrackDTO] = []
        for batch in batches:
            raw_tracks.extend(batch)

        tracks = self._update_radio_pool(
            self._artist_radio_cache,
            self._artist_radio_used_seeds,
            cache_key,
            existing_pool,
            raw_tracks,
            now,
            excluded,
            limit,
        )
        return tracks, errors

    async def get_track_radio_aggregated(
        self,
        *,
        seed_service: Service,
        seed_service_id: str,
        title: str = "",
        artist: str = "",
        services: Sequence[Service] = (),
        adapters_by_service: Mapping[Service, BaseMusicAdapter] | None = None,
        exclude: set[str] | None = None,
        limit: int = 20,
    ) -> tuple[list[TrackDTO], list[ServiceErrorDTO]]:
        adapters = dict(adapters_by_service or {})
        service_list = tuple(dict.fromkeys(services))
        if limit <= 0:
            return [], []
        if seed_service == Service.LOCAL and not (title.strip() or artist.strip()):
            return [], []

        excluded = set(exclude or set())
        if seed_service != Service.LOCAL and seed_service_id:
            excluded.add(f"{seed_service.value}:{seed_service_id}")

        svc_key = ",".join(sorted(s.value for s in service_list))
        if seed_service == Service.LOCAL:
            cache_key = f"local:{self._norm_text(artist)}:{self._norm_text(title)}:{svc_key}"
        else:
            cache_key = f"{seed_service.value}:{seed_service_id}:{svc_key}"

        now = time.monotonic()
        cached = self._track_radio_cache.get(cache_key)
        existing_pool = cached[1] if cached and (now - cached[0]) < 900.0 else []
        if existing_pool:
            available = [
                t for t in existing_pool
                if f"{t.service.value}:{t.service_id}" not in excluded
            ]
            if len(available) >= min(limit, 6) or not exclude:
                return available[:limit], []

        seeds_map: dict[Service, str] = {}
        if exclude and existing_pool:
            initial: dict[Service, str] = (
                {seed_service: seed_service_id}
                if seed_service != Service.LOCAL and seed_service_id
                else {}
            )
            seeds_map = self._pick_next_radio_seeds(
                self._track_radio_used_seeds,
                cache_key,
                existing_pool,
                initial_seeds=initial,
            )
        elif seed_service != Service.LOCAL and seed_service_id:
            seeds_map[seed_service] = seed_service_id

        search_query = f"{artist} {title}".strip()
        errors: list[ServiceErrorDTO] = []

        async def _fetch_one(svc: Service) -> list[TrackDTO]:
            adapter = adapters.get(svc) or self.get_adapter(svc)
            if adapter is None:
                return []
            target_track_id = seeds_map.get(svc)
            try:
                if not target_track_id and search_query and not (exclude and existing_pool):
                    search_res = await asyncio.wait_for(
                        asyncio.to_thread(adapter.search, search_query, frozenset({SearchType.TRACK}), 1, 0),
                        timeout=self.REQUEST_TIMEOUT_SECONDS,
                    )
                    if search_res.tracks:
                        target_track_id = search_res.tracks[0].service_id
                if not target_track_id:
                    return []
                return await asyncio.wait_for(
                    asyncio.to_thread(adapter.get_similar_tracks, target_track_id, limit),
                    timeout=self.REQUEST_TIMEOUT_SECONDS,
                )
            except AdapterError as e:
                errors.append(
                    ServiceErrorDTO(
                        service=svc,
                        kind=e.kind,
                        message=_friendly_error_message(e.kind),
                        status_code=e.status_code,
                    )
                )
                return []
            except TimeoutError:
                errors.append(
                    ServiceErrorDTO(
                        service=svc,
                        kind=ErrorKind.TIMEOUT,
                        message=_friendly_error_message(ErrorKind.TIMEOUT),
                    )
                )
                return []
            except Exception as e:  # noqa: BLE001
                log.warning("Track radio failed for %s (%s:%s): %s", svc.value, seed_service.value, seed_service_id, e)
                return []

        active_services = [
            svc for svc in service_list
            if svc not in (Service.LOCAL, Service.SOUNDCLOUD)
        ]
        if not active_services and seed_service not in (Service.LOCAL, Service.SOUNDCLOUD):
            active_services = [seed_service]

        batches = await asyncio.gather(*[_fetch_one(svc) for svc in active_services]) if active_services else []
        raw_tracks: list[TrackDTO] = []
        for batch in batches:
            raw_tracks.extend(batch)

        tracks = self._update_radio_pool(
            self._track_radio_cache,
            self._track_radio_used_seeds,
            cache_key,
            existing_pool,
            raw_tracks,
            now,
            excluded,
            limit,
        )
        return tracks, errors


aggregator = MusicAggregator()
