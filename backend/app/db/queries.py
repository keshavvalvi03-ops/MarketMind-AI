"""Reference patterns for safe, parameterized PostgreSQL access.

Rules this module demonstrates:
  1. Values are ALWAYS bound parameters (ORM expressions or text() + :name).
     Never build SQL with f-strings, %-formatting, or .format().
  2. Identifiers (column names, sort keys, directions) can't be bound, so
     they come from a server-side allowlist, never from raw user input.
  3. Every tenant query filters on business_id taken from the authenticated
     context, never from the request body.
  4. LIKE/ILIKE patterns escape user-supplied wildcards.
  5. Pandas reads go through SQLAlchemy with params=, not string-built SQL.
"""
from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Literal

import pandas as pd
from sqlalchemy import Select, asc, bindparam, desc, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import (
    Campaign, CampaignDailyMetric, DatasetCampaignStat, DatasetDailyStat, Recommendation,
)
from app.models.enums import RecommendationStatus


# --------------------------------------------------------------------------- #
# 1. ORM expressions: parameters are bound automatically
# --------------------------------------------------------------------------- #
def campaign_performance(db: Session, business_id: uuid.UUID, start: date, end: date) -> list[dict[str, Any]]:
    """Aggregate KPIs per campaign. Ratios are recomputed from SUMs, never AVG(ratio)."""
    spend = func.sum(CampaignDailyMetric.spend)
    revenue = func.sum(CampaignDailyMetric.revenue)
    stmt = (
        select(
            Campaign.id,
            Campaign.name,
            Campaign.channel,
            spend.label("spend"),
            func.sum(CampaignDailyMetric.impressions).label("impressions"),
            func.sum(CampaignDailyMetric.clicks).label("clicks"),
            func.sum(CampaignDailyMetric.conversions).label("conversions"),
            revenue.label("revenue"),
            ((revenue - spend) / func.nullif(spend, 0)).label("roi"),
        )
        .join(CampaignDailyMetric, CampaignDailyMetric.campaign_id == Campaign.id)
        .where(
            Campaign.business_id == business_id,              # bound: $1
            CampaignDailyMetric.business_id == business_id,   # partition/index friendly
            CampaignDailyMetric.metric_date.between(start, end),
        )
        .group_by(Campaign.id)
    )
    return [row._asdict() for row in db.execute(stmt)]


# --------------------------------------------------------------------------- #
# 2. Raw SQL with text(): named parameters, never interpolation
# --------------------------------------------------------------------------- #
_DAILY_ROI_SQL = text(
    """
    SELECT metric_date,
           SUM(spend)   AS spend,
           SUM(revenue) AS revenue,
           ROUND((SUM(revenue) - SUM(spend)) / NULLIF(SUM(spend), 0), 4) AS roi
    FROM campaign_daily_metrics
    WHERE business_id = :business_id
      AND metric_date BETWEEN :start AND :end
    GROUP BY metric_date
    ORDER BY metric_date
    """
)


def daily_roi_series(db: Session, business_id: uuid.UUID, start: date, end: date) -> list[dict[str, Any]]:
    rows = db.execute(_DAILY_ROI_SQL, {"business_id": business_id, "start": start, "end": end})
    return [r._asdict() for r in rows]

# WRONG, injectable. Do not do this:
#   db.execute(text(f"SELECT * FROM campaigns WHERE name = '{name}'"))


# --------------------------------------------------------------------------- #
# 3. IN (...) lists: expanding bind parameter
# --------------------------------------------------------------------------- #
_METRICS_FOR_CAMPAIGNS_SQL = text(
    """
    SELECT campaign_id, metric_date, spend, conversions, cpa
    FROM campaign_daily_metrics
    WHERE business_id = :business_id
      AND campaign_id IN :campaign_ids
    ORDER BY campaign_id, metric_date
    """
).bindparams(bindparam("campaign_ids", expanding=True))


def metrics_for_campaigns(db: Session, business_id: uuid.UUID, campaign_ids: list[uuid.UUID]) -> list[dict]:
    if not campaign_ids:
        return []
    rows = db.execute(_METRICS_FOR_CAMPAIGNS_SQL, {"business_id": business_id, "campaign_ids": campaign_ids})
    return [r._asdict() for r in rows]


# --------------------------------------------------------------------------- #
# 4. Dynamic ORDER BY: allowlist identifiers (they cannot be bound)
# --------------------------------------------------------------------------- #
_CAMPAIGN_SORTS = {
    "name": Campaign.name,
    "created_at": Campaign.created_at,
    "budget": Campaign.budget,
    "status": Campaign.status,
}


def campaigns_sorted(
    business_id: uuid.UUID, sort: str = "created_at", direction: Literal["asc", "desc"] = "desc"
) -> Select:
    column = _CAMPAIGN_SORTS.get(sort)
    if column is None:
        raise ValueError(f"Unsupported sort field. Allowed: {', '.join(_CAMPAIGN_SORTS)}")
    order = asc if direction == "asc" else desc
    return select(Campaign).where(Campaign.business_id == business_id).order_by(order(column), Campaign.id)


# --------------------------------------------------------------------------- #
# 5. Search: escape LIKE wildcards in user input
# --------------------------------------------------------------------------- #
def escape_like(term: str, escape: str = "\\") -> str:
    return term.replace(escape, escape * 2).replace("%", escape + "%").replace("_", escape + "_")


def search_campaigns(db: Session, business_id: uuid.UUID, term: str, limit: int = 20) -> list[Campaign]:
    pattern = f"%{escape_like(term.strip())}%"  # the *value* is still bound, not inlined
    stmt = (
        select(Campaign)
        .where(Campaign.business_id == business_id, Campaign.name.ilike(pattern, escape="\\"))
        .order_by(Campaign.name)
        .limit(min(limit, 100))
    )
    return list(db.scalars(stmt))


# --------------------------------------------------------------------------- #
# 6. Idempotent bulk upsert of daily metrics (ingestion pipelines)
# --------------------------------------------------------------------------- #
METRIC_FIELDS = ("spend", "impressions", "clicks", "conversions", "revenue")


def upsert_daily_metrics(db: Session, business_id: uuid.UUID, rows: list[dict[str, Any]]) -> None:
    """rows: [{campaign_id, metric_date, spend, impressions, clicks, conversions, revenue, source}].

    business_id is forced from the caller's context; the composite FK rejects
    any campaign_id that belongs to another tenant.
    """
    if not rows:
        return
    payload = [{**{k: r[k] for k in ("campaign_id", "metric_date", *METRIC_FIELDS)},
                "source": r.get("source", "manual"), "business_id": business_id} for r in rows]
    stmt = pg_insert(CampaignDailyMetric).values(payload)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_campaign_daily_metrics_campaign_date",
        set_={f: stmt.excluded[f] for f in (*METRIC_FIELDS, "source")} | {"ingested_at": func.now()},
    )
    db.execute(stmt)
    db.commit()


# --------------------------------------------------------------------------- #
# 7. Pandas / ML: let SQLAlchemy bind the parameters
# --------------------------------------------------------------------------- #
def metrics_frame(db: Session, business_id: uuid.UUID, start: date, end: date) -> pd.DataFrame:
    stmt = (
        select(
            CampaignDailyMetric.campaign_id,
            CampaignDailyMetric.metric_date,
            CampaignDailyMetric.spend,
            CampaignDailyMetric.clicks,
            CampaignDailyMetric.conversions,
            CampaignDailyMetric.revenue,
        )
        .where(
            CampaignDailyMetric.business_id == business_id,
            CampaignDailyMetric.metric_date.between(start, end),
        )
        .order_by(CampaignDailyMetric.metric_date)
    )
    return pd.read_sql(stmt, db.connection(), parse_dates=["metric_date"])
    # WRONG: pd.read_sql(f"... WHERE business_id = '{business_id}'", conn)


# --------------------------------------------------------------------------- #
# Recommendation feed (uses ix_recommendations_business_status_detected)
# --------------------------------------------------------------------------- #
def open_recommendations(db: Session, business_id: uuid.UUID, limit: int = 50) -> list[Recommendation]:
    stmt = (
        select(Recommendation)
        .where(Recommendation.business_id == business_id, Recommendation.status == RecommendationStatus.OPEN)
        .order_by(Recommendation.detected_at.desc())
        .limit(limit)
    )
    return list(db.scalars(stmt))


# --------------------------------------------------------------------------- #
# 8. High-throughput PostgreSQL COPY bulk loaders for large datasets
# --------------------------------------------------------------------------- #
def copy_dataset_campaign_stats(
    db: Session,
    dataset_id: uuid.UUID,
    rows: list[dict[str, Any]],
) -> None:
    """Bulk load pre-aggregated campaign stats into PostgreSQL using COPY FROM STDIN."""
    if not rows:
        return
    conn = db.connection()
    raw_conn = conn.connection.driver_connection
    columns = (
        "dataset_id", "campaign", "spend", "impressions", "clicks", "conversions",
        "revenue", "budget", "last_date", "active_days", "momentum_pct",
        "conversion_change_pct", "ctr_change_pct", "early_conversions_per_day",
    )
    copy_sql = f"COPY dataset_campaign_stats ({', '.join(columns)}) FROM STDIN"
    with raw_conn.cursor() as cur:
        with cur.copy(copy_sql) as copy:
            for r in rows:
                copy.write_row((
                    str(dataset_id),
                    str(r["campaign"])[:200],
                    r["spend"],
                    int(r["impressions"]),
                    int(r["clicks"]),
                    int(r["conversions"]),
                    r["revenue"],
                    r.get("budget"),
                    r["last_date"],
                    int(r["active_days"]),
                    r.get("momentum_pct"),
                    r.get("conversion_change_pct"),
                    r.get("ctr_change_pct"),
                    r.get("early_conversions_per_day"),
                ))
    db.commit()


def copy_dataset_daily_stats(
    db: Session,
    dataset_id: uuid.UUID,
    rows: list[dict[str, Any]],
) -> None:
    """Bulk load pre-aggregated daily stats into PostgreSQL using COPY FROM STDIN."""
    if not rows:
        return
    conn = db.connection()
    raw_conn = conn.connection.driver_connection
    columns = ("dataset_id", "metric_date", "spend", "impressions", "clicks", "conversions", "revenue")
    copy_sql = f"COPY dataset_daily_stats ({', '.join(columns)}) FROM STDIN"
    with raw_conn.cursor() as cur:
        with cur.copy(copy_sql) as copy:
            for r in rows:
                copy.write_row((
                    str(dataset_id),
                    r["date"],
                    r["spend"],
                    int(r["impressions"]),
                    int(r["clicks"]),
                    int(r["conversions"]),
                    r["revenue"],
                ))
    db.commit()


def copy_daily_metrics(db: Session, business_id: uuid.UUID, rows: list[dict[str, Any]]) -> None:
    """High-volume idempotent upsert via TEMP staging table + PostgreSQL COPY."""
    if not rows:
        return
    conn = db.connection()
    raw_conn = conn.connection.driver_connection
    with raw_conn.cursor() as cur:
        cur.execute(
            """
            CREATE TEMP TABLE IF NOT EXISTS _stg_campaign_daily_metrics (
                campaign_id UUID,
                business_id UUID,
                metric_date DATE,
                spend NUMERIC(14,2),
                impressions BIGINT,
                clicks BIGINT,
                conversions NUMERIC(12,2),
                revenue NUMERIC(14,2),
                source VARCHAR(32)
            ) ON COMMIT DELETE ROWS
            """
        )
        with cur.copy(
            "COPY _stg_campaign_daily_metrics "
            "(campaign_id, business_id, metric_date, spend, impressions, clicks, conversions, revenue, source) FROM STDIN"
        ) as copy:
            for r in rows:
                copy.write_row((
                    str(r["campaign_id"]),
                    str(business_id),
                    r["metric_date"],
                    r["spend"],
                    int(r["impressions"]),
                    int(r["clicks"]),
                    r["conversions"],
                    r["revenue"],
                    r.get("source", "csv"),
                ))
        cur.execute(
            """
            INSERT INTO campaign_daily_metrics
                (campaign_id, business_id, metric_date, spend, impressions, clicks, conversions, revenue, source)
            SELECT campaign_id, business_id, metric_date, spend, impressions, clicks, conversions, revenue, source
            FROM _stg_campaign_daily_metrics
            ON CONFLICT ON CONSTRAINT uq_campaign_daily_metrics_campaign_date DO UPDATE SET
                spend = EXCLUDED.spend,
                impressions = EXCLUDED.impressions,
                clicks = EXCLUDED.clicks,
                conversions = EXCLUDED.conversions,
                revenue = EXCLUDED.revenue,
                source = EXCLUDED.source,
                ingested_at = now()
            """
        )
    db.commit()


_DATASET_CAMPAIGN_SORTS = {
    "spend": DatasetCampaignStat.spend,
    "revenue": DatasetCampaignStat.revenue,
    "conversions": DatasetCampaignStat.conversions,
    "clicks": DatasetCampaignStat.clicks,
    "impressions": DatasetCampaignStat.impressions,
    "campaign": DatasetCampaignStat.campaign,
}


def query_dataset_campaigns_pg(
    db: Session,
    dataset_id: uuid.UUID,
    search: str | None = None,
    sort: str = "spend",
    direction: Literal["asc", "desc"] = "desc",
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[DatasetCampaignStat], int]:
    """Indexed, paginated campaign stats query on PostgreSQL."""
    column = _DATASET_CAMPAIGN_SORTS.get(sort)
    if column is None:
        raise ValueError(f"Unsupported sort field. Allowed: {', '.join(_DATASET_CAMPAIGN_SORTS)}")
    order = asc if direction == "asc" else desc
    filters = [DatasetCampaignStat.dataset_id == dataset_id]
    if search and search.strip():
        pattern = f"%{escape_like(search.strip())}%"
        filters.append(DatasetCampaignStat.campaign.ilike(pattern, escape="\\"))
    total = int(db.scalar(select(func.count()).select_from(DatasetCampaignStat).where(*filters)) or 0)
    stmt = (
        select(DatasetCampaignStat)
        .where(*filters)
        .order_by(order(column), DatasetCampaignStat.id)
        .offset(max(0, skip))
        .limit(min(max(1, limit), 500))
    )
    return list(db.scalars(stmt)), total


def load_all_dataset_stats_pg(
    db: Session, dataset_id: uuid.UUID
) -> tuple[list[DatasetCampaignStat], list[DatasetDailyStat]]:
    campaigns = list(
        db.scalars(
            select(DatasetCampaignStat)
            .where(DatasetCampaignStat.dataset_id == dataset_id)
            .order_by(DatasetCampaignStat.spend.desc(), DatasetCampaignStat.id)
        )
    )
    daily = list(
        db.scalars(
            select(DatasetDailyStat)
            .where(DatasetDailyStat.dataset_id == dataset_id)
            .order_by(DatasetDailyStat.metric_date.asc())
        )
    )
    return campaigns, daily
