from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Column, DateTime, Text, UniqueConstraint, func
from sqlmodel import Field, SQLModel

from app.models.common import service_column
from services.music.dto import Service


class UserTrackSignal(SQLModel, table=True):
    """Aggregated implicit and explicit user feedback per track."""

    __tablename__ = "user_track_signals"
    __table_args__ = (
        UniqueConstraint("user_id", "service", "service_id", name="uq_user_track_signals_track"),
    )

    id: int | None = Field(default=None, primary_key=True, index=True)
    user_id: int = Field(foreign_key="users.id", index=True, nullable=False)
    service: Service = Field(sa_column=service_column())
    service_id: str = Field(max_length=255, index=True, nullable=False)
    title: str = Field(default="", max_length=255, nullable=False)
    artist: str = Field(default="", max_length=255, nullable=False)

    play_count: int = Field(default=0, nullable=False)
    complete_count: int = Field(default=0, nullable=False)
    skip_count: int = Field(default=0, nullable=False)
    last_listened_ms: int = Field(default=0, nullable=False)
    last_duration_ms: int = Field(default=0, nullable=False)
    disliked: bool = Field(default=False, index=True, nullable=False)

    last_event_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), server_default=func.now(), index=True, nullable=False),
    )


class UserWaveCache(SQLModel, table=True):
    """Cached daily wave tracklist for a user."""

    __tablename__ = "user_wave_cache"
    __table_args__ = (
        UniqueConstraint("user_id", name="uq_user_wave_cache_user"),
    )

    id: int | None = Field(default=None, primary_key=True, index=True)
    user_id: int = Field(foreign_key="users.id", index=True, nullable=False)
    wave_date: str = Field(max_length=16, nullable=False)
    seed: str = Field(max_length=64, nullable=False)
    tracks_json: str = Field(sa_column=Column(Text, nullable=False))
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False),
    )
