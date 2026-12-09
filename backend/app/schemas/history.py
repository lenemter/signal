from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class PlaylistPlayRequest(BaseModel):
    playlist_id: str = Field(..., min_length=1, max_length=255)


class PlaylistPlayRead(BaseModel):
    playlist_id: str
    played_at: datetime
