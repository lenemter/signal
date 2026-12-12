from datetime import datetime

from pydantic import field_validator
from sqlmodel import Field

from app.models.user import UserBase


class UserCreate(UserBase):
    password: str = Field(
        min_length=8,
        max_length=72,
        description="Password must be between 8 and 72 bytes long",
    )

    @field_validator("password")
    @classmethod
    def _validate_password_byte_length(cls, v: str) -> str:
        if len(v.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 bytes long")
        return v


class UserRead(UserBase):
    id: int
    is_active: bool
    created_at: datetime
