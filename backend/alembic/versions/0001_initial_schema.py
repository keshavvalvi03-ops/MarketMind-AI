"""initial schema: tenancy, campaigns, metrics, recommendations, chat, outcomes

Revision ID: 0001
Revises:
Create Date: 2026-10-21

Hand-written to mirror app/models. Migrations are snapshots: enum values are
inlined here on purpose rather than imported from app code.
Requires PostgreSQL 13+ (built-in gen_random_uuid()).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID_PK = dict(server_default=sa.text("gen_random_uuid()"), nullable=False)


def enum_check(table: str, column: str, name: str, values: list[str]) -> sa.CheckConstraint:
    allowed = ", ".join(f"'{v}'" for v in values)
    return sa.CheckConstraint(f"{column} IN ({allowed})", name=op.f(f"ck_{table}_{name}"))


def timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def business_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["business_id"], ["businesses.id"],
        name=op.f(f"fk_{table}_business_id_businesses"), ondelete="CASCADE",
    )


def upgrade() -> None:
    # ---------------- users ----------------
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), **UUID_PK),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("hashed_password", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(200)),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("is_superuser", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("email_verified_at", sa.DateTime(timezone=True)),
        sa.Column("last_login_at", sa.DateTime(timezone=True)),
        *timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    )
    op.create_index("uq_users_email_lower", "users", [sa.text("lower(email)")], unique=True)

    # ---------------- businesses ----------------
    op.create_table(
        "businesses",
        sa.Column("id", sa.Uuid(), **UUID_PK),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("industry", sa.String(100)),
        sa.Column("currency", sa.CHAR(3), server_default=sa.text("'USD'"), nullable=False),
        sa.Column("timezone", sa.String(64), server_default=sa.text("'UTC'"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        *timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_businesses")),
        sa.UniqueConstraint("slug", name=op.f("uq_businesses_slug")),
        sa.CheckConstraint("slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name=op.f("ck_businesses_slug_format")),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name=op.f("ck_businesses_currency_iso4217")),
    )

    op.create_table(
        "business_memberships",
        sa.Column("id", sa.Uuid(), **UUID_PK),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        *timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_business_memberships")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"],
                                name=op.f("fk_business_memberships_user_id_users"), ondelete="CASCADE"),
        business_fk("business_memberships"),
        sa.UniqueConstraint("user_id", "business_id", name=op.f("uq_business_memberships_user_business")),
        enum_check("business_memberships", "role", "membership_role", ["owner", "admin", "analyst", "viewer"]),
    )
    op.create_index("ix_business_memberships_business_id", "business_memberships", ["business_id"])

    # ---------------- campaigns ----------------
    op.create_table(
        "campaigns",
        sa.Column("id", sa.Uuid(), **UUID_PK),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_id", sa.Uuid()),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("platform", sa.String(32), nullable=False),
        sa.Column("external_id", sa.String(128)),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("objective", sa.String(64)),
        sa.Column("budget", sa.Numeric(14, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("currency", sa.CHAR(3), server_default=sa.text("'USD'"), nullable=False),
        sa.Column("start_date", sa.Date()),
        sa.Column("end_date", sa.Date()),
        *timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_campaigns")),
        business_fk("campaigns"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"],
                                name=op.f("fk_campaigns_created_by_id_users"), ondelete="SET NULL"),
        sa.UniqueConstraint("id", "business_id", name=op.f("uq_campaigns_id_business")),
        sa.UniqueConstraint("business_id", "platform", "external_id",
                            name=op.f("uq_campaigns_business_platform_external")),
        sa.CheckConstraint("budget >= 0", name=op.f("ck_campaigns_budget_nonneg")),
        sa.CheckConstraint("end_date IS NULL OR start_date IS NULL OR end_date >= start_date",
                           name=op.f("ck_campaigns_date_order")),
        enum_check("campaigns", "platform", "ad_platform",
                   ["google_ads", "meta_ads", "linkedin_ads", "tiktok_ads", "manual"]),
        enum_check("campaigns", "channel", "campaign_channel",
                   ["search", "social", "email", "display", "video", "affiliate", "other"]),
        enum_check("campaigns", "status", "campaign_status",
                   ["draft", "active", "paused", "completed", "archived"]),
    )
    op.create_index("ix_campaigns_business_status", "campaigns", ["business_id", "status"])
    op.create_index("ix_campaigns_business_channel", "campaigns", ["business_id", "channel"])

    # ---------------- campaign_daily_metrics ----------------
    op.create_table(
        "campaign_daily_metrics",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("campaign_id", sa.Uuid(), nullable=False),
        sa.Column("metric_date", sa.Date(), nullable=False),
        sa.Column("spend", sa.Numeric(14, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("impressions", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("clicks", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("conversions", sa.Numeric(12, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("revenue", sa.Numeric(14, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("ctr", sa.Numeric(),
                  sa.Computed("ROUND(clicks::numeric / NULLIF(impressions, 0), 6)", persisted=True)),
        sa.Column("cpc", sa.Numeric(), sa.Computed("ROUND(spend / NULLIF(clicks, 0), 4)", persisted=True)),
        sa.Column("cpa", sa.Numeric(), sa.Computed("ROUND(spend / NULLIF(conversions, 0), 4)", persisted=True)),
        sa.Column("roas", sa.Numeric(), sa.Computed("ROUND(revenue / NULLIF(spend, 0), 4)", persisted=True)),
        sa.Column("roi", sa.Numeric(),
                  sa.Computed("ROUND((revenue - spend) / NULLIF(spend, 0), 4)", persisted=True)),
        sa.Column("source", sa.String(32), server_default=sa.text("'manual'"), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_campaign_daily_metrics")),
        business_fk("campaign_daily_metrics"),
        sa.ForeignKeyConstraint(["campaign_id", "business_id"], ["campaigns.id", "campaigns.business_id"],
                                name=op.f("fk_campaign_daily_metrics_campaign_tenant"), ondelete="CASCADE"),
        sa.UniqueConstraint("campaign_id", "metric_date", name=op.f("uq_campaign_daily_metrics_campaign_date")),
        sa.CheckConstraint("spend >= 0", name=op.f("ck_campaign_daily_metrics_spend_nonneg")),
        sa.CheckConstraint("impressions >= 0", name=op.f("ck_campaign_daily_metrics_impressions_nonneg")),
        sa.CheckConstraint("clicks >= 0", name=op.f("ck_campaign_daily_metrics_clicks_nonneg")),
        sa.CheckConstraint("conversions >= 0", name=op.f("ck_campaign_daily_metrics_conversions_nonneg")),
        sa.CheckConstraint("revenue >= 0", name=op.f("ck_campaign_daily_metrics_revenue_nonneg")),
    )
    op.create_index("ix_campaign_daily_metrics_business_date", "campaign_daily_metrics",
                    ["business_id", "metric_date"])

    # ---------------- recommendations ----------------
    op.create_table(
        "recommendations",
        sa.Column("id", sa.Uuid(), **UUID_PK),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("campaign_id", sa.Uuid()),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("rationale", sa.Text()),
        sa.Column("confidence", sa.Numeric(4, 3)),
        sa.Column("expected_impact_metric", sa.String(32)),
        sa.Column("expected_impact_value", sa.Numeric(14, 2)),
        sa.Column("evidence", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("model_name", sa.String(100), nullable=False),
        sa.Column("model_version", sa.String(50), nullable=False),
        sa.Column("dedupe_key", sa.String(200), nullable=False),
        sa.Column("window_start", sa.Date()),
        sa.Column("window_end", sa.Date()),
        sa.Column("detected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_by_id", sa.Uuid()),
        *timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recommendations")),
        business_fk("recommendations"),
        sa.ForeignKeyConstraint(["campaign_id", "business_id"], ["campaigns.id", "campaigns.business_id"],
                                name=op.f("fk_recommendations_campaign_tenant"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resolved_by_id"], ["users.id"],
                                name=op.f("fk_recommendations_resolved_by_id_users"), ondelete="SET NULL"),
        sa.CheckConstraint("confidence IS NULL OR confidence BETWEEN 0 AND 1",
                           name=op.f("ck_recommendations_confidence_range")),
        sa.CheckConstraint("window_end IS NULL OR window_start IS NULL OR window_end >= window_start",
                           name=op.f("ck_recommendations_window_order")),
        enum_check("recommendations", "type", "recommendation_type", ["opportunity", "failure"]),
        enum_check("recommendations", "category", "recommendation_category", [
            "budget_reallocation", "bid_adjustment", "audience_expansion", "creative_fatigue",
            "underperforming_campaign", "overspend", "conversion_drop", "tracking_issue", "other",
        ]),
        enum_check("recommendations", "severity", "severity", ["low", "medium", "high", "critical"]),
        enum_check("recommendations", "status", "recommendation_status",
                   ["open", "accepted", "dismissed", "applied", "expired"]),
    )
    op.create_index("ix_recommendations_business_status_detected", "recommendations",
                    ["business_id", "status", "detected_at"])
    op.create_index("ix_recommendations_campaign_id", "recommendations", ["campaign_id"])
    op.create_index("uq_recommendations_open_dedupe", "recommendations", ["business_id", "dedupe_key"],
                    unique=True, postgresql_where=sa.text("status = 'open'"))

    # ---------------- chat ----------------
    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.Uuid(), **UUID_PK),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid()),
        sa.Column("title", sa.String(200)),
        sa.Column("last_message_at", sa.DateTime(timezone=True)),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        *timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_sessions")),
        business_fk("chat_sessions"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"],
                                name=op.f("fk_chat_sessions_user_id_users"), ondelete="SET NULL"),
        sa.UniqueConstraint("id", "business_id", name=op.f("uq_chat_sessions_id_business")),
    )
    op.create_index("ix_chat_sessions_business_user_last", "chat_sessions",
                    ["business_id", "user_id", "last_message_at"])

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("model", sa.String(100)),
        sa.Column("prompt_tokens", sa.Integer()),
        sa.Column("completion_tokens", sa.Integer()),
        sa.Column("latency_ms", sa.Integer()),
        sa.Column("recommendation_id", sa.Uuid()),
        sa.Column("metadata", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_messages")),
        business_fk("chat_messages"),
        sa.ForeignKeyConstraint(["session_id", "business_id"], ["chat_sessions.id", "chat_sessions.business_id"],
                                name=op.f("fk_chat_messages_session_tenant"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["recommendation_id"], ["recommendations.id"],
                                name=op.f("fk_chat_messages_recommendation_id_recommendations"),
                                ondelete="SET NULL"),
        sa.CheckConstraint(
            "(prompt_tokens IS NULL OR prompt_tokens >= 0) AND "
            "(completion_tokens IS NULL OR completion_tokens >= 0) AND "
            "(latency_ms IS NULL OR latency_ms >= 0)",
            name=op.f("ck_chat_messages_usage_nonneg"),
        ),
        enum_check("chat_messages", "role", "chat_role", ["user", "assistant", "system", "tool"]),
    )
    op.create_index("ix_chat_messages_session_id", "chat_messages", ["session_id", "id"])
    op.create_index("ix_chat_messages_business_created", "chat_messages", ["business_id", "created_at"])
    op.create_index("ix_chat_messages_recommendation_id", "chat_messages", ["recommendation_id"])

    # ---------------- outcomes ----------------
    op.create_table(
        "outcomes",
        sa.Column("id", sa.Uuid(), **UUID_PK),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("recommendation_id", sa.Uuid()),
        sa.Column("chat_message_id", sa.BigInteger()),
        sa.Column("campaign_id", sa.Uuid()),
        sa.Column("recorded_by_id", sa.Uuid()),
        sa.Column("action_taken", sa.Text(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("metric_name", sa.String(32)),
        sa.Column("baseline_start", sa.Date()),
        sa.Column("baseline_end", sa.Date()),
        sa.Column("measurement_start", sa.Date()),
        sa.Column("measurement_end", sa.Date()),
        sa.Column("baseline_value", sa.Numeric(18, 4)),
        sa.Column("observed_value", sa.Numeric(18, 4)),
        sa.Column("attributed_revenue", sa.Numeric(14, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("attributed_cost", sa.Numeric(14, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("lift_pct", sa.Numeric(), sa.Computed(
            "ROUND((observed_value - baseline_value) / NULLIF(baseline_value, 0), 4)", persisted=True)),
        sa.Column("roi", sa.Numeric(), sa.Computed(
            "ROUND((attributed_revenue - attributed_cost) / NULLIF(attributed_cost, 0), 4)", persisted=True)),
        sa.Column("user_rating", sa.SmallInteger()),
        sa.Column("feedback", sa.Text()),
        sa.Column("measured_at", sa.DateTime(timezone=True)),
        *timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_outcomes")),
        business_fk("outcomes"),
        sa.ForeignKeyConstraint(["recommendation_id"], ["recommendations.id"],
                                name=op.f("fk_outcomes_recommendation_id_recommendations"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["chat_message_id"], ["chat_messages.id"],
                                name=op.f("fk_outcomes_chat_message_id_chat_messages"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["campaign_id"], ["campaigns.id"],
                                name=op.f("fk_outcomes_campaign_id_campaigns"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["recorded_by_id"], ["users.id"],
                                name=op.f("fk_outcomes_recorded_by_id_users"), ondelete="SET NULL"),
        sa.CheckConstraint("num_nonnulls(recommendation_id, chat_message_id) >= 1",
                           name=op.f("ck_outcomes_has_source")),
        sa.CheckConstraint("user_rating IS NULL OR user_rating BETWEEN 1 AND 5",
                           name=op.f("ck_outcomes_rating_range")),
        sa.CheckConstraint("attributed_revenue >= 0 AND attributed_cost >= 0",
                           name=op.f("ck_outcomes_attribution_nonneg")),
        sa.CheckConstraint(
            "(baseline_end IS NULL OR baseline_start IS NULL OR baseline_end >= baseline_start) AND "
            "(measurement_end IS NULL OR measurement_start IS NULL OR measurement_end >= measurement_start)",
            name=op.f("ck_outcomes_window_order"),
        ),
        enum_check("outcomes", "status", "outcome_status", ["pending", "measuring", "measured", "inconclusive"]),
    )
    op.create_index("ix_outcomes_business_status", "outcomes", ["business_id", "status"])
    op.create_index("ix_outcomes_recommendation_id", "outcomes", ["recommendation_id"])
    op.create_index("ix_outcomes_chat_message_id", "outcomes", ["chat_message_id"])
    op.create_index("ix_outcomes_campaign_id", "outcomes", ["campaign_id"])


def downgrade() -> None:
    # Reverse dependency order; dropping a table drops its indexes and constraints.
    for table in (
        "outcomes", "chat_messages", "chat_sessions", "recommendations",
        "campaign_daily_metrics", "campaigns", "business_memberships", "businesses", "users",
    ):
        op.drop_table(table)
