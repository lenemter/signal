from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Column, DateTime, Index, UniqueConstraint, func
from sqlmodel import Field, SQLModel

from app.models.common import service_column, user_id_column
from services.music.dto import Service


class UserListeningHistory(SQLModel, table=True):
    __tablename__ = "user_listening_history"
    __table_args__ = (
        UniqueConstraint("user_id", "service", "service_id", name="uq_user_listening_history_track"),
        Index("ix_user_listening_history_user_played_at", "user_id", "played_at"),
    )

    id: int | None = Field(default=None, primary_key=True, index=True)
    user_id: int = Field(sa_column=user_id_column())
    service: Service = Field(sa_column=service_column())
    service_id: str = Field(max_length=255, index=True, nullable=False)
    title: str = Field(default="", max_length=255, nullable=False)
    artist: str = Field(default="", max_length=255, nullable=False)
    cover: str | None = Field(default=None, max_length=1000)
    duration: int = Field(default=0, nullable=False)
    played_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), server_default=func.now(), index=True, nullable=False),
    )


class UserPlaylistHistory(SQLModel, table=True):
    __tablename__ = "user_playlist_history"
    __table_args__ = (
        UniqueConstraint("user_id", "playlist_key", name="uq_user_playlist_history_key"),
        Index("ix_user_playlist_history_user_played_at", "user_id", "played_at"),
    )

    id: int | None = Field(default=None, primary_key=True, index=True)
    user_id: int = Field(sa_column=user_id_column())
    playlist_key: str = Field(max_length=255, index=True, nullable=False)
    played_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), server_default=func.now(), index=True, nullable=False),
    )
