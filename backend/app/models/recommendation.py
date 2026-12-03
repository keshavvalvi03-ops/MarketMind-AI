from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, Numeric, String, Text,
    Uuid, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import (
    RecommendationCategory, RecommendationStatus, RecommendationType, Severity, db_enum,
)
from app.models.mixins import TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.campaign import Campaign
    from app.models.user import User


class Recommendation(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    """Output of the opportunity / failure detectors.

    campaign_id is NULL for account-level findings (e.g. a tracking outage).
    """

    __tablename__ = "recommendations"

    campaign_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    type: Mapped[RecommendationType] = mapped_column(
        db_enum(RecommendationType, "recommendation_type"), nullable=False
    )
    category: Mapped[RecommendationCategory] = mapped_column(
        db_enum(RecommendationCategory, "recommendation_category"), nullable=False
    )
    severity: Mapped[Severity] = mapped_column(
        db_enum(Severity, "severity"), default=Severity.MEDIUM, nullable=False
    )
    status: Mapped[RecommendationStatus] = mapped_column(
        db_enum(RecommendationStatus, "recommendation_status"), default=RecommendationStatus.OPEN, nullable=False
    )

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))  # 0.000 - 1.000
    expected_impact_metric: Mapped[str | None] = mapped_column(String(32))  # "revenue", "conversions", ...
    expected_impact_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))

    # Features, thresholds and data points the detector used. Keeps findings auditable.
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    model_version: Mapped[str] = mapped_column(String(50), nullable=False)
    # Stable fingerprint (e.g. "creative_fatigue:<campaign_id>") so re-runs don't duplicate open findings.
    dedupe_key: Mapped[str] = mapped_column(String(200), nullable=False)

    window_start: Mapped[date | None] = mapped_column(Date)
    window_end: Mapped[date | None] = mapped_column(Date)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))

    campaign: Mapped[Campaign | None] = relationship(back_populates="recommendations", foreign_keys=[campaign_id])
    resolved_by: Mapped[User | None] = relationship(foreign_keys=[resolved_by_id])

    __table_args__ = (
        ForeignKeyConstraint(
            ["campaign_id", "business_id"], ["campaigns.id", "campaigns.business_id"],
            name="fk_recommendations_campaign_tenant", ondelete="CASCADE",
        ),
        CheckConstraint("confidence IS NULL OR confidence BETWEEN 0 AND 1", name="confidence_range"),
        CheckConstraint(
            "window_end IS NULL OR window_start IS NULL OR window_end >= window_start", name="window_order"
        ),
        # Feed query: "open findings for this business, newest first".
        Index("ix_recommendations_business_status_detected", "business_id", "status", "detected_at"),
        Index("ix_recommendations_campaign_id", "campaign_id"),
        # At most one OPEN finding per fingerprint per business.
        Index(
            "uq_recommendations_open_dedupe", "business_id", "dedupe_key",
            unique=True, postgresql_where=text("status = 'open'"),
        ),
    )
