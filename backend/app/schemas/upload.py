from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class UserFileRead(BaseModel):
    id: int
    name: str
    artist: str
    type: str
    duration: int
    size: float
    audio_url: str
    cover_url: str | None = None
    is_edited: bool = False
    created_at: datetime


class TrackEditRequest(BaseModel):
    title: str | None = None
    name: str | None = None
    artist: str | None = None


class CoverUpdateRequest(BaseModel):
    cover: str | None = None
