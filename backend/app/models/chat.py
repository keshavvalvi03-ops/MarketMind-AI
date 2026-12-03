from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    BigInteger, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Identity, Index, Integer,
    String, Text, UniqueConstraint, Uuid, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import ChatRole, db_enum
from app.models.mixins import TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.recommendation import Recommendation
    from app.models.user import User


class ChatSession(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "chat_sessions"

    # SET NULL keeps the business's AI history (and its ROI trail) when a user leaves.
    user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    title: Mapped[str | None] = mapped_column(String(200))
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User | None] = relationship()
    messages: Mapped[list[ChatMessage]] = relationship(
        back_populates="session",
        foreign_keys="ChatMessage.session_id",
        passive_deletes=True,
        order_by="ChatMessage.id",
    )

    __table_args__ = (
        UniqueConstraint("id", "business_id", name="uq_chat_sessions_id_business"),
        Index("ix_chat_sessions_business_user_last", "business_id", "user_id", "last_message_at"),
    )


class ChatMessage(TenantMixin, Base):
    """Append-only. Token/latency columns feed cost and quality reporting."""

    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    role: Mapped[ChatRole] = mapped_column(db_enum(ChatRole, "chat_role"), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)

    model: Mapped[str | None] = mapped_column(String(100))
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    # Recommendation this message surfaced or discussed, if any.
    recommendation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("recommendations.id", ondelete="SET NULL")
    )
    # "metadata" is reserved on declarative classes, so the attribute is `meta`.
    meta: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    session: Mapped[ChatSession] = relationship(back_populates="messages", foreign_keys=[session_id])
    recommendation: Mapped[Recommendation | None] = relationship(foreign_keys=[recommendation_id])

    __table_args__ = (
        ForeignKeyConstraint(
            ["session_id", "business_id"], ["chat_sessions.id", "chat_sessions.business_id"],
            name="fk_chat_messages_session_tenant", ondelete="CASCADE",
        ),
        Index("ix_chat_messages_session_id", "session_id", "id"),
        Index("ix_chat_messages_business_created", "business_id", "created_at"),
        Index("ix_chat_messages_recommendation_id", "recommendation_id"),
        CheckConstraint(
            "(prompt_tokens IS NULL OR prompt_tokens >= 0) AND "
            "(completion_tokens IS NULL OR completion_tokens >= 0) AND "
            "(latency_ms IS NULL OR latency_ms >= 0)",
            name="usage_nonneg",
        ),
    )
