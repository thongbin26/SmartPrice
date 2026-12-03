"""Starter Pydantic request contract. Coordinate changes with TV1 and TV4."""
from datetime import date
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from smartprice.config import FEATURES

class PredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)
    brand: str = Field(min_length=1)
    retailer: str = Field(min_length=1)
    collected_at: date
    chipset: str | None = None
    ram_gb: float | None = Field(None, gt=0)
    storage_gb: float | None = Field(None, gt=0)
    screen_size: float | None = Field(None, gt=0)
    screen_type: str | None = None
    resolution_width: float | None = Field(None, gt=0)
    resolution_height: float | None = Field(None, gt=0)
    refresh_rate: float | None = Field(None, gt=0)
    rear_camera_mp: float | None = Field(None, gt=0)
    front_camera_mp: float | None = Field(None, gt=0)
    battery_mah: float | None = Field(None, gt=0)
    charging_watt: float | None = Field(None, gt=0)
    has_5g: Literal[0, 1] | None = None
    has_ois: Literal[0, 1] | None = None
    is_foldable: Literal[0, 1] | None = None
    os: str | None = None
    release_year: int | None = Field(None, ge=1990)

    @model_validator(mode="after")
    def validate_business_features(self):
        if self.release_year is not None and self.release_year > self.collected_at.year:
            raise ValueError("release_year cannot be after collected_at")
        if sum(getattr(self, k) not in (None, "") for k in FEATURES) < 5:
            raise ValueError("At least 5 observed business features are required")
        return self
