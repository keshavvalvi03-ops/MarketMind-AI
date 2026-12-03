from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger, CheckConstraint, Computed, Date, DateTime, ForeignKeyConstraint, Identity, Index,
    Numeric, String, UniqueConstraint, Uuid, func, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import TenantMixin

if TYPE_CHECKING:
    from app.models.campaign import Campaign


class CampaignDailyMetric(TenantMixin, Base):
    """One row per campaign per day. High volume -> BIGINT identity key.

    Raw facts are stored; ratios are GENERATED columns so they can never drift
    from the facts. NULL means "undefined" (e.g. CPA with zero conversions).
    At scale, range-partition this table by metric_date (monthly).
    """

    __tablename__ = "campaign_daily_metrics"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    campaign_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    metric_date: Mapped[date] = mapped_column(Date, nullable=False)

    # --- raw facts ---
    spend: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), server_default=text("0"))
    impressions: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    clicks: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    conversions: Mapped[Decimal] = mapped_column(  # fractional under data-driven attribution
        Numeric(12, 2), default=Decimal("0"), server_default=text("0")
    )
    revenue: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), server_default=text("0"))

    # --- derived (STORED generated columns) ---
    ctr: Mapped[Decimal | None] = mapped_column(
        Numeric, Computed("ROUND(clicks::numeric / NULLIF(impressions, 0), 6)", persisted=True)
    )
    cpc: Mapped[Decimal | None] = mapped_column(
        Numeric, Computed("ROUND(spend / NULLIF(clicks, 0), 4)", persisted=True)
    )
    cpa: Mapped[Decimal | None] = mapped_column(
        Numeric, Computed("ROUND(spend / NULLIF(conversions, 0), 4)", persisted=True)
    )
    roas: Mapped[Decimal | None] = mapped_column(
        Numeric, Computed("ROUND(revenue / NULLIF(spend, 0), 4)", persisted=True)
    )
    roi: Mapped[Decimal | None] = mapped_column(
        Numeric, Computed("ROUND((revenue - spend) / NULLIF(spend, 0), 4)", persisted=True)
    )

    source: Mapped[str] = mapped_column(String(32), default="manual", server_default=text("'manual'"))
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    campaign: Mapped[Campaign] = relationship(back_populates="metrics", foreign_keys=[campaign_id])

    __table_args__ = (
        ForeignKeyConstraint(
            ["campaign_id", "business_id"], ["campaigns.id", "campaigns.business_id"],
            name="fk_campaign_daily_metrics_campaign_tenant", ondelete="CASCADE",
        ),
        # Also the index for per-campaign time series; enables idempotent upserts.
        UniqueConstraint("campaign_id", "metric_date", name="uq_campaign_daily_metrics_campaign_date"),
        Index("ix_campaign_daily_metrics_business_date", "business_id", "metric_date"),
        CheckConstraint("spend >= 0", name="spend_nonneg"),
        CheckConstraint("impressions >= 0", name="impressions_nonneg"),
        CheckConstraint("clicks >= 0", name="clicks_nonneg"),
        CheckConstraint("conversions >= 0", name="conversions_nonneg"),
        CheckConstraint("revenue >= 0", name="revenue_nonneg"),
    )
