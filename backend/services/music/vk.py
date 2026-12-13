"""Неофициальный адаптер VK Музыки на базе библиотеки vkpymusic.

Форматы service_id:
    трек      "{owner_id}_{audio_id}"                (допускается суффикс "_{access_key}")
    плейлист  "{owner_id}_{playlist_id}"             (допускается суффикс "_{access_key}")
    артист    не поддерживается

Токен и user agent: vkpymusic.TokenReceiver (логин/пароль, SMS, captcha).
"""
import contextlib
import json
import logging
import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, ClassVar

from curl_cffi.requests.exceptions import RequestException, Timeout
from vkpymusic import Service as VkService
from vkpymusic.models import Song
from vkpymusic.vk_api import VkApiException, VkApiRequestBuilder, make_request

from .base import AdapterError, BaseMusicAdapter
from .dto import (
    AlbumDTO,
    ArtistDTO,
    ErrorKind,
    FavoriteSyncResult,
    PlaylistDTO,
    SearchResultDTO,
    SearchType,
    Service,
    ServiceErrorDTO,
    TrackDTO,
)

log = logging.getLogger(__name__)

_WEB_URL = "https://vk.com"

_PAGE_SIZE = 100
_MAX_PLAYLIST_SCAN_PAGES = 10

_TRACK_ID_RE = re.compile(r"^(-?\d+)_(\d+)(?:_(\w+))?$")
_PLAYLIST_ID_RE = _TRACK_ID_RE

# https://dev.vk.com/ru/reference/errors
_ERROR_KINDS: dict[int, ErrorKind] = {
    5: ErrorKind.AUTH_FAILED,       # user authorization failed
    17: ErrorKind.AUTH_FAILED,      # validation required
    6: ErrorKind.RATE_LIMIT,        # too many requests per second
    9: ErrorKind.RATE_LIMIT,        # flood control
    14: ErrorKind.RATE_LIMIT,       # captcha needed
    29: ErrorKind.QUOTA_EXCEEDED,   # rate limit reached
    10: ErrorKind.UNAVAILABLE,      # internal server error
    15: ErrorKind.UNAVAILABLE,      # access denied
    18: ErrorKind.UNAVAILABLE,      # user deleted or banned
    113: ErrorKind.UNAVAILABLE,     # invalid user id
    201: ErrorKind.UNAVAILABLE,     # audio access denied
    203: ErrorKind.UNAVAILABLE,     # access to group denied
}


@contextmanager
def _translate_errors() -> Iterator[None]:
    try:
        yield
    except AdapterError:
        raise
    except VkApiException as e:
        kind = _ERROR_KINDS.get(e.error_code, ErrorKind.UNKNOWN)
        raise AdapterError(kind, str(e), e.error_code or None) from e
    except Timeout as e:
        raise AdapterError(ErrorKind.TIMEOUT, str(e)) from e
    except (RequestException, OSError) as e:
        raise AdapterError(ErrorKind.UNAVAILABLE, str(e)) from e
    except (KeyError, ValueError, TypeError) as e:
        raise AdapterError(ErrorKind.UNKNOWN, f"Неожиданный ответ VK: {type(e).__name__}: {e}") from e


def _none_if_empty(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def _audio_ref(owner_id: Any, item_id: Any, access_key: str | None = None) -> str:
    ref = f"{owner_id}_{item_id}"
    return f"{ref}_{access_key}" if access_key else ref


def _vk_date_to_iso(raw_date: Any) -> str | None:
    if isinstance(raw_date, bool) or not isinstance(raw_date, (int, float)):
        return None
    ts = int(raw_date)
    if ts <= 0:
        return None
    return datetime.fromtimestamp(ts, tz=UTC).isoformat()


def _to_track(s: Any, *, with_url: bool = False) -> TrackDTO | None:
    if s is None or not s.track_id or not s.owner_id or not _none_if_empty(s.title):
        return None

    artist = _none_if_empty(s.artist)
    url = _none_if_empty(s.url)
    is_playable = bool(url)
    ref = _audio_ref(s.owner_id, s.track_id)

    return TrackDTO(
        service=Service.VK,
        service_id=ref,
        title=str(s.title).strip(),
        artists=(artist,) if artist else (),
        is_playable=is_playable,
        duration_ms=int(s.duration) * 1000 if s.duration is not None and int(s.duration) >= 0 else None,
        direct_audio_url=url if (with_url and url and url.startswith("http")) else None,
        external_url=f"{_WEB_URL}/audio{ref}",
        artwork_url=None,
    )


def _to_album(p: Any, tracks: tuple[TrackDTO, ...] | None = None) -> AlbumDTO | None:
    if p is None or p.owner_id is None or p.playlist_id is None or not _none_if_empty(p.title):
        return None
    access_key = _none_if_empty(p.access_key)
    ref = _audio_ref(p.owner_id, p.playlist_id, access_key)
    return AlbumDTO(
        service=Service.VK,
        service_id=ref,
        title=str(p.title).strip(),
        subtitle=_none_if_empty(p.description) or "Альбом · VK Музыка",
        tracks_count=p.count,
        artwork_url=_none_if_empty(p.photo),
        external_url=f"{_WEB_URL}/music/album/{ref}",
        tracks=tracks,
    )


def _to_playlist(p: Any, tracks: tuple[TrackDTO, ...] | None = None) -> PlaylistDTO | None:
    if p is None or p.owner_id is None or p.playlist_id is None or not _none_if_empty(p.title):
        return None
    access_key = _none_if_empty(p.access_key)
    ref = _audio_ref(p.owner_id, p.playlist_id, access_key)
    return PlaylistDTO(
        service=Service.VK,
        service_id=ref,
        title=str(p.title).strip(),
        description=_none_if_empty(p.description),
        owner_name=None,
        tracks_count=p.count,
        artwork_url=_none_if_empty(p.photo),
        external_url=f"{_WEB_URL}/music/playlist/{ref}",
        tracks=tracks,
    )


class VkMusicAdapter(BaseMusicAdapter):
    service: ClassVar[Service] = Service.VK
    official: ClassVar[bool] = False

    def __init__(
        self,
        token: str,
        user_agent: str,
        *,
        validate_token: bool = False,
        min_interval: float = 0.35,
        playlist_limit: int | None = 200,
    ) -> None:
        """
        token / user_agent  -- из vkpymusic.TokenReceiver.
        validate_token      -- сразу проверить токен запросом к VK.
        min_interval        -- минимальная пауза между запросами к VK в секундах.
        playlist_limit      -- максимум треков, загружаемых в get_playlist.
        """
        if not token or not user_agent:
            raise AdapterError(ErrorKind.AUTH_FAILED, "Для VK нужны и token, и user_agent")
        self._setup(VkService(user_agent, token), validate_token=validate_token,
                    min_interval=min_interval, playlist_limit=playlist_limit)

    def _setup(self, vk: VkService, *, validate_token: bool, min_interval: float,
               playlist_limit: int | None) -> None:
        self._vk = vk
        self._min_interval = max(0.0, min_interval)
        self._playlist_limit = playlist_limit
        self._lock = threading.Lock()
        self._last_call = 0.0
        if validate_token:
            with self._throttled(), _translate_errors():
                valid = vk.is_token_valid()
            if not valid:
                raise AdapterError(ErrorKind.AUTH_FAILED, "VK отклонил токен", 401)

    @contextmanager
    def _throttled(self) -> Iterator[None]:
        with self._lock:
            wait = self._last_call + self._min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                yield
            finally:
                self._last_call = time.monotonic()

    def search(self, query: str, types: frozenset[SearchType] = frozenset({SearchType.TRACK}),
               limit: int = 10, offset: int = 0) -> SearchResultDTO:
        query = query.strip()
        if not query or limit <= 0:
            return SearchResultDTO(query=query)

        count = min(limit, _PAGE_SIZE)
        cur_offset = max(offset, 0)
        tracks: tuple[TrackDTO, ...] = ()
        albums: tuple[AlbumDTO, ...] = ()
        playlists: tuple[PlaylistDTO, ...] = ()
        errors: tuple[ServiceErrorDTO, ...] = ()
        has_more = False

        if SearchType.TRACK in types:
            with self._throttled(), _translate_errors():
                songs = self._vk.search_songs_by_text(query, count=count, offset=cur_offset)
            raw_songs = songs or []
            tracks = tuple(dt for s in raw_songs if (dt := _to_track(s)))[:limit]
            if len(raw_songs) >= count:
                has_more = True

        if SearchType.ALBUM in types:
            with self._throttled(), _translate_errors():
                found_albums = self._vk.search_albums_by_text(query, count=count, offset=cur_offset)
            raw_albums = found_albums or []
            albums = tuple(dalb for a in raw_albums if (dalb := _to_album(a)))[:limit]
            if len(raw_albums) >= count:
                has_more = True

        if SearchType.PLAYLIST in types:
            with self._throttled(), _translate_errors():
                found = self._vk.search_playlists_by_text(query, count=count, offset=cur_offset)
            raw_playlists = found or []
            playlists = tuple(dp for p in raw_playlists if (dp := _to_playlist(p)))[:limit]
            if len(raw_playlists) >= count:
                has_more = True

        if SearchType.ARTIST in types:
            errors += (ServiceErrorDTO(service=Service.VK, kind=ErrorKind.NOT_SUPPORTED,
                                       message="Поиск артистов в VK не поддерживается"),)

        return SearchResultDTO(query=query, tracks=tracks, albums=albums, playlists=playlists, errors=errors, has_more=has_more)

    def _fetch_song(self, service_id: str) -> Any | None:
        sid = service_id.strip()
        if not _TRACK_ID_RE.match(sid):
            raise AdapterError(ErrorKind.UNKNOWN,
                               f"Некорректный id трека {service_id!r}, ожидается 'owner_id_audio_id'")
        try:
            with self._throttled(), _translate_errors():
                found = self._vk.get_songs_by_id([sid])
        except AdapterError as e:
            if e.kind is ErrorKind.UNAVAILABLE or e.status_code == 100:
                return None
            raise
        return found[0] if found else None

    def get_track(self, service_id: str) -> TrackDTO | None:
        song = self._fetch_song(service_id)
        return _to_track(song, with_url=True) if song is not None else None

    def get_artist(self, service_id: str) -> ArtistDTO | None:
        raise AdapterError(ErrorKind.NOT_SUPPORTED, "VK не предоставляет данных об артистах")

    def _find_user_playlist(self, owner_id: int, playlist_id: int) -> Any | None:
        for page in range(_MAX_PLAYLIST_SCAN_PAGES):
            with self._throttled(), _translate_errors():
                batch = self._vk.get_playlists_by_userid(owner_id, count=_PAGE_SIZE, offset=page * _PAGE_SIZE)
            for p in batch or []:
                if p.playlist_id == playlist_id:
                    return p
            if len(batch or []) < _PAGE_SIZE:
                break
        return None

    def _fetch_collection_raw(self, service_id: str) -> tuple[Any | None, tuple[TrackDTO, ...], str, int, int] | None:
        m = _PLAYLIST_ID_RE.match(service_id.strip())
        if not m:
            raise AdapterError(ErrorKind.UNKNOWN,
                               f"Некорректный id плейлиста {service_id!r}, ожидается 'owner_id_playlist_id[_access_key]'")
        owner_id, playlist_id, access_key = int(m.group(1)), int(m.group(2)), m.group(3)

        try:
            meta = self._find_user_playlist(owner_id, playlist_id)
        except AdapterError as e:
            if e.kind is not ErrorKind.UNAVAILABLE:
                raise
            if not access_key:
                return None
            meta = None

        key = _none_if_empty(getattr(meta, "access_key", None)) or access_key
        if meta is None and not key:
            return None

        limit = self._playlist_limit
        if meta is not None and meta.count is not None:
            limit = meta.count if limit is None else min(limit, meta.count)

        songs: list[Any] = []
        try:
            while limit is None or len(songs) < limit:
                page_size = _PAGE_SIZE if limit is None else min(_PAGE_SIZE, limit - len(songs))
                with self._throttled(), _translate_errors():
                    batch = self._vk.get_songs_by_playlist_id(
                        owner_id, playlist_id, key or "", count=page_size, offset=len(songs))
                songs.extend(batch or [])
                if len(batch or []) < page_size:
                    break
        except AdapterError as e:
            if e.kind is ErrorKind.UNAVAILABLE:
                return None
            raise

        tracks = tuple(d for s in songs if (d := _to_track(s)))
        ref = _audio_ref(owner_id, playlist_id, key)
        return meta, tracks, ref, owner_id, playlist_id

    def get_playlist(self, service_id: str) -> PlaylistDTO | None:
        raw = self._fetch_collection_raw(service_id)
        if raw is None:
            return None
        meta, tracks, ref, owner_id, playlist_id = raw
        if meta is not None:
            return _to_playlist(meta, tracks=tracks)
        return PlaylistDTO(
            service=Service.VK,
            service_id=ref,
            title=f"Плейлист VK {owner_id}_{playlist_id}",
            tracks_count=len(tracks),
            external_url=f"{_WEB_URL}/music/playlist/{ref}",
            tracks=tracks,
        )

    def get_album(self, service_id: str) -> AlbumDTO | None:
        raw = self._fetch_collection_raw(service_id)
        if raw is None:
            return None
        meta, tracks, ref, owner_id, playlist_id = raw
        if meta is not None:
            return _to_album(meta, tracks=tracks)
        return AlbumDTO(
            service=Service.VK,
            service_id=ref,
            title=f"Альбом VK {owner_id}_{playlist_id}",
            subtitle="Альбом · VK Музыка",
            tracks_count=len(tracks),
            external_url=f"{_WEB_URL}/music/album/{ref}",
            tracks=tracks,
        )

    @classmethod
    def create_from_credentials(
        cls,
        token: str | None = None,
        extra_data: str | None = None,
    ) -> BaseMusicAdapter | None:
        if not token:
            return None
        from app.config import settings
        ua = settings.VK_DEFAULT_USER_AGENT
        if extra_data:
            with contextlib.suppress(ValueError, TypeError):
                parsed = json.loads(extra_data)
                if isinstance(parsed, dict) and "user_agent" in parsed:
                    ua = parsed["user_agent"]
        try:
            return cls(token=token, user_agent=ua)
        except Exception as e:  # noqa: BLE001
            log.warning("Failed to initialize user VK adapter: %s", e)
            return None

    def get_user_playlists(
        self,
        account_id: str | None = None,
        limit: int = 50,
    ) -> list[PlaylistDTO]:
        owner_id = int(account_id) if account_id and account_id.lstrip("-").isdigit() else None
        if not owner_id:
            return []
        with self._throttled(), _translate_errors():
            batch = self._vk.get_playlists_by_userid(owner_id, count=limit) or []
            return [p_dto for p in batch if (p_dto := _to_playlist(p)) is not None]

    def get_user_favorites(
        self,
        account_id: str | None = None,
        limit: int = 50,
    ) -> list[TrackDTO]:
        owner_id = int(account_id) if account_id and account_id.lstrip("-").isdigit() else None
        if not owner_id:
            return []
        with self._throttled(), _translate_errors():
            songs = self._vk.get_songs_by_userid(owner_id, count=limit) or []
            return [t_dto for s in songs if (t_dto := _to_track(s, with_url=True)) is not None]

    def _fetch_raw_audio_page(self, owner_id: int, count: int, offset: int) -> dict[str, Any]:
        with self._throttled(), _translate_errors():
            request = VkApiRequestBuilder.build_req_get(owner_id, count=count, offset=offset)
            self._vk.fill_user_agent_and_token(request)
            response = make_request(request)
            data = getattr(response, "data", None)
            return data if isinstance(data, dict) else {}

    def sync_user_favorites(
        self,
        known_latest_added_at: str | None = None,
        known_total: int | None = None,
        max_items: int = 500,
        *,
        known_latest_track_id: str | None = None,
        account_id: str | None = None,
    ) -> FavoriteSyncResult | None:
        """Incrementally sync VK user audio tracks, preserving the raw `date` timestamp."""
        owner_id = int(account_id) if account_id and account_id.lstrip("-").isdigit() else None
        if not owner_id:
            return None

        first_page = self._fetch_raw_audio_page(owner_id, count=min(_PAGE_SIZE, max_items), offset=0)
        first_items = first_page.get("items") or []
        remote_total = first_page.get("count") if isinstance(first_page.get("count"), int) else None
        if not first_items:
            return FavoriteSyncResult([], None, None, remote_total or 0, True)

        first_ref: str | None = None
        first_added_at: str | None = None
        if isinstance(first_items[0], dict):
            oid = first_items[0].get("owner_id")
            aid = first_items[0].get("id")
            if oid and aid:
                first_ref = _audio_ref(oid, aid)
            first_added_at = _vk_date_to_iso(first_items[0].get("date"))

        # Fast-path: top track, its timestamp, and total count unchanged
        if (
            known_latest_track_id
            and first_ref == known_latest_track_id
            and first_added_at == known_latest_added_at
            and remote_total is not None
            and remote_total == known_total
        ):
            return FavoriteSyncResult([], first_ref, first_added_at, remote_total, False)

        is_incremental = bool(
            known_latest_track_id
            and (known_total is None or remote_total is None or remote_total >= known_total)
        )

        collected: list[tuple[TrackDTO, str | None]] = []
        offset = 0
        page_data = first_page
        while len(collected) < max_items:
            page_items = page_data.get("items") or []
            if not page_items:
                break
            reached_known = False
            for item in page_items:
                if not isinstance(item, dict):
                    continue
                oid = item.get("owner_id")
                aid = item.get("id")
                ref = _audio_ref(oid, aid) if oid and aid else None
                if is_incremental and known_latest_track_id and ref == known_latest_track_id:
                    reached_known = True
                    break
                try:
                    song = Song.from_json(item)
                except (KeyError, TypeError, ValueError):
                    continue
                if (dto := _to_track(song, with_url=True)) is not None:
                    collected.append((dto, _vk_date_to_iso(item.get("date"))))
                    if len(collected) >= max_items:
                        break

            if reached_known or len(page_items) < _PAGE_SIZE or len(collected) >= max_items:
                break
            offset += len(page_items)
            if remote_total is not None and offset >= remote_total:
                break
            page_data = self._fetch_raw_audio_page(
                owner_id,
                count=min(_PAGE_SIZE, max_items - len(collected)),
                offset=offset,
            )

        return FavoriteSyncResult(
            collected[:max_items],
            first_ref,
            first_added_at,
            remote_total,
            not is_incremental,
        )

    def get_similar_tracks(
        self,
        service_id: str,
        limit: int = 20,
    ) -> list[TrackDTO]:
        if not service_id or limit <= 0:
            return []
        try:
            with self._throttled(), _translate_errors():
                songs = self._vk.get_recommendations(song_id=service_id, count=limit) or []
        except AdapterError as e:
            log.warning("VK get_recommendations(song_id=%s) failed: %s", service_id, e)
            return []
        return [t_dto for s in songs if (t_dto := _to_track(s, with_url=True)) is not None][:limit]

    def get_personal_recommendations(
        self,
        limit: int = 30,
    ) -> list[TrackDTO]:
        if limit <= 0:
            return []
        try:
            with self._throttled(), _translate_errors():
                songs = self._vk.get_recommendations(count=limit) or []
                if not songs:
                    songs = self._vk.get_popular(count=limit) or []
        except AdapterError as e:
            log.warning("VK get_personal_recommendations failed: %s", e)
            return []
        return [t_dto for s in songs if (t_dto := _to_track(s, with_url=True)) is not None][:limit]

    def get_artist_radio(
        self,
        artist_id: str,
        *,
        artist_name: str | None = None,
        seed_track_id: str | None = None,
        limit: int = 20,
    ) -> list[TrackDTO]:
        if limit <= 0:
            return []
        seed = seed_track_id
        if not seed and artist_name:
            try:
                res = self.search(artist_name, frozenset({SearchType.TRACK}), limit=5, offset=0)
                norm_target = artist_name.casefold().strip()
                matched = next(
                    (t for t in res.tracks if any(a.casefold().strip() == norm_target for a in t.artists)),
                    res.tracks[0] if res.tracks else None,
                )
                if matched is not None:
                    seed = matched.service_id
            except AdapterError as e:
                log.warning("VK artist radio search failed for %r: %s", artist_name, e)
                return []
        if not seed:
            return []
        return self.get_similar_tracks(seed, limit=limit)
