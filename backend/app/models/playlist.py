from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, UniqueConstraint, func
from sqlmodel import Field, SQLModel

from app.models.common import service_column
from services.music.dto import Service


class UserPlaylist(SQLModel, table=True):
    __tablename__ = "user_playlists"
    __table_args__ = (
        UniqueConstraint("user_id", "normalized_name", name="uq_user_playlist_name"),
    )

    id: int | None = Field(default=None, primary_key=True, index=True)
    user_id: int = Field(foreign_key="users.id", index=True, nullable=False)
    name: str = Field(max_length=255, nullable=False)
    normalized_name: str = Field(max_length=255, index=True, nullable=False)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), server_default=func.now(), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False),
    )


class UserPlaylistTrack(SQLModel, table=True):
    __tablename__ = "user_playlist_tracks"
    __table_args__ = (
        UniqueConstraint("playlist_id", "service", "service_id", name="uq_user_playlist_tracks_item"),
    )

    id: int | None = Field(default=None, primary_key=True, index=True)
    playlist_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("user_playlists.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        )
    )
    position: int = Field(default=0, nullable=False)
    service: Service = Field(sa_column=service_column())
    service_id: str = Field(max_length=255, index=True, nullable=False)
    title: str = Field(default="", max_length=255, nullable=False)
    artist: str = Field(default="", max_length=255, nullable=False)
    cover: str | None = Field(default=None, max_length=1000)
    duration: int = Field(default=0, nullable=False)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), server_default=func.now(), nullable=False),
    )


class HiddenServicePlaylist(SQLModel, table=True):
    __tablename__ = "hidden_service_playlists"
    __table_args__ = (
        UniqueConstraint("user_id", "service", "service_id", name="uq_hidden_service_playlist"),
    )

    id: int | None = Field(default=None, primary_key=True, index=True)
    user_id: int = Field(foreign_key="users.id", index=True, nullable=False)
    service: Service = Field(sa_column=service_column())
    service_id: str = Field(max_length=255, index=True, nullable=False)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), server_default=func.now(), nullable=False),
    )


class UserSavedAlbum(SQLModel, table=True):
    __tablename__ = "user_saved_albums"
    __table_args__ = (
        UniqueConstraint("user_id", "service", "service_id", name="uq_user_saved_album"),
    )

    id: int | None = Field(default=None, primary_key=True, index=True)
    user_id: int = Field(foreign_key="users.id", index=True, nullable=False)
    service: Service = Field(sa_column=service_column())
    service_id: str = Field(max_length=255, index=True, nullable=False)
    title: str = Field(max_length=255, nullable=False)
    subtitle: str = Field(default="Альбом", max_length=255, nullable=False)
    artist: str | None = Field(default=None, max_length=255)
    year: int | None = Field(default=None)
    cover: str | None = Field(default=None, max_length=1000)
    tracks_count: int = Field(default=0, nullable=False)
    external_url: str | None = Field(default=None, max_length=1000)
    from_service: bool = Field(default=False, nullable=False)
    removed: bool = Field(default=False, nullable=False)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), server_default=func.now(), nullable=False),
    )


class UserServiceAlbumSync(SQLModel, table=True):
    __tablename__ = "user_service_album_syncs"
    __table_args__ = (
        UniqueConstraint("user_id", "service", name="uq_user_service_album_sync"),
    )

    id: int | None = Field(default=None, primary_key=True, index=True)
    user_id: int = Field(foreign_key="users.id", index=True, nullable=False)
    service: Service = Field(sa_column=service_column())
    synced_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), server_default=func.now(), nullable=False),
    )


class UserServicePlaylist(SQLModel, table=True):
    __tablename__ = "user_service_playlists"
    __table_args__ = (
        UniqueConstraint("user_id", "service", "service_id", name="uq_user_service_playlist"),
    )

    id: int | None = Field(default=None, primary_key=True, index=True)
    user_id: int = Field(foreign_key="users.id", index=True, nullable=False)
    service: Service = Field(sa_column=service_column())
    service_id: str = Field(max_length=255, index=True, nullable=False)
    title: str = Field(max_length=255, nullable=False)
    cover: str | None = Field(default=None, max_length=1000)
    description: str | None = Field(default=None, max_length=1000)
    owner_name: str | None = Field(default=None, max_length=255)
    tracks_count: int | None = Field(default=None)
    external_url: str | None = Field(default=None, max_length=1000)
    position: int = Field(default=0, nullable=False)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), server_default=func.now(), nullable=False),
    )


class UserServicePlaylistSync(SQLModel, table=True):
    __tablename__ = "user_service_playlist_syncs"
    __table_args__ = (
        UniqueConstraint("user_id", "service", name="uq_user_service_playlist_sync"),
    )

    id: int | None = Field(default=None, primary_key=True, index=True)
    user_id: int = Field(foreign_key="users.id", index=True, nullable=False)
    service: Service = Field(sa_column=service_column())
    synced_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), server_default=func.now(), nullable=False),
    )
