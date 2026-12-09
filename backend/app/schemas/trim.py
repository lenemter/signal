from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, model_validator


class TrackTrimRequest(BaseModel):
    start: float = Field(..., ge=0, allow_inf_nan=False)
    end: float = Field(..., gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_range(self) -> TrackTrimRequest:
        if self.end <= self.start:
            raise ValueError("end must be greater than start")
        return self


class TrackTrimRead(BaseModel):
    track_key: str
    service: str
    service_id: str
    start: float
    end: float
    updated_at: datetime
