from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import APIRouter, File, HTTPException, Query, UploadFile, status
from pydantic import ValidationError

from app.api.deps import OptionalBusinessId
from app.core.config import settings
from app.schemas.marketing import AnalyticsRequest, MarketingRecord, ScenarioRequest
from app.services.dataset_processor import DatasetValidationError, process_dataset_file
from app.services.dataset_store import load_dataset_stats, query_dataset_records_paginated
from app.services.failure_detection import detect_failures_from_stats
from app.services.marketing_analytics import (
    detect_failures, detect_opportunities, simulate_budget, simulate_budget_from_campaigns,
    summarize, summarize_from_stats,
)
from app.services.opportunity_detection import detect_opportunities_from_stats
from app.services.upload_manager import (
    STREAM_BUFFER_BYTES, UploadError, check_storage_capacity, ensure_storage_dirs,
    safe_child_path, sanitize_filename,
)

router = APIRouter()
MAX_UPLOAD_MB = settings.MAX_UPLOAD_MB
MAX_UPLOAD_BYTES = settings.max_upload_bytes
MAX_RECORDS = settings.MAX_UPLOAD_RECORDS
SAMPLE_DATA_PATH = Path(__file__).resolve().parents[3] / "data" / "sample_marketing_data.csv"


def _validate_rows(raw_rows: Any) -> list[dict[str, Any]]:
    if isinstance(raw_rows, dict):
        raw_rows = raw_rows.get("data", raw_rows.get("records"))
    if not isinstance(raw_rows, list):
        raise HTTPException(status_code=422, detail="JSON must be an array of records or an object with a 'data'/'records' array.")
    if not raw_rows:
        raise HTTPException(status_code=422, detail="The uploaded dataset contains no records.")
    if MAX_RECORDS > 0 and len(raw_rows) > MAX_RECORDS:
        raise HTTPException(status_code=413, detail=f"Maximum supported record count is {MAX_RECORDS:,}.")
    valid, errors = [], []
    for i, row in enumerate(raw_rows):
        try:
            valid.append(MarketingRecord.model_validate(row).model_dump(mode="json"))
        except ValidationError as exc:
            errors.append({"row": i + 1, "errors": exc.errors(include_url=False)})
    if errors:
        raise HTTPException(status_code=422, detail={"message": f"{len(errors)} row(s) failed validation; no data was processed.", "invalid_rows": errors[:100], "errors_truncated": len(errors) > 100})
    return valid


@router.post("/ingest", status_code=status.HTTP_200_OK)
async def ingest_marketing_data(
    business_id: OptionalBusinessId,
    file: UploadFile = File(...),
    include_records: bool = Query(False, description="Also return the validated rows (capped for large files) so a client can reuse them."),
    skip_invalid_rows: bool = Query(False, description="Skip invalid rows instead of failing the upload."),
):
    """Stream CSV or JSON marketing records to disk, validate, persist dataset_id, and return analytics."""
    try:
        clean_name, ext = sanitize_filename(file.filename)
        check_storage_capacity(0)
    except UploadError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    dataset_id = str(uuid.uuid4())
    _, datasets_dir, _ = ensure_storage_dirs()
    ds_dir = safe_child_path(datasets_dir, dataset_id)
    ds_dir.mkdir(parents=True, exist_ok=True)
    source_path = safe_child_path(ds_dir, f"source{ext}")

    total_written = 0
    try:
        with open(source_path, "wb") as out:
            while True:
                chunk = await file.read(STREAM_BUFFER_BYTES)
                if not chunk:
                    break
                total_written += len(chunk)
                if total_written > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail=f"Upload exceeds the {MAX_UPLOAD_MB} MB limit.")
                out.write(chunk)
        if total_written == 0:
            raise HTTPException(status_code=422, detail="Uploaded file is empty.")

        check_storage_capacity(total_written)
        manifest = process_dataset_file(
            dataset_id=dataset_id,
            source_path=source_path,
            filename=clean_name,
            file_format=ext.lstrip("."),
            business_id=str(business_id) if business_id else None,
            skip_invalid_rows=skip_invalid_rows,
        )
    except HTTPException:
        shutil.rmtree(ds_dir, ignore_errors=True)
        raise
    except UploadError as exc:
        shutil.rmtree(ds_dir, ignore_errors=True)
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except DatasetValidationError as exc:
        shutil.rmtree(ds_dir, ignore_errors=True)
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except Exception:
        shutil.rmtree(ds_dir, ignore_errors=True)
        raise

    _, campaigns, daily = load_dataset_stats(dataset_id, business_id=business_id)
    analytics = summarize_from_stats(manifest["overall_summary"], campaigns, daily)
    result: dict[str, Any] = {
        "dataset_id": dataset_id,
        "filename": clean_name,
        "validated_records": manifest["valid_row_count"],
        "invalid_records": manifest["invalid_row_count"],
        "date_range": {"start": manifest["date_start"], "end": manifest["date_end"]} if manifest["date_start"] else None,
        "column_mapping": manifest.get("column_mapping", {}),
        "ignored_columns": manifest.get("ignored_columns", []),
        "derived": manifest.get("derived_columns", []),
        "analytics": analytics,
    }
    if include_records:
        if manifest["valid_row_count"] <= settings.MAX_INLINE_RESPONSE_RECORDS:
            page = query_dataset_records_paginated(
                dataset_id, business_id=business_id, page=1, page_size=max(1, manifest["valid_row_count"])
            ) if manifest["valid_row_count"] <= 500 else None
            if page is not None:
                result["records"] = page["items"]
            else:
                # Stream up to MAX_INLINE_RESPONSE_RECORDS in 500-row pages
                items: list[dict[str, Any]] = []
                p = 1
                while len(items) < manifest["valid_row_count"]:
                    pg = query_dataset_records_paginated(dataset_id, business_id=business_id, page=p, page_size=500)
                    if not pg["items"]:
                        break
                    items.extend(pg["items"])
                    p += 1
                result["records"] = items
        else:
            result["records_omitted"] = True
    return result


@router.get("/sample-data")
def marketing_sample_data():
    """A 28-day, 6-campaign demo dataset, validated exactly like an upload."""
    if not SAMPLE_DATA_PATH.exists():
        raise HTTPException(status_code=404, detail="Sample dataset is not installed on this server.")
    df = pd.read_csv(SAMPLE_DATA_PATH)
    records = _validate_rows(df.astype(object).where(pd.notna(df), None).to_dict(orient="records"))
    return {"filename": SAMPLE_DATA_PATH.name, "validated_records": len(records), "records": records}


@router.post("/summary")
def marketing_summary(payload: AnalyticsRequest, business_id: OptionalBusinessId):
    if payload.dataset_id:
        try:
            manifest, campaigns, daily = load_dataset_stats(payload.dataset_id, business_id=business_id)
            return summarize_from_stats(manifest["overall_summary"], campaigns, daily)
        except UploadError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return summarize([r.model_dump(mode="json") for r in payload.records])


@router.post("/opportunities")
def marketing_opportunities(payload: AnalyticsRequest, business_id: OptionalBusinessId):
    """Module 1: ranked growth opportunities with evidence, confidence and a concrete recommendation each."""
    if payload.dataset_id:
        try:
            manifest, campaigns, daily = load_dataset_stats(payload.dataset_id, business_id=business_id)
            return detect_opportunities_from_stats(manifest["overall_summary"], campaigns, daily)
        except UploadError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return detect_opportunities([r.model_dump(mode="json") for r in payload.records])


@router.post("/failures")
def marketing_failures(payload: AnalyticsRequest, business_id: OptionalBusinessId):
    """Module 2: underperforming campaigns with a diagnosis, money at risk, a corrective strategy and a reallocation plan."""
    if payload.dataset_id:
        try:
            manifest, campaigns, daily = load_dataset_stats(payload.dataset_id, business_id=business_id)
            return detect_failures_from_stats(manifest["overall_summary"], campaigns, daily)
        except UploadError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return detect_failures([r.model_dump(mode="json") for r in payload.records])


@router.post("/scenario")
def marketing_scenario(payload: ScenarioRequest, business_id: OptionalBusinessId):
    try:
        if payload.dataset_id:
            manifest, campaigns, daily = load_dataset_stats(payload.dataset_id, business_id=business_id)
            summary = summarize_from_stats(manifest["overall_summary"], campaigns, daily)
            return simulate_budget_from_campaigns(
                summary["campaigns"], payload.total_budget, payload.strategy, payload.max_change_pct
            )
        return simulate_budget([r.model_dump(mode="json") for r in payload.records], payload.total_budget, payload.strategy, payload.max_change_pct)
    except UploadError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
