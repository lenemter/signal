from datetime import UTC, datetime

from sqlalchemy import Column, DateTime, Index, UniqueConstraint, func
from sqlmodel import Field, SQLModel

from app.models.common import service_column, user_id_column
from services.music.dto import Service


class UserLike(SQLModel, table=True):
    __tablename__ = "user_likes"
    __table_args__ = (
        UniqueConstraint("user_id", "service", "service_id", name="uq_user_likes_track"),
        Index("ix_user_likes_user_created_at", "user_id", "created_at"),
    )

    id: int | None = Field(default=None, primary_key=True, index=True)
    user_id: int = Field(sa_column=user_id_column())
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


class UserServiceFavorite(SQLModel, table=True):
    __tablename__ = "user_service_favorites"
    __table_args__ = (
        UniqueConstraint("user_id", "service", "service_id", name="uq_user_service_favorites_track"),
    )

    id: int | None = Field(default=None, primary_key=True, index=True)
    user_id: int = Field(sa_column=user_id_column())
    service: Service = Field(sa_column=service_column())
    service_id: str = Field(max_length=255, index=True, nullable=False)
    title: str = Field(default="", max_length=255, nullable=False)
    artist: str = Field(default="", max_length=255, nullable=False)
    cover: str | None = Field(default=None, max_length=1000)
    duration: int = Field(default=0, nullable=False)
    added_at: str | None = Field(default=None, max_length=64)
    position: int = Field(default=0, nullable=False)
    unliked: bool = Field(default=False, nullable=False)


class UserServiceFavoriteSync(SQLModel, table=True):
    __tablename__ = "user_service_favorite_syncs"
    __table_args__ = (
        UniqueConstraint("user_id", "service", name="uq_user_service_favorite_sync"),
    )

    id: int | None = Field(default=None, primary_key=True, index=True)
    user_id: int = Field(sa_column=user_id_column())
    service: Service = Field(sa_column=service_column())
    latest_track_id: str | None = Field(default=None, max_length=255)
    latest_added_at: str | None = Field(default=None, max_length=64)
    remote_total: int | None = Field(default=None)
    synced_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), server_default=func.now(), nullable=False),
    )
