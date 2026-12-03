from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger, CheckConstraint, Computed, Date, DateTime, ForeignKey, Index, Numeric, SmallInteger,
    String, Text, Uuid, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import OutcomeStatus, db_enum
from app.models.mixins import TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.campaign import Campaign
    from app.models.chat import ChatMessage
    from app.models.recommendation import Recommendation


class Outcome(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    """Closes the loop: what happened after a user acted on AI advice.

    Compares a baseline window to a measurement window and records attributed
    revenue/cost, giving the platform's own ROI. Must trace back to a
    recommendation and/or a chat message.
    """

    __tablename__ = "outcomes"

    recommendation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("recommendations.id", ondelete="SET NULL")
    )
    chat_message_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("chat_messages.id", ondelete="SET NULL")
    )
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("campaigns.id", ondelete="SET NULL"))
    recorded_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))

    action_taken: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[OutcomeStatus] = mapped_column(
        db_enum(OutcomeStatus, "outcome_status"), default=OutcomeStatus.PENDING, nullable=False
    )

    metric_name: Mapped[str | None] = mapped_column(String(32))  # "conversions", "revenue", "cpa", ...
    baseline_start: Mapped[date | None] = mapped_column(Date)
    baseline_end: Mapped[date | None] = mapped_column(Date)
    measurement_start: Mapped[date | None] = mapped_column(Date)
    measurement_end: Mapped[date | None] = mapped_column(Date)
    baseline_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    observed_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))

    attributed_revenue: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), server_default=text("0"))
    attributed_cost: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), server_default=text("0"))

    lift_pct: Mapped[Decimal | None] = mapped_column(
        Numeric,
        Computed("ROUND((observed_value - baseline_value) / NULLIF(baseline_value, 0), 4)", persisted=True),
    )
    roi: Mapped[Decimal | None] = mapped_column(
        Numeric,
        Computed("ROUND((attributed_revenue - attributed_cost) / NULLIF(attributed_cost, 0), 4)", persisted=True),
    )

    user_rating: Mapped[int | None] = mapped_column(SmallInteger)  # 1-5 "was this advice useful?"
    feedback: Mapped[str | None] = mapped_column(Text)
    measured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    recommendation: Mapped[Recommendation | None] = relationship()
    chat_message: Mapped[ChatMessage | None] = relationship()
    campaign: Mapped[Campaign | None] = relationship()

    __table_args__ = (
        CheckConstraint("num_nonnulls(recommendation_id, chat_message_id) >= 1", name="has_source"),
        CheckConstraint("user_rating IS NULL OR user_rating BETWEEN 1 AND 5", name="rating_range"),
        CheckConstraint("attributed_revenue >= 0 AND attributed_cost >= 0", name="attribution_nonneg"),
        CheckConstraint(
            "(baseline_end IS NULL OR baseline_start IS NULL OR baseline_end >= baseline_start) AND "
            "(measurement_end IS NULL OR measurement_start IS NULL OR measurement_end >= measurement_start)",
            name="window_order",
        ),
        Index("ix_outcomes_business_status", "business_id", "status"),
        Index("ix_outcomes_recommendation_id", "recommendation_id"),
        Index("ix_outcomes_chat_message_id", "chat_message_id"),
        Index("ix_outcomes_campaign_id", "campaign_id"),
    )
