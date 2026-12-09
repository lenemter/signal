from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from app.schemas.music import TrackRead
from services.music.dto import Service


class FeedbackAction(StrEnum):
    PLAY_START = "play_start"
    PLAY_COMPLETE = "play_complete"
    SKIP = "skip"
    DISLIKE = "dislike"
    UNDISLIKE = "undislike"


class RecommendationFeedbackRequest(BaseModel):
    service: Service
    service_id: str = Field(min_length=1, max_length=255)
    action: FeedbackAction
    listened_ms: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=0, ge=0)
    title: str | None = None
    artist: str | None = None


class RecommendationFeedbackResponse(BaseModel):
    service: str
    service_id: str
    play_count: int
    complete_count: int
    skip_count: int
    disliked: bool


class WaveResponse(BaseModel):
    seed: str
    tracks: list[TrackRead]
    cached: bool = False


class WaveNextResponse(BaseModel):
    tracks: list[TrackRead]
