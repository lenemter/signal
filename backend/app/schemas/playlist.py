from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ServiceId, ServiceName


class TrackRef(BaseModel):
    service: ServiceName
    service_id: ServiceId
    title: str | None = Field(default=None, max_length=255)
    artist: str | None = Field(default=None, max_length=255)
    cover: str | None = Field(default=None, max_length=1000)
    duration: int | None = Field(default=None, ge=0)


class PlaylistCreateRequest(BaseModel):
    name: str = Field(max_length=255)
    tracks: list[TrackRef] = Field(default_factory=list, max_length=500)


class PlaylistUpdateRequest(BaseModel):
    name: str = Field(max_length=255)


class UserPlaylistRead(BaseModel):
    id: int
    name: str
    tracks_count: int = 0
    duration: int = 0
    covers: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
