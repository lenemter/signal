import zlib
from enum import Enum, StrEnum
from typing import Any, NamedTuple, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


def stable_numeric_id(key: str) -> int:
    """Return a deterministic positive integer ID for a string key across processes."""
    return zlib.crc32(key.encode("utf-8")) % 10_000_000 + 1


class PlaybackKind(str, Enum):
    YOUTUBE_IFRAME = "youtube_iframe"  # ref: videoId
    SPOTIFY_SDK = "spotify_sdk"        # ref: spotify:track:... or uri
    YANDEX_IFRAME = "yandex_iframe"    # ref: "{track_id}/{album_id}"
    DIRECT_URL = "direct_url"          # direct web url to mp3/audio


class Service(StrEnum):
    YOUTUBE = "youtube"
    SOUNDCLOUD = "soundcloud"
    SPOTIFY = "spotify"
    YANDEX = "yandex"
    VK = "vk"
    LOCAL = "local"


SERVICE_CODE_MAP: dict[Service, str] = {
    Service.YANDEX: "ЯМ",
    Service.SPOTIFY: "SP",
    Service.SOUNDCLOUD: "SC",
    Service.YOUTUBE: "YT",
    Service.VK: "VK",
    Service.LOCAL: "ФАЙЛ",
}

SERVICE_NAME_MAP: dict[Service, str] = {
    Service.YANDEX: "Яндекс Музыка",
    Service.SPOTIFY: "Spotify",
    Service.SOUNDCLOUD: "SoundCloud",
    Service.YOUTUBE: "YouTube",
    Service.VK: "VK Музыка",
    Service.LOCAL: "Локальные файлы",
}


class PlaybackDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: PlaybackKind
    ref: str


class TrackDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    service: Service
    service_id: str
    title: str
    artists: tuple[str, ...]
    is_playable: bool = True

    artist_ids: tuple[str, ...] = ()
    duration_ms: int | None = Field(default=None, ge=0)
    album: str | None = None
    isrc: str | None = None

    playback: PlaybackDTO | None = None
    direct_audio_url: str | None = None
    external_url: str | None = None
    artwork_url: str | None = None

    sources: tuple[str, ...] = ()
    source_keys: tuple[str, ...] = ()
    edited: bool = False
    liked: bool = False

    @model_validator(mode="after")
    def _artist_ids_match_artists(self) -> Self:
        if self.artist_ids and len(self.artist_ids) != len(self.artists):
            raise ValueError("artist_ids and artists must have the same length")
        return self

    @property
    def artist_display(self) -> str:
        return ", ".join(self.artists) if self.artists else "Неизвестный исполнитель"

    @property
    def duration_seconds(self) -> int:
        if self.duration_ms:
            return max(1, self.duration_ms // 1000)
        return 0

    @property
    def track_key(self) -> str:
        return f"{self.service.value}:{self.service_id}"

    def to_frontend_dict(self, numeric_id: int | None = None) -> dict[str, Any]:
        """Maps TrackDTO to the exact schema frontend expects in `Track`."""
        source_code = SERVICE_CODE_MAP.get(self.service, str(self.service.value).upper()[:2])
        all_sources = list(self.sources) if self.sources else [source_code]

        stable_id = numeric_id if numeric_id is not None else stable_numeric_id(self.track_key)

        return {
            "id": stable_id,
            "track_key": self.track_key,
            "service": self.service.value,
            "service_id": self.service_id,
            "title": self.title,
            "artist": self.artist_display,
            "artists": list(self.artists),
            "artist_ids": list(self.artist_ids),
            "album": self.album,
            "cover": str(self.artwork_url) if self.artwork_url else "",
            "artwork_url": str(self.artwork_url) if self.artwork_url else None,
            "duration": self.duration_seconds,
            "duration_ms": self.duration_ms,
            "sources": all_sources,
            "source_keys": list(self.source_keys) if self.source_keys and len(self.source_keys) == len(all_sources) else ([self.track_key] if len(all_sources) == 1 else []),
            "source": source_code,
            "is_playable": self.is_playable,
            "edited": self.edited,
            "liked": self.liked,
            "playback": self.playback.model_dump() if self.playback else None,
            "direct_audio_url": str(self.direct_audio_url) if self.direct_audio_url else None,
            "stream_url": f"/api/music/tracks/{self.service.value}/{self.service_id}/stream",
            "external_url": str(self.external_url) if self.external_url else None,
        }


class ArtistDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    service: Service
    service_id: str
    name: str

    genres: tuple[str, ...] = ()
    artwork_url: str | None = None
    external_url: str | None = None

    sources: tuple[str, ...] = ()
    source_keys: tuple[str, ...] = ()

    @property
    def artist_key(self) -> str:
        return f"{self.service}:{self.service_id}"


class ArtistProfileDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    artist: ArtistDTO
    description: str | None = None
    albums: tuple[AlbumDTO, ...] = ()
    top_tracks: tuple[TrackDTO, ...] = ()
    related_artists: tuple[ArtistDTO, ...] = ()


class AlbumDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    service: Service
    service_id: str
    title: str
    subtitle: str | None = None
    artist: str | None = None
    year: int | None = None
    tracks_count: int | None = None
    artwork_url: str | None = None
    external_url: str | None = None
    tracks: tuple[TrackDTO, ...] | None = None

    def to_frontend_dict(self, numeric_id: int | None = None) -> dict[str, Any]:
        album_key = f"{self.service.value}:{self.service_id}"
        stable_id = numeric_id if numeric_id is not None else stable_numeric_id(album_key)
        sub = self.subtitle or (f"{self.artist} · альбом" if self.artist else "Альбом")
        tracks_data = [t.to_frontend_dict() for t in self.tracks] if self.tracks else None
        return {
            "id": stable_id,
            "service": self.service.value,
            "service_id": self.service_id,
            "title": self.title,
            "subtitle": sub,
            "artist": self.artist,
            "year": self.year,
            "cover": str(self.artwork_url) if self.artwork_url else "",
            "artwork_url": str(self.artwork_url) if self.artwork_url else None,
            "external_url": str(self.external_url) if self.external_url else None,
            "tracks_count": self.tracks_count or (len(self.tracks) if self.tracks else 0),
            "tracks": tracks_data,
        }


class PlaylistDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    service: Service
    service_id: str
    title: str

    description: str | None = None
    owner_name: str | None = None
    tracks_count: int | None = None
    artwork_url: str | None = None
    external_url: str | None = None

    tracks: tuple[TrackDTO, ...] | None = None

    def to_frontend_dict(self, numeric_id: int | None = None) -> dict[str, Any]:
        playlist_key = f"{self.service.value}:{self.service_id}"
        stable_id = numeric_id if numeric_id is not None else stable_numeric_id(playlist_key)
        tracks_data = [t.to_frontend_dict() for t in self.tracks] if self.tracks else None
        return {
            "id": stable_id,
            "service": self.service.value,
            "service_id": self.service_id,
            "name": self.title,
            "title": self.title,
            "cover": str(self.artwork_url) if self.artwork_url else "",
            "artwork_url": str(self.artwork_url) if self.artwork_url else None,
            "description": self.description,
            "owner_name": self.owner_name,
            "tracks_count": self.tracks_count or (len(self.tracks) if self.tracks else 0),
            "external_url": str(self.external_url) if self.external_url else None,
            "tracks": tracks_data,
        }


class ErrorKind(str, Enum):
    TIMEOUT = "timeout"
    RATE_LIMIT = "rate_limit"
    QUOTA_EXCEEDED = "quota_exceeded"
    AUTH_FAILED = "auth_failed"
    NOT_SUPPORTED = "not_supported"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"


class ServiceErrorDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    service: Service
    kind: ErrorKind
    message: str
    status_code: int | None = None


class SearchType(str, Enum):
    TRACK = "track"
    ARTIST = "artist"
    ALBUM = "album"
    PLAYLIST = "playlist"


class SearchResultDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    query: str
    tracks: tuple[TrackDTO, ...] = ()
    artists: tuple[ArtistDTO, ...] = ()
    albums: tuple[AlbumDTO, ...] = ()
    playlists: tuple[PlaylistDTO, ...] = ()
    errors: tuple[ServiceErrorDTO, ...] = ()
    has_more: bool = False


class FavoriteSyncResult(NamedTuple):
    items: list[tuple[TrackDTO, str | None]]
    latest_track_id: str | None
    latest_added_at: str | None
    remote_total: int | None
    is_full_sync: bool
