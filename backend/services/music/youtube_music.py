"""Неофициальный адаптер YouTube Music: метаданные через ytmusicapi, аудио-ссылка через yt-dlp.

Форматы service_id:
    трек      "{video_id}"        (11 символов; допускается "{video_id}:что-угодно", хвост игнорируется)
    артист    "{channel_id}"      (UC...)
    плейлист  "{playlist_id}"     (PL..., OLAK5uy_... и т.п.; префикс "VL" отбрасывается)

Без авторизации работает поиск и публичные данные. Для приватных плейлистов и библиотеки нужен auth, он пробрасывается в конструктор.
"""
import json
import logging
import os
import re
import threading
import time
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any, ClassVar

from ytmusicapi import OAuthCredentials, YTMusic
from ytmusicapi.exceptions import YTMusicError

from .base import AdapterError, BaseMusicAdapter
from .dto import (
    AlbumDTO,
    ArtistDTO,
    ArtistProfileDTO,
    ErrorKind,
    FavoriteSyncResult,
    PlaybackDTO,
    PlaybackKind,
    PlaylistDTO,
    SearchResultDTO,
    SearchType,
    Service,
    TrackDTO,
)
from .youtube_data_api import YouTubeDataApi

log = logging.getLogger(__name__)

_WEB_URL = "https://music.youtube.com"
_ARTIST_PROFILE_CACHE_TTL = 1800.0
_ARTIST_PROFILE_CACHE: dict[str, tuple[float, ArtistProfileDTO]] = {}

_SEARCH_FILTERS: dict[SearchType, Any] = {
    SearchType.TRACK: "songs",
    SearchType.ARTIST: "artists",
    SearchType.ALBUM: "albums",
    SearchType.PLAYLIST: "playlists",
}

_VIDEO_ID_RE = re.compile(r"^[\w-]{11}$")
_CHANNEL_ID_RE = re.compile(r"UC[\w-]{22}")
_HTTP_STATUS_RE = re.compile(r"\b(?:HTTP|status(?: code)?)\D{0,3}(\d{3})\b", re.IGNORECASE)
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _kind_from_message(msg: str) -> tuple[ErrorKind, int | None]:
    low = msg.lower()
    m = _HTTP_STATUS_RE.search(msg)
    status = int(m.group(1)) if m else None
    if status == 429 or "too many requests" in low:
        return ErrorKind.RATE_LIMIT, 429
    if status in (401, 403) or "sign in" in low or "login" in low:
        return ErrorKind.AUTH_FAILED, status
    if (status in (400, 404) or "unavailable" in low or "not found" in low or "does not exist" in low
            or "no content returned" in low or "private playlist" in low):
        return ErrorKind.UNAVAILABLE, status
    if "timed out" in low or "timeout" in low:
        return ErrorKind.TIMEOUT, status
    if status is not None and status >= 500:
        return ErrorKind.UNAVAILABLE, status
    return ErrorKind.UNKNOWN, status


@contextmanager
def _translate_errors() -> Iterator[None]:
    try:
        yield
    except AdapterError:
        raise
    except TimeoutError as e:
        raise AdapterError(ErrorKind.TIMEOUT, str(e)) from e
    except YTMusicError as e:
        kind, status = _kind_from_message(str(e))
        raise AdapterError(kind, str(e), status) from e
    except OSError as e:
        msg = str(e)
        kind, status = _kind_from_message(msg)
        if kind is ErrorKind.UNKNOWN:
            kind = ErrorKind.UNAVAILABLE
        raise AdapterError(kind, msg, status) from e
    except Exception as e:
        msg = str(e)
        kind, status = _kind_from_message(msg)
        raise AdapterError(kind, msg, status) from e


_COVER_SIZE = 1200
_SIZED_THUMB_RE = re.compile(r"=w\d+-h\d+[^/?#]*$")


def _best_thumbnail(thumbs: Any) -> str | None:
    if not isinstance(thumbs, list):
        return None
    ok = [t for t in thumbs if isinstance(t, dict) and str(t.get("url", "")).startswith("http")]
    best = max(ok, key=lambda t: (t.get("width") or 0) * (t.get("height") or 0), default=None)
    if not best:
        return None
    return _SIZED_THUMB_RE.sub(f"=w{_COVER_SIZE}-h{_COVER_SIZE}-l90-rj", best["url"])


def _parse_duration_ms(item: dict[str, Any]) -> int | None:
    secs = item.get("duration_seconds")
    if isinstance(secs, (int, float)) and secs >= 0:
        return int(secs * 1000)
    raw = item.get("duration") or item.get("length")
    if isinstance(raw, str) and re.fullmatch(r"\d+(:\d{1,2}){1,2}", raw):
        total = 0
        for part in raw.split(":"):
            total = total * 60 + int(part)
        return total * 1000
    return None


def _artist_refs(item: dict[str, Any]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(имена, id). id возвращаются только если есть у всех исполнителей."""
    raw = [a for a in item.get("artists") or [] if isinstance(a, dict) and a.get("name")]
    names = tuple(str(a["name"]).strip() for a in raw)
    ids = tuple(str(a["id"]) for a in raw if a.get("id"))
    if not names and item.get("artist"):
        names = (str(item["artist"]).strip(),)
    return names, (ids if names and len(ids) == len(names) else ())


def _to_track(item: dict[str, Any] | None, *, direct_audio_url: str | None = None,
              fallback_artwork_url: str | None = None) -> TrackDTO | None:
    if not item:
        return None
    vid = item.get("videoId")
    title = item.get("title")
    if not isinstance(vid, str) or not _VIDEO_ID_RE.match(vid) or not title:
        return None

    names, ids = _artist_refs(item)
    album = item.get("album")
    album_name = album.get("name") if isinstance(album, dict) else (album if isinstance(album, str) else None)
    is_playable = item.get("isAvailable", True) is not False

    return TrackDTO(
        service=Service.YOUTUBE,
        service_id=vid,
        title=str(title),
        artists=names,
        is_playable=is_playable,
        artist_ids=ids,
        duration_ms=_parse_duration_ms(item),
        album=album_name or None,
        playback=PlaybackDTO(kind=PlaybackKind.YOUTUBE_IFRAME, ref=vid) if is_playable else None,
        direct_audio_url=direct_audio_url,
        external_url=f"{_WEB_URL}/watch?v={vid}",
        artwork_url=_best_thumbnail(item.get("thumbnails") or item.get("thumbnail")) or fallback_artwork_url,
    )


def _to_artist(item: dict[str, Any] | None, *, channel_id: str | None = None) -> ArtistDTO | None:
    if not item:
        return None
    raw_id = channel_id or item.get("channelId") or item.get("browseId") or ""
    m = _CHANNEL_ID_RE.search(str(raw_id))
    name = item.get("name") or item.get("artist")
    if not m or not name:
        return None
    cid = m.group(0)
    return ArtistDTO(
        service=Service.YOUTUBE,
        service_id=cid,
        name=str(name),
        artwork_url=_best_thumbnail(item.get("thumbnails")),
        external_url=f"{_WEB_URL}/channel/{cid}",
    )


def _parse_year(value: Any) -> int | None:
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, str):
        m = re.search(r"\b(19|20)\d{2}\b", value)
        if m:
            return int(m.group(0))
    return None


def _to_album(item: dict[str, Any] | None, *, tracks: tuple[TrackDTO, ...] | None = None,
              browse_id: str | None = None) -> AlbumDTO | None:
    if not item:
        return None
    aid = str(browse_id or item.get("browseId") or item.get("id") or "").strip()
    title = item.get("title")
    if not aid or not title:
        return None

    names, _ = _artist_refs(item)
    artist_display = ", ".join(names) if names else None
    year = _parse_year(item.get("year"))

    count = item.get("trackCount")
    if not isinstance(count, int):
        count = len(tracks) if tracks is not None else None

    parts = [p for p in (artist_display, str(year) if year else None) if p]
    subtitle = " · ".join(parts) if parts else "Альбом"

    return AlbumDTO(
        service=Service.YOUTUBE,
        service_id=aid,
        title=str(title),
        subtitle=subtitle,
        artist=artist_display,
        year=year,
        tracks_count=count,
        artwork_url=_best_thumbnail(item.get("thumbnails")),
        external_url=f"{_WEB_URL}/browse/{aid}",
        tracks=tracks,
    )


def _to_playlist(item: dict[str, Any] | None, *, tracks: tuple[TrackDTO, ...] | None = None,
                 playlist_id: str | None = None) -> PlaylistDTO | None:
    if not item:
        return None
    pid = str(playlist_id or item.get("id") or item.get("playlistId") or item.get("browseId") or "")
    pid = pid.removeprefix("VL")
    title = item.get("title")
    if not pid or not title:
        return None

    author = item.get("author")
    owner = author.get("name") if isinstance(author, dict) else (author if isinstance(author, str) else None)

    count = item.get("trackCount")
    if not isinstance(count, int):
        raw = str(item.get("itemCount") or "")
        digits = re.search(r"\d[\d,\s]*", raw)
        count = int(re.sub(r"\D", "", digits.group(0))) if digits else None
    if count is None and tracks is not None:
        count = len(tracks)

    return PlaylistDTO(
        service=Service.YOUTUBE,
        service_id=pid,
        title=str(title),
        description=item.get("description") or None,
        owner_name=owner or None,
        tracks_count=count,
        artwork_url=_best_thumbnail(item.get("thumbnails")),
        external_url=f"{_WEB_URL}/playlist?list={pid}",
        tracks=tracks,
    )


_AUDIO_URL_CACHE_TTL = 7200.0   # 2 hours (googlevideo URLs live ~6h)
_TRACK_META_CACHE_TTL = 3600.0  # 1 hour
_CACHE_MAX_SIZE = 500
_cache_lock = threading.Lock()
_AUDIO_URL_CACHE: dict[str, tuple[float, str]] = {}
_YDL_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="yt-dlp")


def _cache_get(cache: dict[str, tuple[float, Any]], key: str) -> Any | None:
    now = time.monotonic()
    with _cache_lock:
        entry = cache.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if expires_at <= now:
            cache.pop(key, None)
            return None
        return value


def _cache_set(cache: dict[str, tuple[float, Any]], key: str, value: Any, ttl: float) -> None:
    now = time.monotonic()
    with _cache_lock:
        if len(cache) >= _CACHE_MAX_SIZE:
            expired = [k for k, (exp, _) in cache.items() if exp <= now]
            for k in expired:
                cache.pop(k, None)
            if len(cache) >= _CACHE_MAX_SIZE:
                oldest = next(iter(cache), None)
                if oldest is not None:
                    cache.pop(oldest, None)
        cache[key] = (now + ttl, value)


class _QuietLogger:

    def _log(self, msg: str) -> None:
        log.debug("yt-dlp: %s", _ANSI_RE.sub("", msg))

    debug = info = warning = error = _log


def _resolve_audio_url(video_id: str, ydl_opts: dict[str, Any] | None) -> str | None:
    try:
        from yt_dlp import YoutubeDL
        from yt_dlp.utils import YoutubeDLError
    except ImportError:
        log.info("yt-dlp не установлен: direct_audio_url не будет заполнен")
        return None
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
        "skip_download": True,
        "noplaylist": True,
        "ignoreconfig": True,
        "format": "bestaudio/best",
        "socket_timeout": 8,
        "retries": 1,
        "extractor_retries": 1,
        "logger": _QuietLogger(),
        **(ydl_opts or {}),
    }
    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"{_WEB_URL}/watch?v={video_id}", download=False)
    except YoutubeDLError as e:
        log.warning("Не удалось получить прямую ссылку для %s: %s", video_id, _ANSI_RE.sub("", str(e)))
        return None
    if not isinstance(info, dict):
        return None
    formats = [
        f for f in info.get("formats") or []
        if f.get("url") and f.get("acodec") not in (None, "none") and f.get("vcodec") in (None, "none")
        and str(f.get("protocol", "")).startswith("http") and "m3u8" not in str(f.get("protocol", ""))
    ]
    best = max(formats, key=lambda f: f.get("abr") or f.get("tbr") or 0, default=None)
    if best:
        return best["url"]
    url = info.get("url")
    return url if isinstance(url, str) and url.startswith("http") else None


class YouTubeMusicAdapter(BaseMusicAdapter):
    service: ClassVar[Service] = Service.YOUTUBE
    official: ClassVar[bool] = False

    def __init__(
        self,
        *,
        auth: Any = None,
        language: str = "en",
        location: str = "",
        proxies: dict[str, str] | None = None,
        resolve_audio_url: bool = True,
        playlist_limit: int | None = 200,
        ydl_opts: dict[str, Any] | None = None,
        oauth_credentials: OAuthCredentials | None = None,
    ) -> None:
        kwargs: dict[str, Any] = {"language": language}
        if auth is not None:
            kwargs["auth"] = auth
        if oauth_credentials is not None:
            kwargs["oauth_credentials"] = oauth_credentials
        if location:
            kwargs["location"] = location
        if proxies:
            kwargs["proxies"] = proxies
        with _translate_errors():
            self._yt = YTMusic(**kwargs)
        self._resolve_audio_url = resolve_audio_url
        self._playlist_limit = playlist_limit
        self._ydl_opts = ydl_opts
        self._data_api: YouTubeDataApi | None = None
        self._track_meta_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def search(self, query: str, types: frozenset[SearchType] = frozenset({SearchType.TRACK}),
               limit: int = 10, offset: int = 0) -> SearchResultDTO:
        query = query.strip()
        if not query or limit <= 0:
            return SearchResultDTO(query=query)

        cur_offset = max(offset, 0)
        fetch_limit = min(cur_offset + limit, 200)
        tracks: tuple[TrackDTO, ...] = ()
        artists: tuple[ArtistDTO, ...] = ()
        albums: tuple[AlbumDTO, ...] = ()
        playlists: tuple[PlaylistDTO, ...] = ()
        has_more = False

        for search_type in SearchType:
            if search_type not in types or search_type not in _SEARCH_FILTERS:
                continue
            with _translate_errors():
                items = self._yt.search(query, filter=_SEARCH_FILTERS[search_type],
                                        limit=fetch_limit, ignore_spelling=True)
            items = [i for i in items or [] if isinstance(i, dict)]
            if len(items) >= cur_offset + limit and fetch_limit < 200:
                has_more = True
            page_items = items[cur_offset : cur_offset + limit]
            if search_type is SearchType.TRACK:
                tracks = tuple(dt for i in page_items if (dt := _to_track(i)))[:limit]
            elif search_type is SearchType.ARTIST:
                artists = tuple(da for i in page_items if (da := _to_artist(i)))[:limit]
            elif search_type is SearchType.ALBUM:
                albums = tuple(dalb for i in page_items if (dalb := _to_album(i)))[:limit]
            else:
                playlists = tuple(dp for i in page_items if (dp := _to_playlist(i)))[:limit]

        return SearchResultDTO(query=query, tracks=tracks, artists=artists, albums=albums, playlists=playlists, has_more=has_more)

    def get_track(self, service_id: str) -> TrackDTO | None:
        vid = service_id.partition(":")[0].strip()
        if not _VIDEO_ID_RE.match(vid):
            raise AdapterError(ErrorKind.UNKNOWN, f"Некорректный id трека {service_id!r}, ожидается 11-символьный videoId")

        cached_item: dict[str, Any] | None = _cache_get(self._track_meta_cache, vid)
        cached_url: str | None = (
            _cache_get(_AUDIO_URL_CACHE, vid)
            if self._resolve_audio_url and self._ydl_opts is None
            else None
        )

        # Start yt-dlp resolution concurrently with get_watch_playlist when not cached
        url_future: Future[str | None] | None = None
        if self._resolve_audio_url and cached_url is None:
            url_future = _YDL_EXECUTOR.submit(_resolve_audio_url, vid, self._ydl_opts)

        item = cached_item
        if item is None:
            try:
                with _translate_errors():
                    data = self._yt.get_watch_playlist(videoId=vid, limit=1)
            except AdapterError as e:
                if url_future is not None:
                    url_future.cancel()
                if e.kind is ErrorKind.UNAVAILABLE:
                    return None
                raise
            items = [t for t in (data or {}).get("tracks") or [] if isinstance(t, dict)]
            item = next((t for t in items if t.get("videoId") == vid), None)
            if item is None:
                if url_future is not None:
                    url_future.cancel()
                return None
            _cache_set(self._track_meta_cache, vid, item, _TRACK_META_CACHE_TTL)

        url = cached_url
        if url_future is not None:
            url = url_future.result()
            if url and self._ydl_opts is None:
                _cache_set(_AUDIO_URL_CACHE, vid, url, _AUDIO_URL_CACHE_TTL)

        return _to_track(item, direct_audio_url=url)

    def get_artist(self, service_id: str) -> ArtistDTO | None:
        cid = service_id.strip()
        if not _CHANNEL_ID_RE.search(cid):
            raise AdapterError(ErrorKind.UNKNOWN, f"Некорректный id артиста {service_id!r}, ожидается 'UC...'")
        try:
            with _translate_errors():
                data = self._yt.get_artist(cid)
        except AdapterError as e:
            if e.kind is ErrorKind.UNAVAILABLE:
                return None
            raise
        return _to_artist(data, channel_id=cid)

    def get_artist_tracks(self, artist_id: str, limit: int = 100) -> list[TrackDTO]:
        cid = artist_id.strip()
        if not _CHANNEL_ID_RE.search(cid):
            return []
        try:
            with _translate_errors():
                data = self._yt.get_artist(cid) or {}
                songs = data.get("songs") or {}
                browse_id = songs.get("browseId")
                if browse_id:
                    items = (self._yt.get_playlist(browse_id, limit=limit) or {}).get("tracks") or []
                else:
                    items = songs.get("results") or []
        except AdapterError as e:
            if e.kind is ErrorKind.UNAVAILABLE:
                return []
            raise
        return [dt for item in items if isinstance(item, dict) and (dt := _to_track(item))][:limit]

    def get_artist_profile(self, service_id: str) -> ArtistProfileDTO | None:
        cid = service_id.strip()
        if not _CHANNEL_ID_RE.search(cid):
            raise AdapterError(ErrorKind.UNKNOWN, f"Некорректный id артиста {service_id!r}, ожидается 'UC...'")
        now = time.monotonic()
        cached = _ARTIST_PROFILE_CACHE.get(cid)
        if cached and (now - cached[0]) < _ARTIST_PROFILE_CACHE_TTL:
            return cached[1]
        try:
            with _translate_errors():
                data = self._yt.get_artist(cid)
        except AdapterError as e:
            if e.kind is ErrorKind.UNAVAILABLE:
                return None
            raise
        if not data:
            return None
        artist_dto = _to_artist(data, channel_id=cid)
        if artist_dto is None:
            return None

        albums: list[AlbumDTO] = []
        seen_album_ids: set[str] = set()
        for group_key, default_type in (("albums", "Альбом"), ("singles", "Сингл")):
            raw_items = (data.get(group_key) or {}).get("results") or []
            for item in raw_items:
                if not isinstance(item, dict):
                    continue
                enriched = dict(item)
                if not enriched.get("artists"):
                    enriched["artists"] = [{"name": artist_dto.name, "id": cid}]
                alb = _to_album(enriched)
                if alb and alb.service_id not in seen_album_ids:
                    seen_album_ids.add(alb.service_id)
                    if not item.get("year") and default_type == "Сингл":
                        alb = alb.model_copy(update={"subtitle": f"{artist_dto.name} · сингл"})
                    albums.append(alb)

        raw_songs = (data.get("songs") or {}).get("results") or []
        top_tracks = tuple(dt for item in raw_songs[:15] if isinstance(item, dict) and (dt := _to_track(item)))

        raw_related = (data.get("related") or {}).get("results") or []
        related = tuple(da for item in raw_related[:10] if isinstance(item, dict) and (da := _to_artist(item)))

        desc = data.get("description")

        profile = ArtistProfileDTO(
            artist=artist_dto,
            description=str(desc).strip() if isinstance(desc, str) and desc.strip() else None,
            albums=tuple(albums[:40]),
            top_tracks=top_tracks,
            related_artists=related,
        )
        if len(_ARTIST_PROFILE_CACHE) >= 200:
            _ARTIST_PROFILE_CACHE.clear()
        _ARTIST_PROFILE_CACHE[cid] = (now, profile)
        return profile

    def get_album(self, service_id: str) -> AlbumDTO | None:
        aid = service_id.strip()
        if not aid:
            raise AdapterError(ErrorKind.UNKNOWN, "Пустой id альбома")
        try:
            with _translate_errors():
                data = self._yt.get_album(aid)
        except AdapterError as e:
            if e.kind is ErrorKind.UNAVAILABLE:
                return None
            raise
        if not data:
            return None
        album_cover = _best_thumbnail(data.get("thumbnails"))
        items = [t for t in data.get("tracks") or [] if isinstance(t, dict)]
        tracks = tuple(d for i in items if (d := _to_track(i, fallback_artwork_url=album_cover)))
        return _to_album(data, tracks=tracks, browse_id=aid)

    def get_playlist(self, service_id: str) -> PlaylistDTO | None:
        pid = service_id.strip().removeprefix("VL")
        if not pid:
            raise AdapterError(ErrorKind.UNKNOWN, "Пустой id плейлиста")
        if self._data_api is not None:
            try:
                playlist = self._data_api.playlist(pid, limit=self._playlist_limit)
                if playlist is not None:
                    return playlist
            except Exception as e:  # noqa: BLE001
                log.warning("YouTube Data API playlist failed, falling back to public API: %s", e)
        try:
            with _translate_errors():
                data = self._yt.get_playlist(pid, limit=self._playlist_limit)
        except AdapterError as e:
            if e.kind is ErrorKind.UNAVAILABLE:
                return None
            raise
        items = [t for t in (data or {}).get("tracks") or [] if isinstance(t, dict)]
        tracks = tuple(d for i in items if (d := _to_track(i)))
        return _to_playlist(data, tracks=tracks, playlist_id=pid)

    @classmethod
    def create_from_credentials(
        cls,
        token: str | None = None,
        extra_data: str | None = None,
    ) -> BaseMusicAdapter | None:
        if not token and not extra_data:
            return None
        try:
            auth_val: Any = None
            if token:
                try:
                    auth_val = json.loads(token)
                except (ValueError, TypeError):
                    auth_val = token
            elif extra_data:
                try:
                    auth_val = json.loads(extra_data)
                except (ValueError, TypeError):
                    auth_val = extra_data
            if isinstance(auth_val, dict) and "refresh_token" in auth_val:
                client_id = os.environ.get("YOUTUBE_CLIENT_ID")
                client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
                if not client_id or not client_secret:
                    log.warning("YouTube OAuth account found, but YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET are not set")
                    return None
                adapter = cls()
                adapter._data_api = YouTubeDataApi(auth_val, client_id, client_secret)
                return adapter
            return cls(auth=auth_val)
        except Exception as e:  # noqa: BLE001
            log.warning("Failed to initialize user YouTube adapter: %s", e)
            return None

    def get_user_playlists(
        self,
        account_id: str | None = None,
        limit: int = 50,
    ) -> list[PlaylistDTO]:
        with _translate_errors():
            if self._data_api is not None:
                return self._data_api.user_playlists(limit=None)
            items = self._yt.get_library_playlists(limit=limit) or []
            return [p_dto for i in items if (p_dto := _to_playlist(i)) is not None]

    def get_user_favorites(
        self,
        account_id: str | None = None,
        limit: int = 50,
    ) -> list[TrackDTO]:
        with _translate_errors():
            if self._data_api is not None:
                return self._data_api.liked_tracks(limit=limit)
            liked = self._yt.get_liked_songs(limit=limit) or {}
            items = liked.get("tracks") or []
            return [t_dto for i in items if (t_dto := _to_track(i)) is not None][:limit]

    def sync_user_favorites(
        self,
        known_latest_added_at: str | None = None,
        known_total: int | None = None,
        max_items: int = 500,
        *,
        known_latest_track_id: str | None = None,
    ) -> FavoriteSyncResult | None:
        if self._data_api is None:
            return None
        with _translate_errors():
            return self._data_api.sync_liked_tracks(
                known_latest_added_at=known_latest_added_at,
                known_total=known_total,
                max_items=max_items,
                known_latest_track_id=known_latest_track_id,
            )

    def get_similar_tracks(
        self,
        service_id: str,
        limit: int = 20,
    ) -> list[TrackDTO]:
        if not service_id or limit <= 0:
            return []
        try:
            with _translate_errors():
                watch = self._yt.get_watch_playlist(
                    videoId=service_id,
                    limit=min(limit + 1, 50),
                    radio=True,
                )
        except AdapterError as e:
            log.warning("YouTube Music get_watch_playlist failed for %s: %s", service_id, e)
            return []
        raw_tracks = (watch or {}).get("tracks") or []
        out: list[TrackDTO] = []
        for item in raw_tracks:
            if not isinstance(item, dict):
                continue
            if item.get("videoId") == service_id:
                continue
            if (t_dto := _to_track(item)) is not None:
                out.append(t_dto)
                if len(out) >= limit:
                    break
        return out

    def get_personal_recommendations(
        self,
        limit: int = 30,
    ) -> list[TrackDTO]:
        if limit <= 0:
            return []
        out: list[TrackDTO] = []
        seen_ids: set[str] = set()

        # Prefer personalized radio from user's YouTube liked songs (returns tracks with durations)
        try:
            with _translate_errors():
                liked = self._yt.get_liked_songs(limit=5) or {}
            liked_tracks = liked.get("tracks") or []
            seed_ids = [
                str(t["videoId"])
                for t in liked_tracks
                if isinstance(t, dict) and t.get("videoId")
            ][:3]
            seen_ids.update(seed_ids)
            per_seed = max(6, (limit // len(seed_ids)) + 2) if seed_ids else 0
            for vid in seed_ids:
                for t_dto in self.get_similar_tracks(vid, limit=per_seed):
                    if t_dto.service_id not in seen_ids:
                        seen_ids.add(t_dto.service_id)
                        out.append(t_dto)
                        if len(out) >= limit:
                            return out
        except AdapterError as e:
            log.debug("YouTube Music liked-based recommendations skipped: %s", e)

        try:
            with _translate_errors():
                shelves = self._yt.get_home(limit=4) or []
        except AdapterError as e:
            log.warning("YouTube Music get_home failed: %s", e)
            return out

        for shelf in shelves:
            if not isinstance(shelf, dict):
                continue
            for item in shelf.get("contents") or []:
                if not isinstance(item, dict) or not item.get("videoId"):
                    continue
                if (candidate := _to_track(item)) is not None and candidate.service_id not in seen_ids:
                    seen_ids.add(candidate.service_id)
                    out.append(candidate)
                    if len(out) >= limit:
                        return out
        return out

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
        seed_vid = seed_track_id
        profile_tracks: list[TrackDTO] = []
        if not seed_vid and artist_id:
            try:
                profile = self.get_artist_profile(artist_id)
                if profile and profile.top_tracks:
                    profile_tracks = list(profile.top_tracks)
                    seed_vid = profile_tracks[0].service_id
            except AdapterError as e:
                log.warning("YouTube Music artist radio profile fallback failed for %s: %s", artist_id, e)

        out: list[TrackDTO] = []
        seen_ids: set[str] = set()
        if seed_vid:
            for t in self.get_similar_tracks(seed_vid, limit=limit):
                if t.service_id not in seen_ids:
                    seen_ids.add(t.service_id)
                    out.append(t)
        for t in profile_tracks:
            if len(out) >= limit:
                break
            if t.service_id not in seen_ids:
                seen_ids.add(t.service_id)
                out.append(t)
        return out[:limit]
