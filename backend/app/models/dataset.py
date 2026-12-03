from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Identity, Index, Integer,
    Numeric, String, Text, Uuid, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class UploadSession(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Resumable, chunked upload session for large CSV/JSON files up to 30 GiB."""

    __tablename__ = "upload_sessions"

    business_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("businesses.id", ondelete="SET NULL"))
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chunk_size: Mapped[int] = mapped_column(Integer, nullable=False)
    total_chunks: Mapped[int] = mapped_column(Integer, nullable=False)
    received_chunks: Mapped[list[int]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    file_fingerprint: Mapped[str | None] = mapped_column(String(255))
    sha256: Mapped[str | None] = mapped_column(String(64))
    skip_invalid_rows: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", server_default=text("'pending'"), nullable=False)
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint("file_size > 0", name="file_size_pos"),
        CheckConstraint("chunk_size > 0", name="chunk_size_pos"),
        CheckConstraint("total_chunks > 0", name="total_chunks_pos"),
        CheckConstraint(
            "status IN ('pending', 'assembling', 'completed', 'cancelled', 'expired', 'failed')",
            name="upload_status",
        ),
        Index("ix_upload_sessions_fingerprint", "file_fingerprint", "status"),
        Index("ix_upload_sessions_status_expires", "status", "expires_at"),
        Index("ix_upload_sessions_business", "business_id", "created_at"),
    )


class Dataset(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Shared uploaded marketing dataset referenced by dataset_id across all analysis modules."""

    __tablename__ = "datasets"

    business_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("businesses.id", ondelete="SET NULL"))
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_format: Mapped[str] = mapped_column(String(16), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)

    status: Mapped[str] = mapped_column(String(32), default="queued", server_default=text("'queued'"), nullable=False)
    progress_pct: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), nullable=False)
    progress_stage: Mapped[str] = mapped_column(
        String(120), default="Queued for processing", server_default=text("'Queued for processing'"), nullable=False
    )

    row_count: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"), nullable=False)
    valid_row_count: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"), nullable=False)
    invalid_row_count: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"), nullable=False)
    campaign_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), nullable=False)
    date_start: Mapped[date | None] = mapped_column(Date)
    date_end: Mapped[date | None] = mapped_column(Date)

    column_mapping: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    ignored_columns: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    derived_columns: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    invalid_sample: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    overall_summary: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    error_message: Mapped[str | None] = mapped_column(Text)

    campaign_stats: Mapped[list[DatasetCampaignStat]] = relationship(
        back_populates="dataset", cascade="all, delete-orphan", passive_deletes=True
    )
    daily_stats: Mapped[list[DatasetDailyStat]] = relationship(
        back_populates="dataset", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        CheckConstraint("file_format IN ('csv', 'json')", name="file_format"),
        CheckConstraint("status IN ('queued', 'processing', 'ready', 'failed', 'cancelled')", name="dataset_status"),
        CheckConstraint("progress_pct BETWEEN 0 AND 100", name="progress_range"),
        Index("ix_datasets_business_created", "business_id", "created_at"),
        Index("ix_datasets_status", "status"),
    )


class DatasetCampaignStat(Base):
    """Pre-aggregated per-campaign KPIs & momentum stats loaded via PostgreSQL COPY."""

    __tablename__ = "dataset_campaign_stats"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False
    )
    campaign: Mapped[str] = mapped_column(String(200), nullable=False)
    spend: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    impressions: Mapped[int] = mapped_column(BigInteger, nullable=False)
    clicks: Mapped[int] = mapped_column(BigInteger, nullable=False)
    conversions: Mapped[int] = mapped_column(BigInteger, nullable=False)
    revenue: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    budget: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    last_date: Mapped[date] = mapped_column(Date, nullable=False)
    active_days: Mapped[int] = mapped_column(Integer, nullable=False)
    momentum_pct: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    conversion_change_pct: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    ctr_change_pct: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    early_conversions_per_day: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))

    dataset: Mapped[Dataset] = relationship(back_populates="campaign_stats")

    __table_args__ = (
        Index("ix_dataset_campaign_stats_dataset_campaign", "dataset_id", "campaign"),
        Index("ix_dataset_campaign_stats_dataset_spend", "dataset_id", "spend"),
    )


class DatasetDailyStat(Base):
    """Pre-aggregated per-day KPIs for trend charts & account alerts, loaded via PostgreSQL COPY."""

    __tablename__ = "dataset_daily_stats"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False
    )
    metric_date: Mapped[date] = mapped_column(Date, nullable=False)
    spend: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    impressions: Mapped[int] = mapped_column(BigInteger, nullable=False)
    clicks: Mapped[int] = mapped_column(BigInteger, nullable=False)
    conversions: Mapped[int] = mapped_column(BigInteger, nullable=False)
    revenue: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)

    dataset: Mapped[Dataset] = relationship(back_populates="daily_stats")

    __table_args__ = (
        Index("ix_dataset_daily_stats_dataset_date", "dataset_id", "metric_date"),
    )
