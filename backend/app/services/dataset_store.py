"""Persistent dual-backed store for datasets (PostgreSQL + disk-backed Parquet/JSON)."""
from __future__ import annotations

import json
import os
import shutil
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select

from app.db.queries import (
    copy_dataset_campaign_stats, copy_dataset_daily_stats, load_all_dataset_stats_pg,
    query_dataset_campaigns_pg,
)
from app.db.session import SessionLocal
from app.models import Dataset
from app.services.upload_manager import UploadError, ensure_storage_dirs, safe_child_path


def _dataset_dir(dataset_id: str) -> Path:
    try:
        did = str(uuid.UUID(dataset_id))
    except ValueError as exc:
        raise UploadError("Invalid dataset_id.", status_code=422) from exc
    _, datasets_dir, _ = ensure_storage_dirs()
    return safe_child_path(datasets_dir, did)


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, path)


def _json_safe_float(v: Any) -> float | None:
    if v is None:
        return None
    return float(v)


def save_dataset_manifest(manifest: dict[str, Any]) -> None:
    ds_dir = _dataset_dir(manifest["dataset_id"])
    ds_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(ds_dir / "manifest.json", manifest)
    _sync_dataset_manifest_db(manifest)


def _sync_dataset_manifest_db(manifest: dict[str, Any]) -> None:
    """Best-effort upsert of Dataset row in PostgreSQL."""
    try:
        did = uuid.UUID(manifest["dataset_id"])
        bid = uuid.UUID(manifest["business_id"]) if manifest.get("business_id") else None
        ds_start = date.fromisoformat(manifest["date_start"]) if manifest.get("date_start") else None
        ds_end = date.fromisoformat(manifest["date_end"]) if manifest.get("date_end") else None
        with SessionLocal() as db:
            row = db.scalar(select(Dataset).where(Dataset.id == did))
            if row is None:
                row = Dataset(
                    id=did,
                    business_id=bid,
                    filename=manifest["filename"],
                    file_format=manifest["file_format"],
                    file_size_bytes=int(manifest.get("file_size_bytes", 0)),
                    storage_path=manifest["storage_path"],
                    status=manifest["status"],
                    progress_pct=int(manifest.get("progress_pct", 0)),
                    progress_stage=manifest.get("progress_stage", "Queued"),
                    row_count=int(manifest.get("row_count", 0)),
                    valid_row_count=int(manifest.get("valid_row_count", 0)),
                    invalid_row_count=int(manifest.get("invalid_row_count", 0)),
                    campaign_count=int(manifest.get("campaign_count", 0)),
                    date_start=ds_start,
                    date_end=ds_end,
                    column_mapping=manifest.get("column_mapping") or {},
                    ignored_columns=manifest.get("ignored_columns") or [],
                    derived_columns=manifest.get("derived_columns") or [],
                    invalid_sample=manifest.get("invalid_sample") or [],
                    overall_summary=manifest.get("overall_summary") or {},
                    error_message=manifest.get("error_message"),
                )
                db.add(row)
            else:
                row.status = manifest["status"]
                row.progress_pct = int(manifest.get("progress_pct", 0))
                row.progress_stage = manifest.get("progress_stage", "")
                row.row_count = int(manifest.get("row_count", 0))
                row.valid_row_count = int(manifest.get("valid_row_count", 0))
                row.invalid_row_count = int(manifest.get("invalid_row_count", 0))
                row.campaign_count = int(manifest.get("campaign_count", 0))
                row.date_start = ds_start
                row.date_end = ds_end
                row.column_mapping = manifest.get("column_mapping") or {}
                row.ignored_columns = manifest.get("ignored_columns") or []
                row.derived_columns = manifest.get("derived_columns") or []
                row.invalid_sample = manifest.get("invalid_sample") or []
                row.overall_summary = manifest.get("overall_summary") or {}
                row.error_message = manifest.get("error_message")
            db.commit()
    except Exception:
        pass


def save_dataset_stats(
    dataset_id: str,
    campaign_rows: list[dict[str, Any]],
    daily_rows: list[dict[str, Any]],
) -> None:
    """Persist pre-aggregated campaign and daily stats to disk and bulk COPY into PostgreSQL."""
    ds_dir = _dataset_dir(dataset_id)
    ds_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(
        ds_dir / "stats.json",
        {"campaigns": campaign_rows, "daily": daily_rows},
    )

    try:
        did = uuid.UUID(dataset_id)
        with SessionLocal() as db:
            # Clear prior stats for idempotency if re-processed
            db.execute(delete(DatasetCampaignStat).where(DatasetCampaignStat.dataset_id == did))
            db.execute(delete(DatasetDailyStat).where(DatasetDailyStat.dataset_id == did))
            db.commit()
            copy_dataset_campaign_stats(db, did, campaign_rows)
            copy_dataset_daily_stats(db, did, daily_rows)
    except Exception:
        pass


# Import models lazily to avoid circular imports in helper
from app.models import DatasetCampaignStat, DatasetDailyStat  # noqa: E402


def _verify_dataset_tenant(manifest: dict[str, Any], business_id: uuid.UUID | None) -> None:
    expected = manifest.get("business_id")
    if expected is not None and business_id is not None and str(business_id) != expected:
        raise UploadError("Dataset not found.", status_code=404)


def load_dataset_manifest(dataset_id: str, business_id: uuid.UUID | None = None) -> dict[str, Any]:
    ds_dir = _dataset_dir(dataset_id)
    manifest_file = ds_dir / "manifest.json"
    if manifest_file.exists():
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        _verify_dataset_tenant(manifest, business_id)
        return manifest

    try:
        did = uuid.UUID(dataset_id)
        with SessionLocal() as db:
            row = db.scalar(select(Dataset).where(Dataset.id == did))
            if row is not None:
                if row.business_id and business_id and row.business_id != business_id:
                    raise UploadError("Dataset not found.", status_code=404)
                return {
                    "dataset_id": str(row.id),
                    "business_id": str(row.business_id) if row.business_id else None,
                    "filename": row.filename,
                    "file_format": row.file_format,
                    "file_size_bytes": row.file_size_bytes,
                    "storage_path": row.storage_path,
                    "status": row.status,
                    "progress_pct": row.progress_pct,
                    "progress_stage": row.progress_stage,
                    "row_count": row.row_count,
                    "valid_row_count": row.valid_row_count,
                    "invalid_row_count": row.invalid_row_count,
                    "campaign_count": row.campaign_count,
                    "date_start": row.date_start.isoformat() if row.date_start else None,
                    "date_end": row.date_end.isoformat() if row.date_end else None,
                    "column_mapping": row.column_mapping,
                    "ignored_columns": row.ignored_columns,
                    "derived_columns": row.derived_columns,
                    "invalid_sample": row.invalid_sample,
                    "overall_summary": row.overall_summary,
                    "error_message": row.error_message,
                    "created_at": row.created_at.isoformat(),
                }
    except UploadError:
        raise
    except Exception:
        pass
    raise UploadError("Dataset not found.", status_code=404)


def load_dataset_stats(
    dataset_id: str, business_id: uuid.UUID | None = None
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Load (manifest, campaign_rows, daily_rows) for a ready dataset."""
    manifest = load_dataset_manifest(dataset_id, business_id=business_id)
    if manifest["status"] != "ready":
        raise UploadError(
            f"Dataset is not ready (status: {manifest['status']}).",
            status_code=409,
            detail={"message": f"Dataset is {manifest['status']}.", "status": manifest["status"], "error": manifest.get("error_message")},
        )

    # Prefer PostgreSQL indexed stats when available
    try:
        did = uuid.UUID(dataset_id)
        with SessionLocal() as db:
            c_rows, d_rows = load_all_dataset_stats_pg(db, did)
            if c_rows or d_rows:
                campaigns = [
                    {
                        "campaign": r.campaign,
                        "spend": float(r.spend),
                        "impressions": int(r.impressions),
                        "clicks": int(r.clicks),
                        "conversions": int(r.conversions),
                        "revenue": float(r.revenue),
                        "budget": _json_safe_float(r.budget),
                        "last_date": r.last_date.isoformat(),
                        "active_days": int(r.active_days),
                        "momentum_pct": _json_safe_float(r.momentum_pct),
                        "conversion_change_pct": _json_safe_float(r.conversion_change_pct),
                        "ctr_change_pct": _json_safe_float(r.ctr_change_pct),
                        "early_conversions_per_day": _json_safe_float(r.early_conversions_per_day),
                    }
                    for r in c_rows
                ]
                daily = [
                    {
                        "date": r.metric_date.isoformat(),
                        "spend": float(r.spend),
                        "impressions": int(r.impressions),
                        "clicks": int(r.clicks),
                        "conversions": int(r.conversions),
                        "revenue": float(r.revenue),
                    }
                    for r in d_rows
                ]
                return manifest, campaigns, daily
    except Exception:
        pass

    ds_dir = _dataset_dir(dataset_id)
    stats_file = ds_dir / "stats.json"
    if not stats_file.exists():
        raise UploadError("Dataset statistics are missing on disk.", status_code=500)
    stats = json.loads(stats_file.read_text(encoding="utf-8"))
    return manifest, stats.get("campaigns", []), stats.get("daily", [])


def list_datasets(business_id: uuid.UUID | None = None, limit: int = 50) -> list[dict[str, Any]]:
    _, datasets_dir, _ = ensure_storage_dirs()
    items: list[dict[str, Any]] = []
    for child in datasets_dir.iterdir():
        if not child.is_dir():
            continue
        mf = child / "manifest.json"
        if not mf.exists():
            continue
        try:
            m = json.loads(mf.read_text(encoding="utf-8"))
            if business_id is not None and m.get("business_id") not in (None, str(business_id)):
                continue
            items.append({
                "dataset_id": m["dataset_id"],
                "filename": m["filename"],
                "file_format": m["file_format"],
                "file_size_bytes": m.get("file_size_bytes", 0),
                "status": m["status"],
                "valid_row_count": m.get("valid_row_count", 0),
                "campaign_count": m.get("campaign_count", 0),
                "date_start": m.get("date_start"),
                "date_end": m.get("date_end"),
                "created_at": m.get("created_at"),
            })
        except Exception:
            continue
    items.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    return items[:limit]


def query_dataset_campaigns(
    dataset_id: str,
    *,
    business_id: uuid.UUID | None = None,
    search: str | None = None,
    sort: str = "spend",
    direction: str = "desc",
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    manifest = load_dataset_manifest(dataset_id, business_id=business_id)
    if manifest["status"] != "ready":
        raise UploadError(f"Dataset is {manifest['status']}.", status_code=409)
    page = max(1, page)
    page_size = min(max(1, page_size), 500)
    skip = (page - 1) * page_size

    try:
        did = uuid.UUID(dataset_id)
        with SessionLocal() as db:
            rows, total = query_dataset_campaigns_pg(
                db, did, search=search, sort=sort,
                direction="asc" if direction == "asc" else "desc",
                skip=skip, limit=page_size,
            )
            if total > 0 or not (_dataset_dir(dataset_id) / "stats.json").exists():
                return {
                    "dataset_id": dataset_id,
                    "page": page,
                    "page_size": page_size,
                    "total": total,
                    "items": [
                        {
                            "campaign": r.campaign,
                            "spend": float(r.spend),
                            "impressions": int(r.impressions),
                            "clicks": int(r.clicks),
                            "conversions": int(r.conversions),
                            "revenue": float(r.revenue),
                            "budget": _json_safe_float(r.budget),
                            "last_date": r.last_date.isoformat(),
                            "active_days": int(r.active_days),
                        }
                        for r in rows
                    ],
                }
    except ValueError as exc:
        raise UploadError(str(exc), status_code=422) from exc
    except Exception:
        pass

    _, campaigns, _ = load_dataset_stats(dataset_id, business_id=business_id)
    if search and search.strip():
        needle = search.strip().lower()
        campaigns = [c for c in campaigns if needle in c["campaign"].lower()]
    allowed = {"spend", "revenue", "conversions", "clicks", "impressions", "campaign"}
    if sort not in allowed:
        raise UploadError(f"Unsupported sort field. Allowed: {', '.join(sorted(allowed))}", status_code=422)
    campaigns = sorted(campaigns, key=lambda c: c[sort], reverse=(direction != "asc"))
    total = len(campaigns)
    return {
        "dataset_id": dataset_id,
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": campaigns[skip : skip + page_size],
    }


def query_dataset_records_paginated(
    dataset_id: str,
    *,
    business_id: uuid.UUID | None = None,
    page: int = 1,
    page_size: int = 100,
    campaign: str | None = None,
) -> dict[str, Any]:
    """Stream paginated rows from the on-disk CSV/JSON without loading the full dataset into RAM."""
    manifest = load_dataset_manifest(dataset_id, business_id=business_id)
    if manifest["status"] != "ready":
        raise UploadError(f"Dataset is {manifest['status']}.", status_code=409)
    page = max(1, page)
    page_size = min(max(1, page_size), 500)
    offset = (page - 1) * page_size
    source_path = Path(manifest["storage_path"])
    if not source_path.exists():
        raise UploadError("Dataset source file is missing on disk.", status_code=404)

    if manifest["file_format"] == "json":
        ds_dir = _dataset_dir(dataset_id)
        norm_json = ds_dir / "records.json"
        rows = json.loads((norm_json if norm_json.exists() else source_path).read_text(encoding="utf-8"))
        if isinstance(rows, dict):
            rows = rows.get("data", rows.get("records", []))
        if campaign:
            rows = [r for r in rows if r.get("campaign") == campaign]
        return {
            "dataset_id": dataset_id,
            "page": page,
            "page_size": page_size,
            "total": len(rows),
            "items": rows[offset : offset + page_size],
        }

    # CSV: stream via DuckDB with memory limits and LIMIT/OFFSET
    from app.services.dataset_processor import query_csv_records_page

    return query_csv_records_page(
        source_path=source_path,
        dataset_id=dataset_id,
        mapping=manifest.get("column_mapping") or {},
        total_valid=int(manifest.get("valid_row_count", 0)),
        page=page,
        page_size=page_size,
        campaign=campaign,
    )


def delete_dataset(dataset_id: str, business_id: uuid.UUID | None = None) -> dict[str, Any]:
    load_dataset_manifest(dataset_id, business_id=business_id)
    ds_dir = _dataset_dir(dataset_id)
    try:
        did = uuid.UUID(dataset_id)
        with SessionLocal() as db:
            db.execute(delete(Dataset).where(Dataset.id == did))
            db.commit()
    except Exception:
        pass
    shutil.rmtree(ds_dir, ignore_errors=True)
    return {"dataset_id": dataset_id, "deleted": True}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
