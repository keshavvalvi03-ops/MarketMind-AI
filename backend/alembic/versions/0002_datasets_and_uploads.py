"""datasets and chunked upload sessions

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03

Additive migration for large CSV uploads (up to 30 GiB), persistent dataset metadata,
and pre-aggregated campaign/daily stats tables loaded via PostgreSQL COPY.
Preserves all existing tables and records.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID_PK = dict(server_default=sa.text("gen_random_uuid()"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "upload_sessions",
        sa.Column("id", sa.Uuid(), **UUID_PK),
        sa.Column("business_id", sa.Uuid()),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("file_size", sa.BigInteger(), nullable=False),
        sa.Column("chunk_size", sa.Integer(), nullable=False),
        sa.Column("total_chunks", sa.Integer(), nullable=False),
        sa.Column("received_chunks", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("file_fingerprint", sa.String(255)),
        sa.Column("sha256", sa.String(64)),
        sa.Column("skip_invalid_rows", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("storage_path", sa.String(512), nullable=False),
        sa.Column("status", sa.String(32), server_default=sa.text("'pending'"), nullable=False),
        sa.Column("dataset_id", sa.Uuid()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_upload_sessions")),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"],
                                name=op.f("fk_upload_sessions_business_id_businesses"), ondelete="SET NULL"),
        sa.CheckConstraint("file_size > 0", name=op.f("ck_upload_sessions_file_size_pos")),
        sa.CheckConstraint("chunk_size > 0", name=op.f("ck_upload_sessions_chunk_size_pos")),
        sa.CheckConstraint("total_chunks > 0", name=op.f("ck_upload_sessions_total_chunks_pos")),
        sa.CheckConstraint(
            "status IN ('pending', 'assembling', 'completed', 'cancelled', 'expired', 'failed')",
            name=op.f("ck_upload_sessions_upload_status"),
        ),
    )
    op.create_index("ix_upload_sessions_fingerprint", "upload_sessions", ["file_fingerprint", "status"])
    op.create_index("ix_upload_sessions_status_expires", "upload_sessions", ["status", "expires_at"])
    op.create_index("ix_upload_sessions_business", "upload_sessions", ["business_id", "created_at"])

    op.create_table(
        "datasets",
        sa.Column("id", sa.Uuid(), **UUID_PK),
        sa.Column("business_id", sa.Uuid()),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("file_format", sa.String(16), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("storage_path", sa.String(512), nullable=False),
        sa.Column("status", sa.String(32), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("progress_pct", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("progress_stage", sa.String(120), server_default=sa.text("'Queued for processing'"), nullable=False),
        sa.Column("row_count", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("valid_row_count", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("invalid_row_count", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("campaign_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("date_start", sa.Date()),
        sa.Column("date_end", sa.Date()),
        sa.Column("column_mapping", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("ignored_columns", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("derived_columns", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("invalid_sample", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("overall_summary", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("error_message", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_datasets")),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"],
                                name=op.f("fk_datasets_business_id_businesses"), ondelete="SET NULL"),
        sa.CheckConstraint("file_format IN ('csv', 'json')", name=op.f("ck_datasets_file_format")),
        sa.CheckConstraint(
            "status IN ('queued', 'processing', 'ready', 'failed', 'cancelled')",
            name=op.f("ck_datasets_dataset_status"),
        ),
        sa.CheckConstraint("progress_pct BETWEEN 0 AND 100", name=op.f("ck_datasets_progress_range")),
    )
    op.create_index("ix_datasets_business_created", "datasets", ["business_id", "created_at"])
    op.create_index("ix_datasets_status", "datasets", ["status"])

    op.create_table(
        "dataset_campaign_stats",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("campaign", sa.String(200), nullable=False),
        sa.Column("spend", sa.Numeric(18, 4), nullable=False),
        sa.Column("impressions", sa.BigInteger(), nullable=False),
        sa.Column("clicks", sa.BigInteger(), nullable=False),
        sa.Column("conversions", sa.BigInteger(), nullable=False),
        sa.Column("revenue", sa.Numeric(18, 4), nullable=False),
        sa.Column("budget", sa.Numeric(18, 4)),
        sa.Column("last_date", sa.Date(), nullable=False),
        sa.Column("active_days", sa.Integer(), nullable=False),
        sa.Column("momentum_pct", sa.Numeric(12, 4)),
        sa.Column("conversion_change_pct", sa.Numeric(12, 4)),
        sa.Column("ctr_change_pct", sa.Numeric(12, 4)),
        sa.Column("early_conversions_per_day", sa.Numeric(12, 4)),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dataset_campaign_stats")),
        sa.ForeignKeyConstraint(["dataset_id"], ["datasets.id"],
                                name=op.f("fk_dataset_campaign_stats_dataset_id_datasets"), ondelete="CASCADE"),
    )
    op.create_index(
        "ix_dataset_campaign_stats_dataset_campaign", "dataset_campaign_stats", ["dataset_id", "campaign"]
    )
    op.create_index(
        "ix_dataset_campaign_stats_dataset_spend", "dataset_campaign_stats", ["dataset_id", "spend"]
    )

    op.create_table(
        "dataset_daily_stats",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("metric_date", sa.Date(), nullable=False),
        sa.Column("spend", sa.Numeric(18, 4), nullable=False),
        sa.Column("impressions", sa.BigInteger(), nullable=False),
        sa.Column("clicks", sa.BigInteger(), nullable=False),
        sa.Column("conversions", sa.BigInteger(), nullable=False),
        sa.Column("revenue", sa.Numeric(18, 4), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dataset_daily_stats")),
        sa.ForeignKeyConstraint(["dataset_id"], ["datasets.id"],
                                name=op.f("fk_dataset_daily_stats_dataset_id_datasets"), ondelete="CASCADE"),
    )
    op.create_index("ix_dataset_daily_stats_dataset_date", "dataset_daily_stats", ["dataset_id", "metric_date"])


def downgrade() -> None:
    op.drop_index("ix_dataset_daily_stats_dataset_date", table_name="dataset_daily_stats")
    op.drop_table("dataset_daily_stats")
    op.drop_index("ix_dataset_campaign_stats_dataset_spend", table_name="dataset_campaign_stats")
    op.drop_index("ix_dataset_campaign_stats_dataset_campaign", table_name="dataset_campaign_stats")
    op.drop_table("dataset_campaign_stats")
    op.drop_index("ix_datasets_status", table_name="datasets")
    op.drop_index("ix_datasets_business_created", table_name="datasets")
    op.drop_table("datasets")
    op.drop_index("ix_upload_sessions_business", table_name="upload_sessions")
    op.drop_index("ix_upload_sessions_status_expires", table_name="upload_sessions")
    op.drop_index("ix_upload_sessions_fingerprint", table_name="upload_sessions")
    op.drop_table("upload_sessions")
