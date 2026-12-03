from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CHAR, CheckConstraint, Date, ForeignKey, Index, Numeric, String, UniqueConstraint, Uuid, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import AdPlatform, CampaignChannel, CampaignStatus, db_enum
from app.models.mixins import TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.business import Business
    from app.models.metric import CampaignDailyMetric
    from app.models.recommendation import Recommendation


class Campaign(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "campaigns"

    created_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    platform: Mapped[AdPlatform] = mapped_column(
        db_enum(AdPlatform, "ad_platform"), default=AdPlatform.MANUAL, nullable=False
    )
    external_id: Mapped[str | None] = mapped_column(String(128))  # id in Google Ads / Meta etc.
    channel: Mapped[CampaignChannel] = mapped_column(db_enum(CampaignChannel, "campaign_channel"), nullable=False)
    status: Mapped[CampaignStatus] = mapped_column(
        db_enum(CampaignStatus, "campaign_status"), default=CampaignStatus.DRAFT, nullable=False
    )
    objective: Mapped[str | None] = mapped_column(String(64))
    budget: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), server_default=text("0"))
    currency: Mapped[str] = mapped_column(CHAR(3), default="USD", server_default=text("'USD'"))
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)

    business: Mapped[Business] = relationship(back_populates="campaigns")
    metrics: Mapped[list[CampaignDailyMetric]] = relationship(
        back_populates="campaign",
        foreign_keys="CampaignDailyMetric.campaign_id",
        passive_deletes=True,
        order_by="CampaignDailyMetric.metric_date",
    )
    recommendations: Mapped[list[Recommendation]] = relationship(
        back_populates="campaign", foreign_keys="Recommendation.campaign_id", passive_deletes=True
    )

    __table_args__ = (
        # Target for composite FKs from child tables: guarantees a child row's
        # business_id always matches its campaign's business_id (tenant integrity).
        UniqueConstraint("id", "business_id", name="uq_campaigns_id_business"),
        UniqueConstraint("business_id", "platform", "external_id", name="uq_campaigns_business_platform_external"),
        CheckConstraint("budget >= 0", name="budget_nonneg"),
        CheckConstraint("end_date IS NULL OR start_date IS NULL OR end_date >= start_date", name="date_order"),
        Index("ix_campaigns_business_status", "business_id", "status"),
        Index("ix_campaigns_business_channel", "business_id", "channel"),
    )
