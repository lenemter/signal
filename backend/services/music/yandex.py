"""Адаптер Яндекс Музыки на базе библиотеки yandex-music.

Форматы service_id:
    трек      "{track_id}:{album_id}" или "{track_id}"
    артист    "{artist_id}"
    плейлист  "{owner_uid}:{kind}"
    альбом    "{album_id}"
"""
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, ClassVar

from yandex_music import Client
from yandex_music.exceptions import (
    BadRequestError,
    NetworkError,
    NotFoundError,
    TimedOutError,
    UnauthorizedError,
    YandexMusicError,
)
from yandex_music.utils.request import Request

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

log = logging.getLogger(__name__)

_WEB_URL = "https://music.yandex.ru"
_ARTIST_PROFILE_CACHE_TTL = 1800.0
_ARTIST_PROFILE_CACHE: dict[str, tuple[float, ArtistProfileDTO]] = {}


@contextmanager
def _translate_errors() -> Iterator[None]:
    try:
        yield
    except UnauthorizedError as e:
        raise AdapterError(ErrorKind.AUTH_FAILED, str(e), 401) from e
    except TimedOutError as e:
        raise AdapterError(ErrorKind.TIMEOUT, str(e)) from e
    except NotFoundError as e:
        raise AdapterError(ErrorKind.UNAVAILABLE, str(e), 404) from e
    except BadRequestError as e:
        raise AdapterError(ErrorKind.UNKNOWN, str(e), 400) from e
    except NetworkError as e:
        raise AdapterError(ErrorKind.UNAVAILABLE, str(e)) from e
    except YandexMusicError as e:
        raise AdapterError(ErrorKind.UNKNOWN, str(e)) from e


def _cover_url(entity: Any, size: str = "1000x1000") -> str | None:
    uri = getattr(entity, "cover_uri", None)
    if not isinstance(uri, str):
        cover = getattr(entity, "cover", None)
        uri = getattr(cover, "uri", None) if cover else None
    if not isinstance(uri, str):
        og = getattr(entity, "og_image", None)
        uri = og if isinstance(og, str) else None
    if not uri or not isinstance(uri, str):
        return None
    uri = uri.replace("%%", size)
    return uri if uri.startswith("http") else f"https://{uri}"


def _results(block: Any) -> list[Any]:
    res = getattr(block, "results", None)
    return list(res) if isinstance(res, (list, tuple)) else []


def _direct_audio_url(track: Any) -> str | None:
    """Прямая ссылка на mp3 с максимальным битрейтом."""
    try:
        infos = track.get_download_info(get_direct_links=True)
    except Exception as e:  # noqa: BLE001
        log.warning("Не удалось получить прямую ссылку для трека %s: %s", getattr(track, "id", None), e)
        return None
    mp3 = [i for i in infos or [] if getattr(i, "codec", None) == "mp3" and getattr(i, "direct_link", None)]
    best = max(mp3, key=lambda i: getattr(i, "bitrate_in_kbps", 0) or 0, default=None)
    return str(best.direct_link) if best and getattr(best, "direct_link", None) else None


def _to_track(t: Any, direct_audio_url: str | None = None) -> TrackDTO | None:
    if t is None or getattr(t, "id", None) is None or not getattr(t, "title", None):
        return None

    track_id = str(t.id)
    albums = getattr(t, "albums", None) or []
    album = albums[0] if albums else None
    album_id = str(album.id) if album is not None and getattr(album, "id", None) is not None else None

    named = [a for a in (getattr(t, "artists", None) or []) if getattr(a, "name", None)]
    artists = tuple(str(a.name) for a in named)
    ids = tuple(str(a.id) for a in named if getattr(a, "id", None) is not None)
    artist_ids = ids if len(ids) == len(artists) else ()

    version = getattr(t, "version", None)
    title = f"{t.title} ({version})" if version else str(t.title)
    is_playable = bool(getattr(t, "available", False))

    playback = None
    if is_playable and album_id:
        playback = PlaybackDTO(kind=PlaybackKind.YANDEX_IFRAME, ref=f"{track_id}/{album_id}")

    dur = getattr(t, "duration_ms", None)
    duration_ms = int(dur) if isinstance(dur, (int, float)) else None

    album_title = str(album.title) if album is not None and getattr(album, "title", None) is not None else None

    return TrackDTO(
        service=Service.YANDEX,
        service_id=f"{track_id}:{album_id}" if album_id else track_id,
        title=title,
        artists=artists,
        is_playable=is_playable,
        artist_ids=artist_ids,
        duration_ms=duration_ms,
        album=album_title,
        playback=playback,
        direct_audio_url=direct_audio_url,
        external_url=f"{_WEB_URL}/album/{album_id}/track/{track_id}" if album_id else None,
        artwork_url=_cover_url(t),
        sources=("ЯМ",),
    )


def _to_artist(a: Any) -> ArtistDTO | None:
    if a is None or getattr(a, "id", None) is None or not getattr(a, "name", None):
        return None
    raw_genres = getattr(a, "genres", None) or ()
    genres = tuple(str(g) for g in raw_genres if isinstance(g, (str, int)))
    return ArtistDTO(
        service=Service.YANDEX,
        service_id=str(a.id),
        name=str(a.name),
        genres=genres,
        artwork_url=_cover_url(a),
        external_url=f"{_WEB_URL}/artist/{a.id}",
    )


def _to_album(alb: Any, tracks: tuple[TrackDTO, ...] | None = None) -> AlbumDTO | None:
    if alb is None or getattr(alb, "id", None) is None or not getattr(alb, "title", None):
        return None
    artists = getattr(alb, "artists", None) or []
    artist_name = str(artists[0].name) if artists and getattr(artists[0], "name", None) else None
    year_val = getattr(alb, "year", None)
    year = int(year_val) if isinstance(year_val, int) else None
    tc_val = getattr(alb, "track_count", None)
    track_count = int(tc_val) if isinstance(tc_val, int) else None

    return AlbumDTO(
        service=Service.YANDEX,
        service_id=str(alb.id),
        title=str(alb.title),
        subtitle=f"{artist_name} · альбом" if artist_name else "Альбом",
        artist=artist_name,
        year=year,
        tracks_count=track_count,
        artwork_url=_cover_url(alb),
        external_url=f"{_WEB_URL}/album/{alb.id}",
        tracks=tracks,
    )


def _to_playlist(p: Any, tracks: tuple[TrackDTO, ...] | None = None) -> PlaylistDTO | None:
    if p is None or getattr(p, "uid", None) is None or getattr(p, "kind", None) is None or not getattr(p, "title", None):
        return None
    owner = getattr(p, "owner", None)
    owner_login = getattr(owner, "login", None)
    owner_name = getattr(owner, "name", None) or owner_login
    tc_val = getattr(p, "track_count", None)
    track_count = int(tc_val) if isinstance(tc_val, int) else None
    desc = getattr(p, "description", None)

    return PlaylistDTO(
        service=Service.YANDEX,
        service_id=f"{p.uid}:{p.kind}",
        title=str(p.title),
        description=str(desc) if desc else None,
        owner_name=str(owner_name) if owner_name else None,
        tracks_count=track_count,
        artwork_url=_cover_url(p),
        external_url=(f"{_WEB_URL}/users/{owner_login}/playlists/{p.kind}" if owner_login else None),
        tracks=tracks,
    )


class YandexMusicAdapter(BaseMusicAdapter):
    service: ClassVar[Service] = Service.YANDEX
    official: ClassVar[bool] = False

    def __init__(self, token: str | None = None, *, request: Request | None = None) -> None:
        with _translate_errors():
            self._client = Client(token, request=request).init()

    def search(
        self,
        query: str,
        types: frozenset[SearchType] = frozenset({SearchType.TRACK}),
        limit: int = 10,
        offset: int = 0,
    ) -> SearchResultDTO:
        type_ = next(iter(types)).value if len(types) == 1 else "all"
        cur_offset = max(offset, 0)
        page_size = 20
        start_page = cur_offset // page_size
        in_page = cur_offset % page_size

        with _translate_errors():
            res = self._client.search(query, type_=type_, page=start_page)
            res_next = None
            if res is not None and in_page + limit > page_size:
                res_next = self._client.search(query, type_=type_, page=start_page + 1)

        def _collect(attr: str, conv) -> tuple[tuple[Any, ...], bool]:
            sec1 = getattr(res, attr, None) if res is not None else None
            items1 = _results(sec1)[in_page:]
            sec2 = getattr(res_next, attr, None) if res_next is not None else None
            items2 = _results(sec2) if sec2 is not None else []
            combined = (items1 + items2)[:limit]
            converted = tuple(d for x in combined if (d := conv(x)))
            total = getattr(sec1, "total", None)
            if isinstance(total, int):
                more = cur_offset + len(combined) < total
            else:
                more = len(_results(sec1)) >= page_size
            return converted, more

        tracks: tuple[TrackDTO, ...] = ()
        artists: tuple[ArtistDTO, ...] = ()
        albums: tuple[AlbumDTO, ...] = ()
        playlists: tuple[PlaylistDTO, ...] = ()
        has_more = False

        if res is not None:
            if SearchType.TRACK in types:
                tracks, m = _collect("tracks", _to_track)
                has_more = has_more or m
            if SearchType.ARTIST in types:
                artists, m = _collect("artists", _to_artist)
                has_more = has_more or m
            if SearchType.ALBUM in types:
                albums, m = _collect("albums", _to_album)
                has_more = has_more or m
            if SearchType.PLAYLIST in types:
                playlists, m = _collect("playlists", _to_playlist)
                has_more = has_more or m

        return SearchResultDTO(
            query=query,
            tracks=tracks,
            artists=artists,
            albums=albums,
            playlists=playlists,
            has_more=has_more,
        )

    def get_track(self, service_id: str) -> TrackDTO | None:
        actual_id = service_id.split(":")[0]
        with _translate_errors():
            try:
                found = self._client.tracks([actual_id])
            except (NotFoundError, BadRequestError):
                return None
        if not found:
            return None
        track = found[0]
        url = _direct_audio_url(track) if getattr(track, "available", False) else None
        return _to_track(track, direct_audio_url=url)

    def get_artist(self, service_id: str) -> ArtistDTO | None:
        with _translate_errors():
            try:
                found = self._client.artists([service_id])
            except (NotFoundError, BadRequestError):
                return None
        return _to_artist(found[0]) if found else None

    def get_artist_tracks(self, artist_id: str, limit: int = 100) -> list[TrackDTO]:
        page_size = min(100, max(1, limit))
        result: list[TrackDTO] = []
        page = 0
        with _translate_errors():
            while len(result) < limit:
                try:
                    res = self._client.artists_tracks(artist_id, page=page, page_size=page_size)
                except (NotFoundError, BadRequestError):
                    break
                items = list(getattr(res, "tracks", None) or [])
                result.extend(dt for t in items if (dt := _to_track(t)))
                total = getattr(getattr(res, "pager", None), "total", 0) or 0
                page += 1
                if not items or page * page_size >= total:
                    break
        return result[:limit]

    def get_artist_profile(self, service_id: str) -> ArtistProfileDTO | None:
        now = time.monotonic()
        cached = _ARTIST_PROFILE_CACHE.get(service_id)
        if cached and (now - cached[0]) < _ARTIST_PROFILE_CACHE_TTL:
            return cached[1]
        with _translate_errors():
            try:
                brief = self._client.artists_brief_info(service_id)
            except (NotFoundError, BadRequestError):
                return None
        if brief is None:
            return None
        artist_dto = _to_artist(getattr(brief, "artist", None))
        if artist_dto is None:
            return None

        raw_albums = list(getattr(brief, "albums", None) or [])
        seen_album_ids: set[str] = set()
        albums: list[AlbumDTO] = []
        for alb in raw_albums[:40]:
            if (dto := _to_album(alb)) and dto.service_id not in seen_album_ids:
                seen_album_ids.add(dto.service_id)
                albums.append(dto)

        raw_tracks = list(getattr(brief, "popular_tracks", None) or [])
        top_tracks = tuple(dt for t in raw_tracks[:15] if (dt := _to_track(t)))

        raw_similar = list(getattr(brief, "similar_artists", None) or [])
        related = tuple(da for a in raw_similar[:10] if (da := _to_artist(a)))

        raw_desc = getattr(getattr(brief, "artist", None), "description", None)
        desc = getattr(raw_desc, "text", None) if raw_desc is not None and not isinstance(raw_desc, str) else raw_desc

        profile = ArtistProfileDTO(
            artist=artist_dto,
            description=str(desc) if isinstance(desc, str) and desc.strip() else None,
            albums=tuple(albums),
            top_tracks=top_tracks,
            related_artists=related,
        )
        if len(_ARTIST_PROFILE_CACHE) >= 200:
            _ARTIST_PROFILE_CACHE.clear()
        _ARTIST_PROFILE_CACHE[service_id] = (now, profile)
        return profile

    def get_album(self, service_id: str) -> AlbumDTO | None:
        with _translate_errors():
            try:
                alb = self._client.albums_with_tracks(service_id)
            except (NotFoundError, BadRequestError):
                return None
        if alb is None:
            return None
        tracks: list[TrackDTO] = []
        volumes = getattr(alb, "volumes", None)
        if volumes is not None:
            for volume in volumes:
                if volume is not None:
                    for t in volume:
                        if dt := _to_track(t):
                            tracks.append(dt)
        return _to_album(alb, tracks=tuple(tracks) if tracks else None)

    def _resolve_tracks(self, items: list[Any]) -> list[Any]:
        """Догружает полные Track для TrackShort"""
        short = [t for t in items if not hasattr(t, "title")]
        if not short:
            return items
        ids = [f"{t.id}:{t.album_id}" if getattr(t, "album_id", None) else str(t.id) for t in short]
        fetched: dict[str, Any] = {}
        for i in range(0, len(ids), 100):
            for t in self._client.tracks(ids[i:i + 100]) or []:
                fetched[str(t.id)] = t
        return [t if hasattr(t, "title") else fetched.get(str(t.id)) for t in items]

    def get_playlist(self, service_id: str) -> PlaylistDTO | None:
        uid, _, kind = service_id.partition(":")
        if not uid or not kind:
            raise AdapterError(
                ErrorKind.UNKNOWN,
                f"Некорректный id плейлиста {service_id!r}, ожидается 'owner_uid:kind'",
            )

        with _translate_errors():
            try:
                playlist = self._client.users_playlists(kind, user_id=uid)
            except NotFoundError:
                return None
            if isinstance(playlist, list):
                playlist = playlist[0] if playlist else None
            if playlist is None:
                return None
            full_tracks = self._resolve_tracks(playlist.fetch_tracks() or [])

        tracks = tuple(d for t in full_tracks if (d := _to_track(t)))
        return _to_playlist(playlist, tracks=tracks)

    @classmethod
    def create_from_credentials(
        cls,
        token: str | None = None,
        extra_data: str | None = None,
    ) -> BaseMusicAdapter | None:
        if not token:
            return None
        try:
            return cls(token=token)
        except Exception as e:  # noqa: BLE001
            log.warning("Failed to initialize user Yandex adapter: %s", e)
            return None

    def get_user_playlists(
        self,
        account_id: str | None = None,
        limit: int = 50,
    ) -> list[PlaylistDTO]:
        with _translate_errors():
            pls = self._client.users_playlists_list() or []
            return [p_dto for p in pls if (p_dto := _to_playlist(p)) is not None][:limit]

    def get_user_favorites(
        self,
        account_id: str | None = None,
        limit: int = 50,
    ) -> list[TrackDTO]:
        with _translate_errors():
            likes = self._client.users_likes_tracks()
            if not likes:
                return []
            tracks = likes.fetch_tracks() or []
            return [t_dto for t in tracks if (t_dto := _to_track(t)) is not None][:limit]

    def sync_user_favorites(
        self,
        known_latest_added_at: str | None = None,
        known_total: int | None = None,
        max_items: int = 500,
        *,
        known_latest_track_id: str | None = None,
    ) -> FavoriteSyncResult:
        """Incrementally sync Yandex Music liked tracks with `TrackShort.timestamp`."""
        with _translate_errors():
            likes = self._client.users_likes_tracks()
            short_tracks = list(getattr(likes, "tracks", None) or []) if likes else []
            if not short_tracks:
                return FavoriteSyncResult([], None, None, 0, True)

            remote_total = len(short_tracks)

            def _short_info(short: Any) -> tuple[str | None, str | None]:
                raw_tid = getattr(short, "track_id", None) or getattr(short, "id", None)
                tid = str(raw_tid) if raw_tid else None
                raw_ts = getattr(short, "timestamp", None)
                ts = str(raw_ts).strip() if raw_ts else None
                return tid, ts

            first_tid, first_ts = _short_info(short_tracks[0])

            # Fast-path: top liked track, its timestamp, and total count unchanged
            if (
                known_latest_track_id
                and first_tid == known_latest_track_id
                and first_ts == known_latest_added_at
                and remote_total == known_total
            ):
                return FavoriteSyncResult([], first_tid, first_ts, remote_total, False)

            is_incremental = bool(
                known_latest_track_id and (known_total is None or remote_total >= known_total)
            )

            target_shorts: list[tuple[Any, str, str | None]] = []
            for short in short_tracks:
                tid, ts = _short_info(short)
                if not tid:
                    continue
                if is_incremental and known_latest_track_id and tid == known_latest_track_id:
                    break
                target_shorts.append((short, tid, ts))
                if len(target_shorts) >= max_items:
                    break

            ts_by_track_id: dict[str, str | None] = {}
            ts_by_base_id: dict[str, str | None] = {}
            for short, tid, ts in target_shorts:
                ts_by_track_id.setdefault(tid, ts)
                base_id = str(getattr(short, "id", "") or tid.split(":", 1)[0])
                if base_id:
                    ts_by_base_id.setdefault(base_id, ts)

            collected: list[tuple[TrackDTO, str | None]] = []
            batch_size = 100
            for start in range(0, len(target_shorts), batch_size):
                chunk_ids = [tid for _, tid, _ in target_shorts[start : start + batch_size]]
                full_tracks = self._client.tracks(chunk_ids) or []
                for raw_track in full_tracks:
                    dto = _to_track(raw_track)
                    if dto is None:
                        continue
                    added_at = ts_by_track_id.get(dto.service_id) or ts_by_base_id.get(
                        dto.service_id.split(":", 1)[0]
                    )
                    collected.append((dto, added_at))

            return FavoriteSyncResult(
                collected[:max_items],
                first_tid,
                first_ts,
                remote_total,
                not is_incremental,
            )

    def get_similar_tracks(
        self,
        service_id: str,
        limit: int = 20,
    ) -> list[TrackDTO]:
        actual_id = service_id.split(":")[0]
        if not actual_id or limit <= 0:
            return []
        try:
            with _translate_errors():
                res = self._client.tracks_similar(actual_id)
        except AdapterError as e:
            log.warning("Yandex tracks_similar failed for %s: %s", service_id, e)
            return []
        raw_tracks = getattr(res, "similar_tracks", None) or []
        return [t_dto for t in raw_tracks if (t_dto := _to_track(t)) is not None][:limit]

    def get_personal_recommendations(
        self,
        limit: int = 30,
    ) -> list[TrackDTO]:
        if limit <= 0 or not getattr(self._client, "token", None):
            return []
        try:
            with _translate_errors():
                station = self._client.rotor_station_tracks("user:onyourwave")
        except AdapterError as e:
            log.warning("Yandex rotor_station_tracks failed: %s", e)
            return []
        sequence = getattr(station, "sequence", None) or []
        out: list[TrackDTO] = []
        for item in sequence:
            raw_track = getattr(item, "track", None)
            if (t_dto := _to_track(raw_track)) is not None:
                out.append(t_dto)
                if len(out) >= limit:
                    break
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
        out: list[TrackDTO] = []
        seen_ids: set[str] = set()

        def _append(candidates: list[TrackDTO]) -> None:
            for t in candidates:
                if t.service_id in seen_ids:
                    continue
                seen_ids.add(t.service_id)
                out.append(t)
                if len(out) >= limit:
                    break

        if artist_id:
            try:
                with _translate_errors():
                    station = self._client.rotor_station_tracks(f"artist:{artist_id}")
                sequence = getattr(station, "sequence", None) or []
                station_tracks = [
                    t_dto
                    for item in sequence
                    if (t_dto := _to_track(getattr(item, "track", None))) is not None
                ]
                _append(station_tracks)
            except AdapterError as e:
                log.warning("Yandex artist radio rotor_station_tracks failed for %s: %s", artist_id, e)

        effective_seed = seed_track_id
        if len(out) < limit and not effective_seed and artist_id:
            profile = self.get_artist_profile(artist_id)
            if profile and profile.top_tracks:
                effective_seed = profile.top_tracks[0].service_id
                _append(list(profile.top_tracks))

        if len(out) < limit and effective_seed:
            _append(self.get_similar_tracks(effective_seed, limit=limit))

        return out[:limit]
