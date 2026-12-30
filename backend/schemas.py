"""Starter Pydantic request contract. Coordinate changes with TV1 and TV4."""
from datetime import date
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError
from smartprice.config import FEATURES

MIN_BUSINESS_FEATURES = 5

class PredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)
    brand: str = Field(min_length=1)
    retailer: str = Field(min_length=1)
    collected_at: date
    chipset: str | None = None
    ram_gb: float | None = Field(None, gt=0, le=64)
    storage_gb: float = Field(gt=0, le=8192)
    screen_size: float | None = Field(None, ge=3, le=15)
    screen_type: str | None = None
    resolution_width: float | None = Field(None, gt=0, le=10000)
    resolution_height: float | None = Field(None, gt=0, le=10000)
    refresh_rate: float | None = Field(None, gt=0, le=500)
    rear_camera_mp: float | None = Field(None, gt=0, le=500)
    front_camera_mp: float | None = Field(None, gt=0, le=200)
    battery_mah: float | None = Field(None, gt=0, le=30000)
    charging_watt: float | None = Field(None, gt=0, le=500)
    has_5g: Literal[0, 1] | None = None
    has_ois: Literal[0, 1] | None = None
    is_foldable: Literal[0, 1] | None = None
    os: str | None = None
    release_year: int | None = Field(None, ge=1990)

    @model_validator(mode="after")
    def validate_business_features(self):
        if self.release_year is not None and self.release_year > self.collected_at.year:
            raise PydanticCustomError("release_year_after_collected_at", "release_year cannot be after collected_at")
        if sum(getattr(self, k) not in (None, "") for k in FEATURES) < MIN_BUSINESS_FEATURES:
            raise PydanticCustomError("too_few_features", "At least 5 observed business features are required")
        return self
