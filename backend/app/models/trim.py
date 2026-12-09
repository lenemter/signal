from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Column, DateTime, UniqueConstraint, func
from sqlmodel import Field, SQLModel

from app.models.common import service_column
from services.music.dto import Service


class UserTrackTrim(SQLModel, table=True):
    __tablename__ = "user_track_trims"
    __table_args__ = (
        UniqueConstraint("user_id", "service", "service_id", name="uq_user_track_trim"),
    )

    id: int | None = Field(default=None, primary_key=True, index=True)
    user_id: int = Field(foreign_key="users.id", index=True, nullable=False)
    service: Service = Field(sa_column=service_column())
    service_id: str = Field(max_length=255, index=True, nullable=False)
    start_seconds: float = Field(nullable=False)
    end_seconds: float = Field(nullable=False)
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), server_default=func.now(), nullable=False),
    )
