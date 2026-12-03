"""Memory-safe, resumable chunked upload manager and storage security guardrails."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, AsyncIterator

from sqlalchemy import select

from app.core.config import settings
from app.db.session import SessionLocal
from app.models import UploadSession

ALLOWED_EXTENSIONS = {".csv", ".json"}
STREAM_BUFFER_BYTES = 1024 * 1024  # 1 MiB streaming buffer

_UPLOAD_LOCKS: dict[str, threading.Lock] = {}
_GLOBAL_LOCK = threading.Lock()


class UploadError(Exception):
    def __init__(self, message: str, status_code: int = 400, detail: Any = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.detail = detail if detail is not None else message


class InsufficientStorageError(UploadError):
    def __init__(self, message: str):
        super().__init__(message, status_code=507)


def _get_lock(upload_id: str) -> threading.Lock:
    with _GLOBAL_LOCK:
        lock = _UPLOAD_LOCKS.get(upload_id)
        if lock is None:
            lock = threading.Lock()
            _UPLOAD_LOCKS[upload_id] = lock
        return lock


def ensure_storage_dirs() -> tuple[Path, Path, Path]:
    """Ensure upload, dataset, and temp directories exist."""
    uploads_dir = (settings.storage_path / "uploads").resolve()
    datasets_dir = (settings.storage_path / "datasets").resolve()
    temp_dir = settings.temp_path.resolve()
    for d in (settings.storage_path, uploads_dir, datasets_dir, temp_dir):
        d.mkdir(parents=True, exist_ok=True)
    return uploads_dir, datasets_dir, temp_dir


def safe_child_path(base: Path, *parts: str) -> Path:
    """Resolve child path and prevent directory traversal outside `base`."""
    resolved_base = base.resolve()
    target = (resolved_base / Path(*parts)).resolve()
    if target != resolved_base and not target.is_relative_to(resolved_base):
        raise UploadError("Invalid storage path.", status_code=400)
    return target


def sanitize_filename(filename: str | None) -> tuple[str, str]:
    """Validate and sanitize an uploaded filename, returning (clean_name, extension)."""
    if not filename:
        raise UploadError("Filename is required.", status_code=422)
    if "\x00" in filename:
        raise UploadError("Invalid filename.", status_code=422)
    # Strip any directory components (Windows or POSIX)
    base = filename.replace("\\", "/").split("/")[-1].strip()
    if not base or base in {".", ".."} or ".." in base:
        raise UploadError("Invalid filename.", status_code=422)
    clean = re.sub(r"[\x00-\x1f\x7f<>:\"|?*]", "_", base)
    ext = Path(clean).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadError("Only .csv and .json files are supported.", status_code=415)
    if len(clean) > 250:
        clean = clean[: 250 - len(ext)] + ext
    return clean, ext


def _dir_size_bytes(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for root, _, files in os.walk(path):
        for fname in files:
            try:
                total += (Path(root) / fname).stat().st_size
            except OSError:
                pass
    return total


def check_storage_capacity(required_bytes: int, exclude_upload_id: str | None = None) -> None:
    """Verify free disk space and configured storage quota before accepting an upload."""
    uploads_dir, datasets_dir, _ = ensure_storage_dirs()
    usage = shutil.disk_usage(settings.storage_path)
    min_needed = required_bytes + settings.min_free_disk_bytes
    if usage.free < min_needed:
        free_mb = usage.free / (1024 * 1024)
        req_mb = min_needed / (1024 * 1024)
        raise InsufficientStorageError(
            f"Insufficient disk space: {free_mb:,.1f} MB free, need at least {req_mb:,.1f} MB "
            f"(file size + {settings.MIN_FREE_DISK_MB} MB safety reserve)."
        )

    used_bytes = _dir_size_bytes(datasets_dir)
    if uploads_dir.exists():
        for child in uploads_dir.iterdir():
            if child.is_dir() and child.name != exclude_upload_id:
                meta_file = child / "session.json"
                if meta_file.exists():
                    try:
                        meta = json.loads(meta_file.read_text(encoding="utf-8"))
                        if meta.get("status") in {"pending", "assembling"}:
                            used_bytes += int(meta.get("file_size", 0))
                            continue
                    except Exception:
                        pass
                used_bytes += _dir_size_bytes(child)

    if used_bytes + required_bytes > settings.storage_quota_bytes:
        raise InsufficientStorageError(
            f"Storage quota exceeded ({settings.STORAGE_QUOTA_GB:.1f} GB limit). "
            "Delete unused datasets or incomplete uploads before uploading more data."
        )


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _session_path(upload_id: str) -> Path:
    try:
        uid = str(uuid.UUID(upload_id))
    except ValueError as exc:
        raise UploadError("Invalid upload_id.", status_code=422) from exc
    uploads_dir, _, _ = ensure_storage_dirs()
    return safe_child_path(uploads_dir, uid)


def _load_session(upload_id: str) -> dict[str, Any]:
    sdir = _session_path(upload_id)
    meta_file = sdir / "session.json"
    if not meta_file.exists():
        raise UploadError("Upload session not found or expired.", status_code=404)
    try:
        return json.loads(meta_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise UploadError("Upload session metadata is corrupted.", status_code=500) from exc


def _sync_session_db(meta: dict[str, Any]) -> None:
    """Best-effort sync of upload session metadata to PostgreSQL."""
    try:
        uid = uuid.UUID(meta["upload_id"])
        bid = uuid.UUID(meta["business_id"]) if meta.get("business_id") else None
        did = uuid.UUID(meta["dataset_id"]) if meta.get("dataset_id") else None
        expires = datetime.fromisoformat(meta["expires_at"])
        with SessionLocal() as db:
            row = db.scalar(select(UploadSession).where(UploadSession.id == uid))
            if row is None:
                row = UploadSession(
                    id=uid,
                    business_id=bid,
                    filename=meta["filename"],
                    file_size=int(meta["file_size"]),
                    chunk_size=int(meta["chunk_size"]),
                    total_chunks=int(meta["total_chunks"]),
                    received_chunks=list(meta.get("received_chunks", [])),
                    file_fingerprint=meta.get("file_fingerprint"),
                    sha256=meta.get("sha256"),
                    skip_invalid_rows=bool(meta.get("skip_invalid_rows", False)),
                    storage_path=meta["storage_path"],
                    status=meta["status"],
                    dataset_id=did,
                    expires_at=expires,
                )
                db.add(row)
            else:
                row.received_chunks = list(meta.get("received_chunks", []))
                row.status = meta["status"]
                row.dataset_id = did
                row.sha256 = meta.get("sha256")
            db.commit()
    except Exception:
        # Unit tests and offline mode run without PostgreSQL; disk metadata remains authoritative.
        pass


def cleanup_expired_uploads() -> int:
    """Remove expired incomplete upload directories safely."""
    uploads_dir, _, _ = ensure_storage_dirs()
    now = datetime.now(timezone.utc)
    removed = 0
    for child in list(uploads_dir.iterdir()):
        if not child.is_dir():
            continue
        meta_file = child / "session.json"
        should_delete = False
        if meta_file.exists():
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                expires = datetime.fromisoformat(meta["expires_at"])
                if meta.get("status") in {"cancelled", "expired", "completed"} or expires < now:
                    should_delete = True
                    if meta.get("status") == "pending" and expires < now:
                        meta["status"] = "expired"
                        _sync_session_db(meta)
            except Exception:
                should_delete = False
        else:
            # Orphan directory older than TTL
            try:
                mtime = datetime.fromtimestamp(child.stat().st_mtime, tz=timezone.utc)
                if now - mtime > timedelta(hours=settings.UPLOAD_TTL_HOURS):
                    should_delete = True
            except OSError:
                pass
        if should_delete:
            shutil.rmtree(child, ignore_errors=True)
            removed += 1
    return removed


def _find_resumable_session(
    fingerprint: str | None, file_size: int, business_id: str | None
) -> dict[str, Any] | None:
    if not fingerprint:
        return None
    uploads_dir, _, _ = ensure_storage_dirs()
    now = datetime.now(timezone.utc)
    for child in uploads_dir.iterdir():
        if not child.is_dir():
            continue
        meta_file = child / "session.json"
        if not meta_file.exists():
            continue
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            if (
                meta.get("status") == "pending"
                and meta.get("file_fingerprint") == fingerprint
                and int(meta.get("file_size", 0)) == file_size
                and meta.get("business_id") == business_id
                and datetime.fromisoformat(meta["expires_at"]) > now
            ):
                return meta
        except Exception:
            continue
    return None


def init_upload(
    *,
    filename: str,
    file_size: int,
    chunk_size: int | None = None,
    business_id: uuid.UUID | None = None,
    file_fingerprint: str | None = None,
    sha256: str | None = None,
    skip_invalid_rows: bool = False,
) -> dict[str, Any]:
    """Initialize or resume a chunked upload session after validating limits & disk space."""
    cleanup_expired_uploads()

    clean_name, ext = sanitize_filename(filename)
    if file_size <= 0:
        raise UploadError("Uploaded file is empty.", status_code=422)
    if file_size > settings.max_upload_bytes:
        raise UploadError(
            f"Upload size ({file_size / (1024 * 1024):,.1f} MB) exceeds the {settings.MAX_UPLOAD_MB:,} MB limit.",
            status_code=413,
        )

    bid_str = str(business_id) if business_id else None
    existing = _find_resumable_session(file_fingerprint, file_size, bid_str)
    if existing is not None:
        return _format_status(existing)

    effective_chunk = chunk_size or settings.upload_chunk_bytes
    if effective_chunk < 64 * 1024 or effective_chunk > 64 * 1024 * 1024:
        raise UploadError("chunk_size must be between 64 KiB and 64 MiB.", status_code=422)

    check_storage_capacity(file_size)

    upload_id = str(uuid.uuid4())
    uploads_dir, _, _ = ensure_storage_dirs()
    sdir = safe_child_path(uploads_dir, upload_id)
    sdir.mkdir(parents=True, exist_ok=True)
    payload_path = sdir / f"payload{ext}"
    payload_path.touch()

    total_chunks = max(1, math.ceil(file_size / effective_chunk))
    expires_at = datetime.now(timezone.utc) + timedelta(hours=settings.UPLOAD_TTL_HOURS)
    meta: dict[str, Any] = {
        "upload_id": upload_id,
        "business_id": bid_str,
        "filename": clean_name,
        "ext": ext,
        "file_size": int(file_size),
        "chunk_size": int(effective_chunk),
        "total_chunks": int(total_chunks),
        "received_chunks": [],
        "chunk_hashes": {},
        "bytes_received": 0,
        "file_fingerprint": file_fingerprint,
        "sha256": sha256,
        "skip_invalid_rows": bool(skip_invalid_rows),
        "storage_path": str(payload_path),
        "status": "pending",
        "dataset_id": None,
        "expires_at": expires_at.isoformat(),
    }
    _atomic_write_json(sdir / "session.json", meta)
    _sync_session_db(meta)
    return _format_status(meta)


def _format_status(meta: dict[str, Any]) -> dict[str, Any]:
    received = sorted(set(int(c) for c in meta.get("received_chunks", [])))
    return {
        "upload_id": meta["upload_id"],
        "filename": meta["filename"],
        "file_size": meta["file_size"],
        "chunk_size": meta["chunk_size"],
        "total_chunks": meta["total_chunks"],
        "uploaded_chunks": received,
        "bytes_received": int(meta.get("bytes_received", 0)),
        "status": meta["status"],
        "dataset_id": meta.get("dataset_id"),
        "max_upload_mb": settings.MAX_UPLOAD_MB,
    }


def get_upload_status(upload_id: str, business_id: uuid.UUID | None = None) -> dict[str, Any]:
    meta = _load_session(upload_id)
    _verify_tenant(meta, business_id)
    return _format_status(meta)


def _verify_tenant(meta: dict[str, Any], business_id: uuid.UUID | None) -> None:
    expected = meta.get("business_id")
    if expected is not None and business_id is not None and str(business_id) != expected:
        raise UploadError("Upload session not found.", status_code=404)


async def write_chunk_stream(
    upload_id: str,
    chunk_index: int,
    stream: AsyncIterator[bytes],
    *,
    business_id: uuid.UUID | None = None,
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    """Stream one uploaded chunk to disk without buffering the full upload in memory."""
    sdir = _session_path(upload_id)
    lock = _get_lock(upload_id)
    meta = _load_session(upload_id)
    _verify_tenant(meta, business_id)

    if meta["status"] != "pending":
        raise UploadError(f"Upload session is '{meta['status']}' and cannot accept chunks.", status_code=409)
    total_chunks = int(meta["total_chunks"])
    if chunk_index < 0 or chunk_index >= total_chunks:
        raise UploadError(f"chunk_index must be between 0 and {total_chunks - 1}.", status_code=422)

    chunk_size = int(meta["chunk_size"])
    file_size = int(meta["file_size"])
    offset = chunk_index * chunk_size
    expected_len = min(chunk_size, file_size - offset)

    # Idempotently handle duplicate chunks before doing disk I/O when already committed.
    with lock:
        meta = _load_session(upload_id)
        if chunk_index in meta["received_chunks"]:
            prev_hash = meta.get("chunk_hashes", {}).get(str(chunk_index))
            if expected_sha256 and prev_hash and expected_sha256.lower() != prev_hash.lower():
                raise UploadError("Duplicate chunk checksum mismatch.", status_code=409)
            # Drain stream cleanly so HTTP connection remains healthy
            async for _ in stream:
                pass
            return {**_format_status(meta), "chunk_index": chunk_index, "duplicate_ignored": True}

    # Stream chunk to a small temporary file first (max chunk_size, e.g. 16-64 MiB), verifying size & hash.
    tmp_chunk = sdir / f"chunk_{chunk_index}_{uuid.uuid4().hex[:8]}.tmp"
    hasher = hashlib.sha256()
    written = 0
    try:
        with open(tmp_chunk, "wb") as tf:
            async for piece in stream:
                if not piece:
                    continue
                written += len(piece)
                if written > expected_len:
                    raise UploadError(
                        f"Chunk {chunk_index} exceeds expected size ({expected_len} bytes).",
                        status_code=413,
                    )
                hasher.update(piece)
                tf.write(piece)
        if written != expected_len:
            raise UploadError(
                f"Incomplete chunk {chunk_index}: received {written} bytes, expected {expected_len} bytes.",
                status_code=422,
            )
        digest = hasher.hexdigest()
        if expected_sha256 and expected_sha256.lower() != digest.lower():
            raise UploadError(f"Chunk {chunk_index} SHA-256 checksum mismatch.", status_code=422)

        # Write verified chunk into exact offset of payload file under per-upload lock.
        payload_path = Path(meta["storage_path"])
        with lock:
            meta = _load_session(upload_id)
            if meta["status"] != "pending":
                raise UploadError("Upload session is no longer active.", status_code=409)
            if chunk_index in meta["received_chunks"]:
                return {**_format_status(meta), "chunk_index": chunk_index, "duplicate_ignored": True}

            mode = "r+b" if payload_path.exists() else "w+b"
            with open(payload_path, mode) as pf:
                pf.seek(offset)
                with open(tmp_chunk, "rb") as tf:
                    while True:
                        buf = tf.read(STREAM_BUFFER_BYTES)
                        if not buf:
                            break
                        pf.write(buf)
                pf.flush()

            meta["received_chunks"] = sorted(set(meta["received_chunks"]) | {chunk_index})
            meta.setdefault("chunk_hashes", {})[str(chunk_index)] = digest
            meta["bytes_received"] = sum(
                min(chunk_size, file_size - idx * chunk_size) for idx in meta["received_chunks"]
            )
            _atomic_write_json(sdir / "session.json", meta)
            _sync_session_db(meta)
            return {**_format_status(meta), "chunk_index": chunk_index, "duplicate_ignored": False}
    finally:
        tmp_chunk.unlink(missing_ok=True)


def complete_upload(
    upload_id: str,
    *,
    business_id: uuid.UUID | None = None,
    expected_sha256: str | None = None,
) -> tuple[dict[str, Any], Path]:
    """Finalize upload, verify completeness & integrity, and promote file to dataset storage."""
    sdir = _session_path(upload_id)
    lock = _get_lock(upload_id)
    with lock:
        meta = _load_session(upload_id)
        _verify_tenant(meta, business_id)
        if meta["status"] == "completed" and meta.get("dataset_id"):
            _, datasets_dir, _ = ensure_storage_dirs()
            target = safe_child_path(datasets_dir, meta["dataset_id"], f"source{meta['ext']}")
            return meta, target
        if meta["status"] != "pending":
            raise UploadError(f"Upload session cannot be completed in state '{meta['status']}'.", status_code=409)

        total_chunks = int(meta["total_chunks"])
        received = set(int(c) for c in meta["received_chunks"])
        missing = [i for i in range(total_chunks) if i not in received]
        if missing:
            raise UploadError(
                f"Upload incomplete: missing {len(missing)} chunk(s).",
                status_code=409,
                detail={"message": f"Upload incomplete: missing {len(missing)} chunk(s).", "missing_chunks": missing[:50]},
            )

        payload_path = Path(meta["storage_path"])
        if not payload_path.exists():
            raise UploadError("Uploaded file payload is missing on disk.", status_code=500)
        actual_size = payload_path.stat().st_size
        if actual_size != int(meta["file_size"]):
            raise UploadError(
                f"File size mismatch: expected {meta['file_size']} bytes, found {actual_size} bytes.",
                status_code=422,
            )

        sha_expected = expected_sha256 or meta.get("sha256")
        if sha_expected:
            hasher = hashlib.sha256()
            with open(payload_path, "rb") as pf:
                while True:
                    buf = pf.read(4 * STREAM_BUFFER_BYTES)
                    if not buf:
                        break
                    hasher.update(buf)
            if hasher.hexdigest().lower() != sha_expected.lower():
                raise UploadError("Complete file SHA-256 checksum mismatch.", status_code=422)

        dataset_id = str(uuid.uuid4())
        _, datasets_dir, _ = ensure_storage_dirs()
        ds_dir = safe_child_path(datasets_dir, dataset_id)
        ds_dir.mkdir(parents=True, exist_ok=True)
        final_path = safe_child_path(ds_dir, f"source{meta['ext']}")
        os.replace(payload_path, final_path)

        meta["status"] = "completed"
        meta["dataset_id"] = dataset_id
        _atomic_write_json(sdir / "session.json", meta)
        _sync_session_db(meta)

    shutil.rmtree(sdir, ignore_errors=True)
    with _GLOBAL_LOCK:
        _UPLOAD_LOCKS.pop(upload_id, None)
    return meta, final_path


def cancel_upload(upload_id: str, business_id: uuid.UUID | None = None) -> dict[str, Any]:
    sdir = _session_path(upload_id)
    lock = _get_lock(upload_id)
    with lock:
        meta = _load_session(upload_id)
        _verify_tenant(meta, business_id)
        meta["status"] = "cancelled"
        _atomic_write_json(sdir / "session.json", meta)
        _sync_session_db(meta)
    shutil.rmtree(sdir, ignore_errors=True)
    with _GLOBAL_LOCK:
        _UPLOAD_LOCKS.pop(upload_id, None)
    return {"upload_id": upload_id, "status": "cancelled"}
