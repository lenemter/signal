from __future__ import annotations

import json
import logging
import re
import threading
import time
from typing import Any, ClassVar

import httpx

from .base import AdapterError, BaseMusicAdapter
from .dto import (
    AlbumDTO,
    ArtistDTO,
    ArtistProfileDTO,
    ErrorKind,
    PlaybackDTO,
    PlaybackKind,
    PlaylistDTO,
    SearchResultDTO,
    SearchType,
    Service,
    TrackDTO,
)

log = logging.getLogger(__name__)

_API_BASE = "https://api.spotify.com/v1"
_TOKEN_URL = "https://accounts.spotify.com/api/token"
_SPOTIFY_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _validate_spotify_id(service_id: str) -> str | None:
    """Validate that a Spotify resource ID is safe to interpolate into an API URL path."""
    sid = service_id.strip()
    if not _SPOTIFY_ID_RE.fullmatch(sid):
        return None
    return sid
_ALBUM_CACHE_TTL = 600.0
_ARTIST_PROFILE_CACHE_TTL = 1800.0
_RECOMMENDATION_CACHE_TTL = 900.0
_ALBUM_CACHE: dict[str, tuple[float, AlbumDTO]] = {}
_ARTIST_PROFILE_CACHE: dict[str, tuple[float, ArtistProfileDTO]] = {}
_TRACK_CACHE: dict[str, tuple[float, TrackDTO]] = {}
_PLAYLIST_SNAPSHOT_CACHE: dict[str, tuple[str, PlaylistDTO]] = {}
_ARTIST_TOP_TRACKS_CACHE: dict[str, tuple[float, list[TrackDTO]]] = {}
_ARTIST_GENRES_CACHE: dict[str, tuple[float, tuple[str, ...]]] = {}
_ARTIST_ALBUMS_TRACKS_CACHE: dict[str, tuple[float, list[TrackDTO]]] = {}
_GENRE_TRACKS_CACHE: dict[str, tuple[float, list[TrackDTO]]] = {}
_SEARCH_TRACKS_CACHE: dict[str, tuple[float, list[TrackDTO]]] = {}
_TRACK_ARTISTS_CACHE: dict[str, tuple[float, tuple[str, tuple[tuple[str, str], ...]]]] = {}


def _ttl_cache_get(cache: dict[str, tuple[float, Any]], key: str, ttl: float) -> Any | None:
    entry = cache.get(key)
    if not entry:
        return None
    ts, value = entry
    if (time.monotonic() - ts) >= ttl:
        cache.pop(key, None)
        return None
    return value


def _ttl_cache_set(cache: dict[str, tuple[float, Any]], key: str, value: Any, max_size: int = 200) -> None:
    if len(cache) > max_size:
        cache.clear()
    cache[key] = (time.monotonic(), value)


def _parse_retry_after(resp: httpx.Response) -> int | None:
    raw = resp.headers.get("Retry-After")
    if not raw:
        return None
    try:
        return max(1, int(float(raw)))
    except ValueError:
        return None


def _format_wait(seconds: int) -> str:
    if seconds < 60:
        return f"через {seconds} с"
    minutes, _ = divmod(seconds, 60)
    if minutes < 60:
        return f"через {minutes} мин"
    hours, rem_min = divmod(minutes, 60)
    return f"через {hours} ч {rem_min} мин" if rem_min else f"через {hours} ч"


def _first_image(images: list[dict[str, Any]] | None) -> str | None:
    if not images:
        return None
    for img in images:
        if isinstance(img, dict) and img.get("url"):
            return str(img["url"])
    return None


def _parse_year(release_date: str | None) -> int | None:
    if not release_date:
        return None
    part = release_date.split("-", 1)[0]
    return int(part) if part.isdigit() else None


def _to_track(
    item: dict[str, Any] | None,
    *,
    album_override: dict[str, Any] | None = None,
    liked: bool = False,
) -> TrackDTO | None:
    if not isinstance(item, dict):
        return None
    tid = item.get("id")
    title = item.get("name")
    if not tid or not title:
        return None

    raw_artists = [a for a in (item.get("artists") or []) if isinstance(a, dict) and a.get("name")]
    artists = tuple(str(a["name"]) for a in raw_artists) or ("Неизвестный исполнитель",)
    artist_ids = tuple(str(a["id"]) for a in raw_artists) if all(a.get("id") for a in raw_artists) else ()

    album_obj = album_override or item.get("album") or {}
    album_name = album_obj.get("name") if isinstance(album_obj, dict) else None
    artwork_url = _first_image(album_obj.get("images")) if isinstance(album_obj, dict) else None

    ext_urls = item.get("external_urls") or {}
    external_url = ext_urls.get("spotify") or f"https://open.spotify.com/track/{tid}"

    external_ids = item.get("external_ids") or {}
    isrc = external_ids.get("isrc")

    duration_ms = item.get("duration_ms")
    if duration_ms is not None:
        duration_ms = max(0, int(duration_ms))

    return TrackDTO(
        service=Service.SPOTIFY,
        service_id=str(tid),
        title=str(title),
        artists=artists,
        artist_ids=artist_ids,
        is_playable=bool(item.get("is_playable", True)),
        duration_ms=duration_ms,
        album=str(album_name) if album_name else None,
        isrc=str(isrc) if isrc else None,
        playback=PlaybackDTO(kind=PlaybackKind.SPOTIFY_SDK, ref=f"spotify:track:{tid}"),
        external_url=str(external_url),
        artwork_url=artwork_url,
        liked=liked,
    )


def _to_artist(item: dict[str, Any] | None) -> ArtistDTO | None:
    if not isinstance(item, dict):
        return None
    aid = item.get("id")
    name = item.get("name")
    if not aid or not name:
        return None
    ext_urls = item.get("external_urls") or {}
    return ArtistDTO(
        service=Service.SPOTIFY,
        service_id=str(aid),
        name=str(name),
        genres=tuple(str(g) for g in (item.get("genres") or []) if g),
        artwork_url=_first_image(item.get("images")),
        external_url=ext_urls.get("spotify") or f"https://open.spotify.com/artist/{aid}",
    )


def _to_album(
    item: dict[str, Any] | None,
    *,
    tracks: tuple[TrackDTO, ...] | None = None,
) -> AlbumDTO | None:
    if not isinstance(item, dict):
        return None
    albid = item.get("id")
    title = item.get("name")
    if not albid or not title:
        return None
    raw_artists = [str(a["name"]) for a in (item.get("artists") or []) if isinstance(a, dict) and a.get("name")]
    artist_str = ", ".join(raw_artists) if raw_artists else None
    ext_urls = item.get("external_urls") or {}
    return AlbumDTO(
        service=Service.SPOTIFY,
        service_id=str(albid),
        title=str(title),
        artist=artist_str,
        year=_parse_year(item.get("release_date")),
        tracks_count=item.get("total_tracks"),
        artwork_url=_first_image(item.get("images")),
        external_url=ext_urls.get("spotify") or f"https://open.spotify.com/album/{albid}",
        tracks=tracks,
    )


def _to_playlist(
    item: dict[str, Any] | None,
    *,
    tracks: tuple[TrackDTO, ...] | None = None,
) -> PlaylistDTO | None:
    if not isinstance(item, dict):
        return None
    pid = item.get("id")
    title = item.get("name")
    if not pid or not title:
        return None
    owner = item.get("owner") or {}
    owner_name = owner.get("display_name") or owner.get("id")
    tracks_meta = item.get("tracks") or {}
    ext_urls = item.get("external_urls") or {}
    return PlaylistDTO(
        service=Service.SPOTIFY,
        service_id=str(pid),
        title=str(title),
        description=item.get("description") or None,
        owner_name=str(owner_name) if owner_name else None,
        tracks_count=tracks_meta.get("total") if isinstance(tracks_meta, dict) else None,
        artwork_url=_first_image(item.get("images")),
        external_url=ext_urls.get("spotify") or f"https://open.spotify.com/playlist/{pid}",
        tracks=tracks,
    )


class SpotifyAdapter(BaseMusicAdapter):
    """Adapter for Spotify Web API using user OAuth credentials (PKCE / refresh token)."""

    service: ClassVar[Service] = Service.SPOTIFY
    official: ClassVar[bool] = True

    def __init__(
        self,
        token: str | None = None,
        *,
        refresh_token: str | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        expires_at: float | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._token = token
        self._refresh_token = refresh_token
        self._client_id = client_id
        self._client_secret = client_secret
        self._expires_at = expires_at
        self._credentials_refreshed = False
        self._refresh_lock = threading.Lock()
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=10.0)

    def pop_refreshed_credentials(self) -> tuple[str, str | None, float | None] | None:
        """Return `(access_token, refresh_token, expires_at)` if tokens were refreshed since last check."""
        if not self._credentials_refreshed or not self._token:
            return None
        self._credentials_refreshed = False
        return (self._token, self._refresh_token, self._expires_at)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _can_refresh(self) -> bool:
        return bool(self._refresh_token and self._client_id)

    def _refresh_access_token(self, *, force: bool = False) -> None:
        with self._refresh_lock:
            if not force and self._token and self._expires_at is not None and time.time() < self._expires_at - 30:
                return
            if not self._can_refresh():
                raise AdapterError(ErrorKind.AUTH_FAILED, "Требуется повторная авторизация в Spotify", 401)
            data: dict[str, str] = {
                "grant_type": "refresh_token",
                "refresh_token": str(self._refresh_token),
                "client_id": str(self._client_id),
            }
            if self._client_secret:
                data["client_secret"] = self._client_secret
            try:
                resp = self._client.post(_TOKEN_URL, data=data)
            except httpx.TimeoutException as exc:
                raise AdapterError(ErrorKind.TIMEOUT, "Таймаут обновления токена Spotify") from exc
            except httpx.RequestError as exc:
                raise AdapterError(ErrorKind.UNAVAILABLE, f"Ошибка сети Spotify: {exc}") from exc

            if resp.status_code in (400, 401, 403):
                raise AdapterError(ErrorKind.AUTH_FAILED, "Сессия Spotify истекла — перепривяжите аккаунт", resp.status_code)
            if resp.status_code >= 400:
                raise AdapterError(ErrorKind.UNAVAILABLE, f"Ошибка Spotify ({resp.status_code})", resp.status_code)

            payload = resp.json()
            new_token = payload.get("access_token")
            if not new_token:
                raise AdapterError(ErrorKind.AUTH_FAILED, "Spotify не вернул access_token")
            self._token = str(new_token)
            if payload.get("refresh_token"):
                self._refresh_token = str(payload["refresh_token"])
            if payload.get("expires_in"):
                self._expires_at = time.time() + int(payload["expires_in"])
            self._credentials_refreshed = True

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        allow_404: bool = False,
    ) -> dict[str, Any] | None:
        if (not self._token or (self._expires_at is not None and time.time() >= self._expires_at - 30)) and self._can_refresh():
            self._refresh_access_token()

        if not self._token:
            raise AdapterError(ErrorKind.AUTH_FAILED, "Spotify не авторизован", 401)

        url = f"{_API_BASE}{path}"
        for attempt in range(2):
            try:
                resp = self._client.request(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    headers={"Authorization": f"Bearer {self._token}"},
                )
            except httpx.TimeoutException as exc:
                raise AdapterError(ErrorKind.TIMEOUT, "Таймаут запроса к Spotify") from exc
            except httpx.RequestError as exc:
                raise AdapterError(ErrorKind.UNAVAILABLE, f"Ошибка сети Spotify: {exc}") from exc

            if resp.status_code == 401 and attempt == 0 and self._can_refresh():
                self._refresh_access_token(force=True)
                continue
            if allow_404 and resp.status_code == 404:
                return None
            if resp.status_code == 401:
                raise AdapterError(ErrorKind.AUTH_FAILED, "Токен Spotify недействителен", 401)
            if resp.status_code == 403:
                msg = ""
                try:
                    err_data = resp.json()
                    if isinstance(err_data, dict) and isinstance(err_data.get("error"), dict):
                        msg = str(err_data["error"].get("message") or "")
                except Exception:  # noqa: BLE001
                    msg = ""
                if "country" in msg.lower():
                    raise AdapterError(
                        ErrorKind.UNAVAILABLE,
                        "Spotify недоступен в текущем регионе (требуется VPN)",
                        403,
                    )
                raise AdapterError(ErrorKind.AUTH_FAILED, "Недостаточно прав в Spotify", 403)
            if resp.status_code == 429:
                retry_after = _parse_retry_after(resp)
                if attempt == 0 and retry_after is not None and retry_after <= 5:
                    time.sleep(retry_after)
                    continue
                suffix = f" (повторите {_format_wait(retry_after)})" if retry_after else ""
                raise AdapterError(
                    ErrorKind.RATE_LIMIT,
                    f"Превышен лимит запросов к Spotify{suffix}",
                    429,
                )
            if resp.status_code >= 400:
                detail = ""
                try:
                    err_data = resp.json()
                    if isinstance(err_data, dict) and isinstance(err_data.get("error"), dict):
                        detail = str(err_data["error"].get("message") or "")
                except Exception:  # noqa: BLE001
                    detail = ""
                suffix = f": {detail}" if detail else ""
                raise AdapterError(
                    ErrorKind.UNAVAILABLE,
                    f"Ошибка Spotify API ({resp.status_code}{suffix})",
                    resp.status_code,
                )

            if resp.status_code == 204 or not resp.content:
                return {}
            return resp.json()

        raise AdapterError(ErrorKind.AUTH_FAILED, "Не удалось обновить токен Spotify", 401)

    def search(
        self,
        query: str,
        types: frozenset[SearchType] = frozenset({SearchType.TRACK}),
        limit: int = 10,
        offset: int = 0,
    ) -> SearchResultDTO:
        spotify_types = ",".join(t.value for t in types) or "track"
        target_limit = max(limit, 1)
        cur_offset = max(offset, 0)

        tracks_list: list[TrackDTO] = []
        artists_list: list[ArtistDTO] = []
        albums_list: list[AlbumDTO] = []
        playlists_list: list[PlaylistDTO] = []
        has_more = False

        # Spotify caps GET /search `limit` at 10; fetch in chunks of 10 when limit > 10.
        while True:
            page_limit = min(10, target_limit)
            data = self._request(
                "GET",
                "/search",
                params={"q": query, "type": spotify_types, "limit": page_limit, "offset": cur_offset},
            ) or {}

            page_tracks = [
                dt
                for item in (data.get("tracks") or {}).get("items") or []
                if (dt := _to_track(item))
            ] if SearchType.TRACK in types else []

            page_artists = [
                da
                for item in (data.get("artists") or {}).get("items") or []
                if (da := _to_artist(item))
            ] if SearchType.ARTIST in types else []

            page_albums = [
                dalb
                for item in (data.get("albums") or {}).get("items") or []
                if (dalb := _to_album(item))
            ] if SearchType.ALBUM in types else []

            page_playlists = [
                dp
                for item in (data.get("playlists") or {}).get("items") or []
                if (dp := _to_playlist(item))
            ] if SearchType.PLAYLIST in types else []

            tracks_list.extend(page_tracks)
            artists_list.extend(page_artists)
            albums_list.extend(page_albums)
            playlists_list.extend(page_playlists)

            type_keys = [
                k
                for st, k in (
                    (SearchType.TRACK, "tracks"),
                    (SearchType.ARTIST, "artists"),
                    (SearchType.ALBUM, "albums"),
                    (SearchType.PLAYLIST, "playlists"),
                )
                if st in types
            ]
            has_next = any(bool((data.get(k) or {}).get("next")) for k in type_keys)
            got_any = bool(page_tracks or page_artists or page_albums or page_playlists)

            collected_max = max(
                len(tracks_list) if SearchType.TRACK in types else 0,
                len(artists_list) if SearchType.ARTIST in types else 0,
                len(albums_list) if SearchType.ALBUM in types else 0,
                len(playlists_list) if SearchType.PLAYLIST in types else 0,
            )
            if not has_next or not got_any or collected_max >= target_limit:
                has_more = has_next
                break
            cur_offset += page_limit

        return SearchResultDTO(
            query=query,
            tracks=tuple(tracks_list[:target_limit]),
            artists=tuple(artists_list[:target_limit]),
            albums=tuple(albums_list[:target_limit]),
            playlists=tuple(playlists_list[:target_limit]),
            has_more=has_more,
        )

    def get_track(self, service_id: str) -> TrackDTO | None:
        sid = _validate_spotify_id(service_id)
        if sid is None:
            return None
        cached = _ttl_cache_get(_TRACK_CACHE, sid, _RECOMMENDATION_CACHE_TTL)
        if cached is not None:
            return cached
        data = self._request("GET", f"/tracks/{sid}", allow_404=True)
        track = _to_track(data)
        if track is not None:
            _ttl_cache_set(_TRACK_CACHE, sid, track)
        return track

    def get_artist(self, service_id: str) -> ArtistDTO | None:
        sid = _validate_spotify_id(service_id)
        if sid is None:
            return None
        data = self._request("GET", f"/artists/{sid}", allow_404=True)
        return _to_artist(data)

    def get_artist_profile(self, service_id: str) -> ArtistProfileDTO | None:
        sid = _validate_spotify_id(service_id)
        if sid is None:
            return None
        cached = _ttl_cache_get(_ARTIST_PROFILE_CACHE, sid, _ARTIST_PROFILE_CACHE_TTL)
        if cached is not None:
            return cached
        data = self._request("GET", f"/artists/{sid}", allow_404=True)
        artist_dto = _to_artist(data)
        if artist_dto is None or not data:
            return None

        albums: list[AlbumDTO] = []
        seen_ids: set[str] = set()
        for page_offset in (0, 10):
            try:
                alb_data = self._request(
                    "GET",
                    f"/artists/{sid}/albums",
                    params={"include_groups": "album,single", "limit": 10, "offset": page_offset},
                    allow_404=True,
                ) or {}
            except AdapterError as exc:
                log.warning("Spotify artist albums failed for %s (offset=%d): %s", service_id, page_offset, exc)
                break
            for item in alb_data.get("items") or []:
                if not isinstance(item, dict):
                    continue
                if (alb := _to_album(item)) and alb.service_id not in seen_ids:
                    seen_ids.add(alb.service_id)
                    albums.append(alb)
            if not alb_data.get("next"):
                break

        raw_top = self._get_artist_top_tracks(service_id)
        if not raw_top:
            norm_name = artist_dto.name.casefold()
            searched = self._search_tracks_cached(artist_dto.name, limit=10)
            by_artist = [t for t in searched if any(a.casefold() == norm_name for a in t.artists)]
            raw_top = by_artist or searched
        top_tracks = tuple(raw_top[:15])
        profile = ArtistProfileDTO(
            artist=artist_dto,
            albums=tuple(albums),
            top_tracks=top_tracks,
        )
        if albums or top_tracks:
            _ttl_cache_set(_ARTIST_PROFILE_CACHE, service_id, profile)
        return profile

    def _paginate_tracks(
        self,
        initial_page: dict[str, Any],
        path: str,
        page_limit: int,
        max_items: int = 500,
    ) -> list[Any]:
        """Follow Spotify `next` pagination links for album/playlist track pages."""
        tracks_page = initial_page
        raw_items = list(tracks_page.get("items") or [])
        offset = len(raw_items)
        while tracks_page.get("next") and len(raw_items) < max_items:
            next_page = self._request(
                "GET",
                path,
                params={"offset": offset, "limit": page_limit},
                allow_404=True,
            )
            if not next_page:
                break
            page_items = next_page.get("items") or []
            if not page_items:
                break
            raw_items.extend(page_items)
            offset += len(page_items)
            tracks_page = next_page
        return raw_items

    def get_album(self, service_id: str) -> AlbumDTO | None:
        sid = _validate_spotify_id(service_id)
        if sid is None:
            return None
        now = time.monotonic()
        cached = _ALBUM_CACHE.get(sid)
        if cached and (now - cached[0]) < _ALBUM_CACHE_TTL:
            return cached[1]
        data = self._request("GET", f"/albums/{sid}", allow_404=True)
        if not data:
            return None
        raw_items = self._paginate_tracks(
            data.get("tracks") or {},
            f"/albums/{sid}/tracks",
            page_limit=50,
        )
        tracks = tuple(dt for item in raw_items if (dt := _to_track(item, album_override=data)))
        album = _to_album(data, tracks=tracks or None)
        if album:
            if len(_ALBUM_CACHE) > 200:
                _ALBUM_CACHE.clear()
            _ALBUM_CACHE[sid] = (now, album)
        return album

    def get_playlist(self, service_id: str) -> PlaylistDTO | None:
        if service_id == "me:liked":
            favs = self.get_user_favorites(limit=500)
            return PlaylistDTO(
                service=Service.SPOTIFY,
                service_id="me:liked",
                title="Любимые треки",
                tracks_count=len(favs),
                tracks=tuple(favs),
            )

        if service_id.startswith("album:"):
            alb = self.get_album(service_id.removeprefix("album:"))
            if not alb:
                return None
            return PlaylistDTO(
                service=Service.SPOTIFY,
                service_id=service_id,
                title=alb.title,
                owner_name=alb.artist,
                tracks_count=alb.tracks_count,
                artwork_url=alb.artwork_url,
                external_url=alb.external_url,
                tracks=alb.tracks,
            )

        sid = _validate_spotify_id(service_id)
        if sid is None:
            return None

        data = self._request("GET", f"/playlists/{sid}", allow_404=True)
        if not data:
            return None

        snapshot_id = str(data.get("snapshot_id") or "")
        cached_pl = _PLAYLIST_SNAPSHOT_CACHE.get(sid)
        if snapshot_id and cached_pl and cached_pl[0] == snapshot_id:
            return cached_pl[1]

        raw_items = self._paginate_tracks(
            data.get("tracks") or {},
            f"/playlists/{sid}/tracks",
            page_limit=100,
        )

        tracks = tuple(
            dt
            for entry in raw_items
            if isinstance(entry, dict) and (dt := _to_track(entry.get("track")))
        )
        playlist = _to_playlist(data, tracks=tracks)
        if playlist and snapshot_id:
            if len(_PLAYLIST_SNAPSHOT_CACHE) > 200:
                _PLAYLIST_SNAPSHOT_CACHE.clear()
            _PLAYLIST_SNAPSHOT_CACHE[service_id] = (snapshot_id, playlist)
        return playlist

    def get_user_playlists(self, account_id: str | None = None, limit: int = 50) -> list[PlaylistDTO]:
        result: list[PlaylistDTO] = []
        offset = 0
        while len(result) < limit:
            page_limit = min(50, limit - len(result))
            data = self._request("GET", "/me/playlists", params={"offset": offset, "limit": page_limit}) or {}
            items = data.get("items") or []
            for item in items:
                if dp := _to_playlist(item):
                    result.append(dp)
            if not data.get("next") or len(items) < page_limit:
                break
            offset += len(items)

        return result[:limit]

    def get_user_albums(self, account_id: str | None = None, limit: int = 50) -> list[AlbumDTO]:
        result: list[AlbumDTO] = []
        alb_offset = 0
        while len(result) < limit:
            page_limit = min(50, limit - len(result))
            data = self._request("GET", "/me/albums", params={"offset": alb_offset, "limit": page_limit}) or {}
            items = data.get("items") or []
            for entry in items:
                alb_raw = entry.get("album") if isinstance(entry, dict) else None
                if alb_dto := _to_album(alb_raw):
                    result.append(alb_dto)
            if not data.get("next") or len(items) < page_limit:
                break
            alb_offset += len(items)
        return result[:limit]

    def sync_user_favorites(
        self,
        known_latest_added_at: str | None = None,
        known_total: int | None = None,
        max_items: int = 500,
    ) -> tuple[list[tuple[TrackDTO, str | None]], str | None, int | None, bool]:
        """Incrementally sync Spotify saved tracks using `added_at` and `total`.

        Returns `(items_with_added_at, new_latest_added_at, remote_total, is_full_sync)`.
        """
        data = self._request("GET", "/me/tracks", params={"offset": 0, "limit": 50}) or {}
        items = data.get("items") or []
        remote_total = data.get("total") if isinstance(data.get("total"), int) else None
        first_added_at = (
            str(items[0]["added_at"])
            if items and isinstance(items[0], dict) and items[0].get("added_at")
            else None
        )

        # Fast-path: nothing added and nothing removed
        if (
            known_latest_added_at
            and first_added_at == known_latest_added_at
            and remote_total is not None
            and remote_total == known_total
        ):
            return ([], known_latest_added_at, remote_total, False)

        is_incremental = bool(
            known_latest_added_at
            and (known_total is None or remote_total is None or remote_total >= known_total)
        )

        collected: list[tuple[TrackDTO, str | None]] = []
        offset = 0
        page_data = data
        while len(collected) < max_items:
            page_items = page_data.get("items") or []
            reached_known = False
            for entry in page_items:
                if not isinstance(entry, dict):
                    continue
                added_at = str(entry["added_at"]) if entry.get("added_at") else None
                if is_incremental and known_latest_added_at and added_at and added_at <= known_latest_added_at:
                    reached_known = True
                    break
                if dt := _to_track(entry.get("track"), liked=True):
                    collected.append((dt, added_at))

            if reached_known or not page_data.get("next") or len(page_items) < 50 or len(collected) >= max_items:
                break
            offset += len(page_items)
            page_data = self._request("GET", "/me/tracks", params={"offset": offset, "limit": 50}) or {}

        return (collected[:max_items], first_added_at, remote_total, not is_incremental)

    def get_user_favorites(self, account_id: str | None = None, limit: int = 50) -> list[TrackDTO]:
        result: list[TrackDTO] = []
        offset = 0
        while len(result) < limit:
            page_limit = min(50, limit - len(result))
            data = self._request("GET", "/me/tracks", params={"offset": offset, "limit": page_limit}) or {}
            items = data.get("items") or []
            for entry in items:
                if isinstance(entry, dict) and (dt := _to_track(entry.get("track"), liked=True)):
                    result.append(dt)
            if not data.get("next") or len(items) < page_limit:
                break
            offset += len(items)
        return result[:limit]

    def set_track_like(self, service_id: str, liked: bool) -> bool:
        sid = _validate_spotify_id(service_id)
        if sid is None:
            raise AdapterError(ErrorKind.UNKNOWN, "Некорректный идентификатор трека Spotify", status_code=400)
        method = "PUT" if liked else "DELETE"
        self._request(method, "/me/tracks", json_body={"ids": [sid]})
        return True

    def _get_track_info(self, service_id: str) -> tuple[str, tuple[tuple[str, str], ...]] | None:
        sid = _validate_spotify_id(service_id)
        if sid is None:
            return None
        cached = _ttl_cache_get(_TRACK_ARTISTS_CACHE, sid, _RECOMMENDATION_CACHE_TTL)
        if cached is not None:
            return cached
        try:
            track_data = self._request("GET", f"/tracks/{sid}") or {}
        except AdapterError as exc:
            log.warning("Spotify track lookup failed for %s: %s", sid, exc)
            return None
        title = str(track_data.get("name") or "")
        artists = tuple(
            (str(a["id"]), str(a.get("name") or ""))
            for a in (track_data.get("artists") or [])
            if isinstance(a, dict) and a.get("id")
        )
        info = (title, artists)
        _ttl_cache_set(_TRACK_ARTISTS_CACHE, sid, info)
        return info

    def _get_artist_top_tracks(self, artist_id: str) -> list[TrackDTO]:
        aid = _validate_spotify_id(artist_id)
        if aid is None:
            return []
        cached = _ttl_cache_get(_ARTIST_TOP_TRACKS_CACHE, aid, _RECOMMENDATION_CACHE_TTL)
        if cached is not None:
            return list(cached)
        try:
            top_data = self._request("GET", f"/artists/{aid}/top-tracks", params={"market": "from_token"}) or {}
        except AdapterError as exc:
            log.debug("Spotify artist top-tracks failed for %s: %s", aid, exc)
            _ttl_cache_set(_ARTIST_TOP_TRACKS_CACHE, aid, [])
            return []
        tracks = [dt for item in (top_data.get("tracks") or []) if (dt := _to_track(item)) is not None]
        _ttl_cache_set(_ARTIST_TOP_TRACKS_CACHE, aid, tracks)
        return list(tracks)

    def _get_artist_genres(self, artist_id: str) -> tuple[str, ...]:
        aid = _validate_spotify_id(artist_id)
        if aid is None:
            return ()
        cached = _ttl_cache_get(_ARTIST_GENRES_CACHE, aid, _RECOMMENDATION_CACHE_TTL)
        if cached is not None:
            return cached
        try:
            data = self._request("GET", f"/artists/{aid}", allow_404=True) or {}
        except AdapterError as exc:
            log.debug("Spotify artist lookup failed for %s: %s", aid, exc)
            return ()
        genres = tuple(str(g).strip() for g in (data.get("genres") or []) if g and str(g).strip())
        _ttl_cache_set(_ARTIST_GENRES_CACHE, aid, genres)
        return genres

    def _search_tracks_by_genre(self, genre: str, *, limit: int = 10) -> list[TrackDTO]:
        key = genre.casefold().strip()
        if not key:
            return []
        cached = _ttl_cache_get(_GENRE_TRACKS_CACHE, key, _RECOMMENDATION_CACHE_TTL)
        if cached is not None:
            return list(cached)[:limit]
        try:
            data = self._request(
                "GET",
                "/search",
                params={"q": f'genre:"{genre}"', "type": "track", "limit": min(10, max(1, limit))},
            ) or {}
        except AdapterError as exc:
            log.debug("Spotify genre search failed for %s: %s", genre, exc)
            return []
        tracks = [
            dt
            for item in (data.get("tracks") or {}).get("items") or []
            if (dt := _to_track(item)) is not None
        ]
        _ttl_cache_set(_GENRE_TRACKS_CACHE, key, tracks)
        return list(tracks)[:limit]

    def _search_tracks_cached(self, query: str, *, offset: int = 0, limit: int = 10) -> list[TrackDTO]:
        q_clean = query.strip()
        if not q_clean:
            return []
        cache_key = f"{q_clean.casefold()}::{offset}"
        cached = _ttl_cache_get(_SEARCH_TRACKS_CACHE, cache_key, _RECOMMENDATION_CACHE_TTL)
        if cached is not None:
            return list(cached)[:limit]
        try:
            data = self._request(
                "GET",
                "/search",
                params={"q": q_clean, "type": "track", "limit": min(10, max(1, limit)), "offset": offset},
            ) or {}
        except AdapterError as exc:
            log.debug("Spotify track search failed for %s: %s", q_clean, exc)
            return []
        tracks = [
            dt
            for item in (data.get("tracks") or {}).get("items") or []
            if (dt := _to_track(item)) is not None
        ]
        _ttl_cache_set(_SEARCH_TRACKS_CACHE, cache_key, tracks)
        return list(tracks)[:limit]

    def _get_artist_album_tracks(self, artist_id: str, *, limit: int = 12) -> list[TrackDTO]:
        aid = _validate_spotify_id(artist_id)
        if aid is None:
            return []
        cached = _ttl_cache_get(_ARTIST_ALBUMS_TRACKS_CACHE, aid, _RECOMMENDATION_CACHE_TTL)
        if cached is not None:
            return list(cached)[:limit]
        try:
            data = self._request(
                "GET",
                f"/artists/{aid}/albums",
                params={"include_groups": "appears_on,album,single", "limit": 6},
                allow_404=True,
            ) or {}
        except AdapterError as exc:
            log.debug("Spotify artist albums failed for %s: %s", aid, exc)
            return []

        raw_albums = [a for a in (data.get("items") or []) if isinstance(a, dict) and a.get("id")]
        # Prefer appears_on / remix / compilation albums first to surface collaborators & new artists
        raw_albums.sort(
            key=lambda a: (
                0 if a.get("album_group") == "appears_on" else (1 if "remix" in str(a.get("name") or "").lower() else 2)
            )
        )

        tracks: list[TrackDTO] = []
        for alb in raw_albums[:2]:
            alb_id = _validate_spotify_id(str(alb["id"]))
            if alb_id is None:
                continue
            try:
                tr_data = self._request(
                    "GET",
                    f"/albums/{alb_id}/tracks",
                    params={"limit": 15},
                    allow_404=True,
                ) or {}
            except AdapterError as exc:
                log.debug("Spotify album tracks failed for %s: %s", alb_id, exc)
                continue
            for item in tr_data.get("items") or []:
                if (dt := _to_track(item, album_override=alb)) is not None:
                    tracks.append(dt)
                    if len(tracks) >= limit:
                        break
            if len(tracks) >= limit:
                break

        _ttl_cache_set(_ARTIST_ALBUMS_TRACKS_CACHE, artist_id, tracks)
        return list(tracks)[:limit]

    @staticmethod
    def _append_unique_tracks(
        out: list[TrackDTO],
        candidates: list[TrackDTO],
        seen_ids: set[str],
        *,
        limit: int,
        exclude_artist_ids: set[str] | None = None,
        max_added: int | None = None,
    ) -> int:
        added = 0
        for dt in candidates:
            if len(out) >= limit or (max_added is not None and added >= max_added):
                break
            if dt.service_id in seen_ids:
                continue
            if exclude_artist_ids and any(aid in exclude_artist_ids for aid in dt.artist_ids):
                continue
            seen_ids.add(dt.service_id)
            out.append(dt)
            added += 1
        return added

    def get_similar_tracks(
        self,
        service_id: str,
        limit: int = 20,
    ) -> list[TrackDTO]:
        if not service_id or limit <= 0:
            return []
        info = self._get_track_info(service_id)
        if info is None:
            return []

        _, track_artists = info
        artist_ids = [aid for aid, _ in track_artists]
        artist_names = [name for _, name in track_artists if name]
        seed_artist_ids = set(artist_ids)

        out: list[TrackDTO] = []
        seen_ids: set[str] = {service_id}

        # 1. Discover new artists via primary genre (if available in Spotify API)
        for aid in artist_ids[:1]:
            genres = self._get_artist_genres(aid)
            if genres:
                genre_tracks = self._search_tracks_by_genre(genres[0], limit=min(10, limit))
                self._append_unique_tracks(
                    out,
                    genre_tracks,
                    seen_ids,
                    limit=limit,
                    exclude_artist_ids=seed_artist_ids,
                )

        # 2. Discover collaborators, remixes, and album cuts via /artists/{id}/albums -> /albums/{id}/tracks
        for aid in artist_ids[:1]:
            if len(out) >= limit:
                break
            album_tracks = self._get_artist_album_tracks(aid, limit=min(12, limit))
            # Prefer tracks by other artists first, then other tracks by the seed artist
            self._append_unique_tracks(
                out,
                album_tracks,
                seen_ids,
                limit=limit,
                exclude_artist_ids=seed_artist_ids,
            )
            self._append_unique_tracks(
                out,
                album_tracks,
                seen_ids,
                limit=limit,
                max_added=4,
            )

        # 3. Search deeper cuts / remixes / features via /search (offset=10 skips most-liked hits)
        if len(out) < min(limit, 8) and artist_names:
            search_tracks = self._search_tracks_cached(artist_names[0], offset=10, limit=10)
            self._append_unique_tracks(
                out,
                search_tracks,
                seen_ids,
                limit=limit,
            )

        # 4. Fallback to top-tracks (if permitted by Spotify app quota mode)
        if not out:
            for aid in artist_ids[:1]:
                top_tracks = self._get_artist_top_tracks(aid)
                self._append_unique_tracks(
                    out,
                    top_tracks,
                    seen_ids,
                    limit=limit,
                )

        return out

    def get_personal_recommendations(
        self,
        limit: int = 30,
    ) -> list[TrackDTO]:
        if limit <= 0:
            return []
        try:
            saved_data = self._request("GET", "/me/tracks", params={"offset": 0, "limit": 20}) or {}
        except AdapterError as exc:
            log.warning("Spotify get_personal_recommendations /me/tracks failed: %s", exc)
            return []

        seen_ids: set[str] = set()
        artist_ids: list[str] = []
        artist_names: list[str] = []
        seen_artists: set[str] = set()
        for entry in saved_data.get("items") or []:
            track = entry.get("track") if isinstance(entry, dict) else None
            if not isinstance(track, dict):
                continue
            if track.get("id"):
                seen_ids.add(str(track["id"]))
            for art in track.get("artists") or []:
                if isinstance(art, dict) and art.get("id"):
                    aid = str(art["id"])
                    if aid not in seen_artists:
                        seen_artists.add(aid)
                        artist_ids.append(aid)
                        if art.get("name"):
                            artist_names.append(str(art["name"]))

        seed_artist_ids = set(artist_ids)
        out: list[TrackDTO] = []

        # 1. Discover new artists via genre (if available in Spotify API)
        for aid in artist_ids[:2]:
            genres = self._get_artist_genres(aid)
            if not genres:
                continue
            genre_tracks = self._search_tracks_by_genre(genres[0], limit=10)
            self._append_unique_tracks(
                out,
                genre_tracks,
                seen_ids,
                limit=limit,
                exclude_artist_ids=seed_artist_ids,
            )
            if len(out) >= min(limit, 8):
                break

        # 2. Discover tracks from artist albums & appears_on compilations (works in Dev Mode)
        for aid in artist_ids[:3]:
            if len(out) >= limit:
                break
            album_tracks = self._get_artist_album_tracks(aid, limit=10)
            self._append_unique_tracks(
                out,
                album_tracks,
                seen_ids,
                limit=limit,
                exclude_artist_ids=seed_artist_ids,
            )
            self._append_unique_tracks(
                out,
                album_tracks,
                seen_ids,
                limit=limit,
                max_added=3,
            )

        # 3. Search deeper cuts / remixes via /search with offset=10
        for name in artist_names[:2]:
            if len(out) >= limit:
                break
            search_tracks = self._search_tracks_cached(name, offset=10, limit=10)
            self._append_unique_tracks(
                out,
                search_tracks,
                seen_ids,
                limit=limit,
                max_added=4,
            )

        # 4. Fallback to top tracks only if discovery returned few/no tracks
        if len(out) < min(limit, 5):
            per_artist_cap = 1 if out else limit
            for aid in artist_ids[:3]:
                if len(out) >= limit:
                    break
                top_tracks = self._get_artist_top_tracks(aid)
                self._append_unique_tracks(
                    out,
                    top_tracks,
                    seen_ids,
                    limit=limit,
                    max_added=per_artist_cap,
                )

        return out

    def get_artist_radio(
        self,
        artist_id: str,
        *,
        artist_name: str | None = None,
        seed_track_id: str | None = None,
        limit: int = 20,
    ) -> list[TrackDTO]:
        if limit <= 0 or (not artist_id and not seed_track_id and not artist_name):
            return []
        out: list[TrackDTO] = []
        seen_ids: set[str] = set()
        seed_artist_ids = {artist_id} if artist_id else set()

        if artist_id:
            genres = self._get_artist_genres(artist_id)
            if genres:
                genre_tracks = self._search_tracks_by_genre(genres[0], limit=min(10, limit))
                self._append_unique_tracks(
                    out,
                    genre_tracks,
                    seen_ids,
                    limit=limit,
                    exclude_artist_ids=seed_artist_ids,
                )

            album_tracks = self._get_artist_album_tracks(artist_id, limit=min(20, limit))
            self._append_unique_tracks(
                out,
                album_tracks,
                seen_ids,
                limit=limit,
                exclude_artist_ids=seed_artist_ids,
            )
            self._append_unique_tracks(
                out,
                album_tracks,
                seen_ids,
                limit=limit,
                max_added=8,
            )

        if len(out) < limit and seed_track_id:
            similar = self.get_similar_tracks(seed_track_id, limit=limit)
            self._append_unique_tracks(out, similar, seen_ids, limit=limit)

        if len(out) < limit and artist_name:
            for search_offset in (10, 20):
                if len(out) >= limit:
                    break
                search_tracks = self._search_tracks_cached(artist_name, offset=search_offset, limit=10)
                self._append_unique_tracks(out, search_tracks, seen_ids, limit=limit)

        if not out and artist_id:
            top_tracks = self._get_artist_top_tracks(artist_id)
            self._append_unique_tracks(out, top_tracks, seen_ids, limit=limit)

        return out[:limit]

    @classmethod
    def create_from_credentials(
        cls,
        token: str | None = None,
        extra_data: str | None = None,
    ) -> BaseMusicAdapter | None:
        extra: dict[str, Any] = {}
        if extra_data:
            try:
                parsed = json.loads(extra_data)
                if isinstance(parsed, dict):
                    extra = parsed
            except json.JSONDecodeError:
                log.warning("Invalid JSON in Spotify extra_data")

        refresh_token = extra.get("refresh_token")
        client_id = extra.get("client_id")
        client_secret = extra.get("client_secret")
        expires_at = extra.get("expires_at")

        if not token and not (refresh_token and client_id):
            return None

        return cls(
            token=token,
            refresh_token=str(refresh_token) if refresh_token else None,
            client_id=str(client_id) if client_id else None,
            client_secret=str(client_secret) if client_secret else None,
            expires_at=float(expires_at) if expires_at is not None else None,
        )
