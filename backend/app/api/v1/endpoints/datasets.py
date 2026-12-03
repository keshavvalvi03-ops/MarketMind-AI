"""Dataset status, cancellation, summary, and paginated query endpoints."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import OptionalBusinessId
from app.services.dataset_processor import cancel_dataset_job
from app.services.dataset_store import (
    delete_dataset, list_datasets, load_dataset_manifest, load_dataset_stats,
    query_dataset_campaigns, query_dataset_records_paginated,
)
from app.services.marketing_analytics import summarize_from_stats
from app.services.upload_manager import UploadError

router = APIRouter()


def _raise_http(exc: UploadError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("", status_code=status.HTTP_200_OK)
def datasets_list(
    business_id: OptionalBusinessId,
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    return {"items": list_datasets(business_id=business_id, limit=limit)}


@router.get("/{dataset_id}", status_code=status.HTTP_200_OK)
def dataset_detail(dataset_id: str, business_id: OptionalBusinessId) -> dict[str, Any]:
    try:
        manifest = load_dataset_manifest(dataset_id, business_id=business_id)
        analytics = None
        if manifest["status"] == "ready":
            _, campaigns, daily = load_dataset_stats(dataset_id, business_id=business_id)
            analytics = summarize_from_stats(manifest["overall_summary"], campaigns, daily)
        return {
            "dataset_id": manifest["dataset_id"],
            "filename": manifest["filename"],
            "file_format": manifest["file_format"],
            "file_size_bytes": manifest.get("file_size_bytes", 0),
            "status": manifest["status"],
            "progress_pct": manifest.get("progress_pct", 0),
            "progress_stage": manifest.get("progress_stage", ""),
            "validated_records": manifest.get("valid_row_count", 0),
            "invalid_records": manifest.get("invalid_row_count", 0),
            "campaign_count": manifest.get("campaign_count", 0),
            "date_range": (
                {"start": manifest["date_start"], "end": manifest["date_end"]}
                if manifest.get("date_start")
                else None
            ),
            "column_mapping": manifest.get("column_mapping", {}),
            "ignored_columns": manifest.get("ignored_columns", []),
            "derived": manifest.get("derived_columns", []),
            "analytics": analytics,
            "error_message": manifest.get("error_message"),
        }
    except UploadError as exc:
        _raise_http(exc)


@router.get("/{dataset_id}/status", status_code=status.HTTP_200_OK)
def dataset_status(dataset_id: str, business_id: OptionalBusinessId) -> dict[str, Any]:
    try:
        m = load_dataset_manifest(dataset_id, business_id=business_id)
        analytics = None
        if m["status"] == "ready":
            _, campaigns, daily = load_dataset_stats(dataset_id, business_id=business_id)
            analytics = summarize_from_stats(m["overall_summary"], campaigns, daily)
        return {
            "dataset_id": m["dataset_id"],
            "filename": m["filename"],
            "status": m["status"],
            "progress_pct": m.get("progress_pct", 0),
            "progress_stage": m.get("progress_stage", ""),
            "validated_records": m.get("valid_row_count", 0),
            "invalid_records": m.get("invalid_row_count", 0),
            "campaign_count": m.get("campaign_count", 0),
            "date_range": (
                {"start": m["date_start"], "end": m["date_end"]}
                if m.get("date_start")
                else None
            ),
            "column_mapping": m.get("column_mapping", {}),
            "ignored_columns": m.get("ignored_columns", []),
            "derived": m.get("derived_columns", []),
            "invalid_rows": m.get("invalid_sample", []),
            "missing_columns": m.get("missing_columns", []),
            "found_columns": m.get("found_columns", []),
            "error_message": m.get("error_message"),
            "analytics": analytics,
        }
    except UploadError as exc:
        _raise_http(exc)


@router.post("/{dataset_id}/cancel", status_code=status.HTTP_200_OK)
def dataset_cancel(dataset_id: str, business_id: OptionalBusinessId) -> dict[str, Any]:
    try:
        m = load_dataset_manifest(dataset_id, business_id=business_id)
        if m["status"] in {"ready", "failed", "cancelled"}:
            return {"dataset_id": dataset_id, "status": m["status"]}
        interrupted = cancel_dataset_job(dataset_id)
        return {"dataset_id": dataset_id, "status": "cancelling" if interrupted else "cancelled"}
    except UploadError as exc:
        _raise_http(exc)


@router.get("/{dataset_id}/campaigns", status_code=status.HTTP_200_OK)
def dataset_campaigns(
    dataset_id: str,
    business_id: OptionalBusinessId,
    search: str | None = Query(default=None, max_length=120),
    sort: str = Query(default="spend"),
    direction: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    try:
        return query_dataset_campaigns(
            dataset_id,
            business_id=business_id,
            search=search,
            sort=sort,
            direction=direction,
            page=page,
            page_size=page_size,
        )
    except UploadError as exc:
        _raise_http(exc)


@router.get("/{dataset_id}/records", status_code=status.HTTP_200_OK)
def dataset_records(
    dataset_id: str,
    business_id: OptionalBusinessId,
    campaign: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    try:
        return query_dataset_records_paginated(
            dataset_id,
            business_id=business_id,
            page=page,
            page_size=page_size,
            campaign=campaign,
        )
    except UploadError as exc:
        _raise_http(exc)


@router.delete("/{dataset_id}", status_code=status.HTTP_200_OK)
def dataset_delete(dataset_id: str, business_id: OptionalBusinessId) -> dict[str, Any]:
    try:
        return delete_dataset(dataset_id, business_id=business_id)
    except UploadError as exc:
        _raise_http(exc)
