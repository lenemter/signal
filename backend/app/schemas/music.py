from __future__ import annotations

from pydantic import BaseModel, Field


class PlaybackInfo(BaseModel):
    kind: str
    ref: str
    direct_audio_url: str | None = None


class TrackRead(BaseModel):
    id: int
    track_key: str
    service: str
    service_id: str
    title: str
    artist: str
    artists: list[str] = []
    artist_ids: list[str] = []
    album: str | None = None
    cover: str = ""
    artwork_url: str | None = None
    duration: int = 0
    duration_ms: int | None = None
    sources: list[str] = []
    source_keys: list[str] = []
    source: str
    is_playable: bool = True
    edited: bool = False
    liked: bool = False
    playback: PlaybackInfo | None = None
    direct_audio_url: str | None = None
    stream_url: str | None = None
    external_url: str | None = None


class LikeRequest(BaseModel):
    title: str | None = None
    artist: str | None = None
    cover: str | None = None
    duration: int | None = None


class LikeResponse(TrackRead):
    synced: bool = True


class AlbumRead(BaseModel):
    id: int
    service: str
    service_id: str
    title: str
    subtitle: str
    artist: str | None = None
    year: int | None = None
    cover: str = ""
    artwork_url: str | None = None
    external_url: str | None = None
    tracks_count: int | None = None
    tracks: list[TrackRead] | None = None


class SaveAlbumRequest(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    subtitle: str | None = Field(default=None, max_length=255)
    artist: str | None = Field(default=None, max_length=255)
    year: int | None = None
    cover: str | None = Field(default=None, max_length=1000)
    tracks_count: int | None = Field(default=None, ge=0)
    external_url: str | None = Field(default=None, max_length=1000)


class ArtistRead(BaseModel):
    service: str
    service_id: str
    name: str
    genres: list[str] = []
    cover: str | None = None
    artwork_url: str | None = None
    external_url: str | None = None
    sources: list[str] = []
    source_keys: list[str] = []


class ArtistSourceRead(BaseModel):
    service: str
    service_id: str
    name: str
    cover: str | None = None
    external_url: str | None = None


class ArtistAlbumSourceRead(BaseModel):
    service: str
    service_id: str
    external_url: str | None = None


class ArtistAlbumRead(AlbumRead):
    sources: list[ArtistAlbumSourceRead] = []


class ArtistProfileRead(BaseModel):
    name: str
    service: str
    service_id: str
    genres: list[str] = []
    cover: str | None = None
    artwork_url: str | None = None
    external_url: str | None = None
    description: str | None = None
    sources: list[ArtistSourceRead] = []
    albums: list[ArtistAlbumRead] = []
    top_tracks: list[TrackRead] = []
    related_artists: list[ArtistRead] = []
    errors: list[ServiceErrorRead] = []


class ArtistRadioResponse(BaseModel):
    tracks: list[TrackRead] = []
    errors: list[ServiceErrorRead] = []


TrackRadioResponse = ArtistRadioResponse


class PlaylistRead(BaseModel):
    id: int
    service: str
    service_id: str
    name: str
    title: str
    cover: str = ""
    artwork_url: str | None = None
    description: str | None = None
    owner_name: str | None = None
    tracks_count: int | None = None
    external_url: str | None = None
    hidden: bool = False
    tracks: list[TrackRead] | None = None


class ServiceErrorRead(BaseModel):
    service: str
    kind: str
    message: str
    status_code: int | None = None


class MusicSearchResponse(BaseModel):
    query: str
    tracks: list[TrackRead] = []
    albums: list[AlbumRead] = []
    artists: list[ArtistRead] = []
    playlists: list[PlaylistRead] = []
    errors: list[ServiceErrorRead] = []
    has_more: bool = False


class MyPlaylistsResponse(BaseModel):
    items: list[PlaylistRead] = []
    errors: list[ServiceErrorRead] = []


class MyFavoritesResponse(BaseModel):
    items: list[TrackRead] = []
    errors: list[ServiceErrorRead] = []
