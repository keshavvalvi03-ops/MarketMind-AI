import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import AdPlatform, CampaignChannel, CampaignStatus


class CampaignBase(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    channel: CampaignChannel
    status: CampaignStatus = CampaignStatus.DRAFT
    platform: AdPlatform = AdPlatform.MANUAL
    external_id: str | None = Field(default=None, max_length=128)
    objective: str | None = Field(default=None, max_length=64)
    budget: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def check_dates(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


class CampaignCreate(CampaignBase):
    """Note: no business_id field. The tenant comes from the request context."""


class CampaignRead(CampaignBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    business_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
