from __future__ import annotations

from datetime import date
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class MarketingRecord(BaseModel):
    """One campaign/day observation. Counts and monetary values must be non-negative."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    date: date
    campaign: str = Field(min_length=1, max_length=200)
    spend: float = Field(ge=0, allow_inf_nan=False)
    impressions: int = Field(ge=0)
    clicks: int = Field(ge=0)
    conversions: int = Field(ge=0)
    revenue: float = Field(default=0, ge=0, allow_inf_nan=False)
    budget: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    platform: str | None = Field(default=None, max_length=80)

    @model_validator(mode="after")
    def counts_are_consistent(self):
        if self.clicks > self.impressions:
            raise ValueError("clicks cannot exceed impressions")
        if self.conversions > self.clicks:
            raise ValueError("conversions cannot exceed clicks")
        return self


class ScenarioRequest(BaseModel):
    dataset_id: str | None = Field(default=None, min_length=1, max_length=64)
    records: list[MarketingRecord] | None = None
    total_budget: float = Field(gt=0, allow_inf_nan=False)
    strategy: Literal["performance", "equal", "preserve"] = "performance"
    max_change_pct: float = Field(default=30, ge=0, le=100, description="Maximum increase/decrease from each campaign's observed spend, in percent")

    @model_validator(mode="after")
    def require_source(self):
        if self.dataset_id:
            return self
        if not self.records:
            raise ValueError("Provide either dataset_id or a non-empty records list.")
        return self


class AnalyticsRequest(BaseModel):
    dataset_id: str | None = Field(default=None, min_length=1, max_length=64)
    records: list[MarketingRecord] | None = None

    @model_validator(mode="after")
    def require_source(self):
        if self.dataset_id:
            return self
        if not self.records:
            raise ValueError("Provide either dataset_id or a non-empty records list.")
        return self
