"""Chunked, resumable large-file upload endpoints (supports up to 30 GiB)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from app.api.deps import OptionalBusinessId
from app.services.dataset_processor import run_dataset_job_background
from app.services.dataset_store import save_dataset_manifest, utc_now_iso
from app.services.upload_manager import (
    UploadError, cancel_upload, complete_upload, get_upload_status, init_upload, write_chunk_stream,
)

router = APIRouter()


class UploadInitRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    file_size: int = Field(gt=0)
    chunk_size: int | None = Field(default=None, ge=65536, le=64 * 1024 * 1024)
    file_fingerprint: str | None = Field(default=None, max_length=255)
    sha256: str | None = Field(default=None, min_length=64, max_length=64)
    skip_invalid_rows: bool = False


class UploadCompleteRequest(BaseModel):
    sha256: str | None = Field(default=None, min_length=64, max_length=64)
    background: bool = True


def _raise_http(exc: UploadError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/init", status_code=status.HTTP_200_OK)
def upload_init(payload: UploadInitRequest, business_id: OptionalBusinessId) -> dict[str, Any]:
    """Create or resume a chunked upload session after validating limits and free disk space."""
    try:
        return init_upload(
            filename=payload.filename,
            file_size=payload.file_size,
            chunk_size=payload.chunk_size,
            business_id=business_id,
            file_fingerprint=payload.file_fingerprint,
            sha256=payload.sha256,
            skip_invalid_rows=payload.skip_invalid_rows,
        )
    except UploadError as exc:
        _raise_http(exc)


@router.put("/{upload_id}/chunks/{chunk_index}", status_code=status.HTTP_200_OK)
@router.post("/{upload_id}/chunks/{chunk_index}", status_code=status.HTTP_200_OK)
async def upload_chunk(
    upload_id: str,
    chunk_index: int,
    request: Request,
    business_id: OptionalBusinessId,
    x_chunk_sha256: str | None = Header(default=None, alias="X-Chunk-SHA256"),
) -> dict[str, Any]:
    """Stream a single file chunk directly to disk. Idempotent on duplicate chunk_index."""
    try:
        return await write_chunk_stream(
            upload_id,
            chunk_index,
            request.stream(),
            business_id=business_id,
            expected_sha256=x_chunk_sha256,
        )
    except UploadError as exc:
        _raise_http(exc)


@router.get("/{upload_id}/status", status_code=status.HTTP_200_OK)
def upload_status(upload_id: str, business_id: OptionalBusinessId) -> dict[str, Any]:
    try:
        return get_upload_status(upload_id, business_id=business_id)
    except UploadError as exc:
        _raise_http(exc)


@router.post("/{upload_id}/complete", status_code=status.HTTP_202_ACCEPTED)
def upload_complete(
    upload_id: str,
    background_tasks: BackgroundTasks,
    business_id: OptionalBusinessId,
    payload: UploadCompleteRequest | None = None,
    sync: bool = Query(False, description="Process synchronously (recommended only for small files/tests)."),
) -> dict[str, Any]:
    """Finalize chunked upload, verify integrity, and start out-of-core CSV processing."""
    try:
        meta, final_path = complete_upload(
            upload_id,
            business_id=business_id,
            expected_sha256=payload.sha256 if payload else None,
        )
    except UploadError as exc:
        _raise_http(exc)

    dataset_id = meta["dataset_id"]
    file_format = meta["ext"].lstrip(".")
    bid_str = str(business_id) if business_id else meta.get("business_id")
    skip_invalid = bool(meta.get("skip_invalid_rows", False))

    manifest = {
        "dataset_id": dataset_id,
        "business_id": bid_str,
        "filename": meta["filename"],
        "file_format": file_format,
        "file_size_bytes": final_path.stat().st_size if final_path.exists() else meta["file_size"],
        "storage_path": str(final_path),
        "status": "queued",
        "progress_pct": 0,
        "progress_stage": "Queued for processing",
        "row_count": 0,
        "valid_row_count": 0,
        "invalid_row_count": 0,
        "campaign_count": 0,
        "date_start": None,
        "date_end": None,
        "column_mapping": {},
        "ignored_columns": [],
        "derived_columns": [],
        "invalid_sample": [],
        "overall_summary": {},
        "error_message": None,
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
    }
    save_dataset_manifest(manifest)

    if sync or (payload is not None and not payload.background):
        from app.services.dataset_processor import DatasetValidationError, process_dataset_file

        try:
            done = process_dataset_file(
                dataset_id=dataset_id,
                source_path=final_path,
                filename=meta["filename"],
                file_format=file_format,
                business_id=bid_str,
                skip_invalid_rows=skip_invalid,
            )
            return {
                "dataset_id": dataset_id,
                "upload_id": upload_id,
                "status": done["status"],
                "filename": done["filename"],
                "validated_records": done["valid_row_count"],
                "date_range": {"start": done["date_start"], "end": done["date_end"]} if done["date_start"] else None,
            }
        except DatasetValidationError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    background_tasks.add_task(
        run_dataset_job_background,
        dataset_id=dataset_id,
        source_path=final_path,
        filename=meta["filename"],
        file_format=file_format,
        business_id=bid_str,
        skip_invalid_rows=skip_invalid,
    )
    return {
        "dataset_id": dataset_id,
        "upload_id": upload_id,
        "status": "queued",
        "filename": meta["filename"],
        "progress_pct": 0,
        "progress_stage": "Queued for processing",
    }


@router.delete("/{upload_id}", status_code=status.HTTP_200_OK)
def upload_cancel(upload_id: str, business_id: OptionalBusinessId) -> dict[str, Any]:
    try:
        return cancel_upload(upload_id, business_id=business_id)
    except UploadError as exc:
        _raise_http(exc)
