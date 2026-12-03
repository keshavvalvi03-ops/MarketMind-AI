"""Tests for chunked/resumable uploads, disk-backed CSV processing, parity, and error handling."""
from __future__ import annotations

import csv
import hashlib
import shutil
import time
from collections import namedtuple
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.services.failure_detection import detect_failures
from app.services.marketing_analytics import summarize
from app.services.opportunity_detection import detect_opportunities

client = TestClient(app)
REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_SMALL = REPO_ROOT / "sample_data" / "sample_marketing_data.csv"
SAMPLE_2YRS = REPO_ROOT / "sample_data" / "marketmind_sme_2_years.csv"


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setattr(settings, "TEMP_DIR", str(tmp_path / "tmp"))
    yield


def test_parity_between_dataset_id_and_inline_records():
    with open(SAMPLE_SMALL, newline="", encoding="utf-8") as f:
        records = list(csv.DictReader(f))
    with open(SAMPLE_SMALL, "rb") as f:
        ingest_res = client.post("/api/v1/marketing/ingest", files={"file": ("sample.csv", f, "text/csv")})
    assert ingest_res.status_code == 200
    body = ingest_res.json()
    dataset_id = body["dataset_id"]
    assert body["validated_records"] == 168

    # Summary parity
    expected_sum = summarize(records)
    ds_sum = client.post("/api/v1/marketing/summary", json={"dataset_id": dataset_id}).json()
    assert ds_sum["overall"] == expected_sum["overall"]
    assert ds_sum["conversion_trend_pct"] == expected_sum["conversion_trend_pct"]
    assert ds_sum["record_count"] == expected_sum["record_count"]

    # Module 1 parity
    expected_opp = detect_opportunities(records)
    ds_opp = client.post("/api/v1/marketing/opportunities", json={"dataset_id": dataset_id}).json()
    assert ds_opp["summary"] == expected_opp["summary"]
    assert [o["campaign"] for o in ds_opp["opportunities"]] == [o["campaign"] for o in expected_opp["opportunities"]]
    assert [o["score"] for o in ds_opp["opportunities"]] == [o["score"] for o in expected_opp["opportunities"]]

    # Module 2 parity
    expected_fail = detect_failures(records)
    ds_fail = client.post("/api/v1/marketing/failures", json={"dataset_id": dataset_id}).json()
    assert ds_fail["summary"] == expected_fail["summary"]
    assert [x["campaign"] for x in ds_fail["failures"]] == [x["campaign"] for x in expected_fail["failures"]]
    assert [x["score"] for x in ds_fail["failures"]] == [x["score"] for x in expected_fail["failures"]]

    # Scenario parity
    sc_inline = client.post("/api/v1/marketing/scenario", json={"records": records, "total_budget": 500000}).json()
    sc_ds = client.post("/api/v1/marketing/scenario", json={"dataset_id": dataset_id, "total_budget": 500000}).json()
    assert sc_ds == sc_inline

    # Chatbot parity
    chat_inline = client.post("/api/v1/chat", json={"question": "Which campaign is wasting money?", "records": records}).json()
    chat_ds = client.post("/api/v1/chat", json={"question": "Which campaign is wasting money?", "dataset_id": dataset_id}).json()
    assert chat_ds["answer"] == chat_inline["answer"]
    assert chat_ds["context"] == chat_inline["context"]


def test_sme_2_years_dataset_ingests_and_paginates():
    if not SAMPLE_2YRS.exists():
        pytest.skip("marketmind_sme_2_years.csv not present")
    with open(SAMPLE_2YRS, "rb") as f:
        res = client.post("/api/v1/marketing/ingest", files={"file": ("sme_2yrs.csv", f, "text/csv")})
    assert res.status_code == 200
    body = res.json()
    did = body["dataset_id"]
    assert body["validated_records"] == 35040

    camps = client.get(f"/api/v1/datasets/{did}/campaigns?page=1&page_size=10").json()
    assert camps["total"] > 10
    assert len(camps["items"]) == 10

    recs = client.get(f"/api/v1/datasets/{did}/records?page=2&page_size=25").json()
    assert recs["total"] == 35040
    assert len(recs["items"]) == 25


def test_chunked_upload_resumable_and_duplicate_chunks():
    csv_bytes = SAMPLE_SMALL.read_bytes()
    chunk_size = 65536
    # Force multi-chunk by repeating sample CSV rows cleanly
    lines = csv_bytes.decode("utf-8").splitlines()
    big_csv = ("\n".join([lines[0]] + lines[1:] * 40) + "\n").encode("utf-8")
    assert len(big_csv) > chunk_size * 2

    fp = f"big.csv:{len(big_csv)}:12345"
    init1 = client.post(
        "/api/v1/uploads/init",
        json={"filename": "big.csv", "file_size": len(big_csv), "chunk_size": chunk_size, "file_fingerprint": fp},
    )
    assert init1.status_code == 200
    s1 = init1.json()
    upload_id = s1["upload_id"]
    assert s1["total_chunks"] >= 3

    # Upload chunk 0 with SHA-256 header
    c0 = big_csv[:chunk_size]
    h0 = hashlib.sha256(c0).hexdigest()
    r0 = client.put(
        f"/api/v1/uploads/{upload_id}/chunks/0",
        content=c0,
        headers={"Content-Type": "application/octet-stream", "X-Chunk-SHA256": h0},
    )
    assert r0.status_code == 200
    assert r0.json()["duplicate_ignored"] is False

    # Send duplicate chunk 0 -> idempotent
    r0_dup = client.put(
        f"/api/v1/uploads/{upload_id}/chunks/0",
        content=c0,
        headers={"Content-Type": "application/octet-stream", "X-Chunk-SHA256": h0},
    )
    assert r0_dup.status_code == 200
    assert r0_dup.json()["duplicate_ignored"] is True

    # Simulate interrupted client: resume via same fingerprint -> chunk 0 is already recorded
    init2 = client.post(
        "/api/v1/uploads/init",
        json={"filename": "big.csv", "file_size": len(big_csv), "chunk_size": chunk_size, "file_fingerprint": fp},
    )
    assert init2.status_code == 200
    assert init2.json()["upload_id"] == upload_id
    assert init2.json()["uploaded_chunks"] == [0]

    # Attempting complete early returns 409
    early = client.post(f"/api/v1/uploads/{upload_id}/complete", json={"background": False})
    assert early.status_code == 409

    # Upload remaining chunks
    for idx in range(1, s1["total_chunks"]):
        if idx in init2.json()["uploaded_chunks"]:
            continue
        piece = big_csv[idx * chunk_size : (idx + 1) * chunk_size]
        res = client.put(f"/api/v1/uploads/{upload_id}/chunks/{idx}", content=piece)
        assert res.status_code == 200

    # Complete with full-file SHA-256 verification and background processing
    full_sha = hashlib.sha256(big_csv).hexdigest()
    comp = client.post(f"/api/v1/uploads/{upload_id}/complete", json={"sha256": full_sha, "background": True})
    assert comp.status_code == 202
    dataset_id = comp.json()["dataset_id"]

    # Poll until ready
    status_body = None
    for _ in range(30):
        status_body = client.get(f"/api/v1/datasets/{dataset_id}/status").json()
        if status_body["status"] in {"ready", "failed"}:
            break
        time.sleep(0.1)
    assert status_body is not None
    assert status_body["status"] == "ready"
    assert status_body["validated_records"] == 168 * 40

    # Delete dataset cleanup
    del_res = client.delete(f"/api/v1/datasets/{dataset_id}")
    assert del_res.status_code == 200
    assert client.get(f"/api/v1/datasets/{dataset_id}").status_code == 404


def test_security_and_invalid_csv_handling(monkeypatch):
    # Path traversal / disallowed extension
    res = client.post("/api/v1/uploads/init", json={"filename": "../../evil.exe", "file_size": 100})
    assert res.status_code in (415, 422)

    # Insufficient disk space -> 507
    FakeUsage = namedtuple("usage", ["total", "used", "free"])
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(shutil, "disk_usage", lambda _p: FakeUsage(10**10, 10**10 - 1024, 1024))
        res_disk = client.post("/api/v1/uploads/init", json={"filename": "ok.csv", "file_size": 100_000})
        assert res_disk.status_code == 507

    bad_rows_csv = "date,campaign,spend,impressions,clicks,conversions,revenue\n2026-10-01,A,-5,10,20,25,10\n"
    r_bad = client.post("/api/v1/marketing/ingest", files={"file": ("bad.csv", bad_rows_csv, "text/csv")})
    assert r_bad.status_code == 422
    assert r_bad.json()["detail"]["invalid_rows"]

    header_only = "date,campaign,spend,impressions,clicks,conversions,revenue\n"
    r_empty = client.post("/api/v1/marketing/ingest", files={"file": ("empty.csv", header_only, "text/csv")})
    assert r_empty.status_code == 422


def test_encodings_and_quoted_fields_and_upload_cancel(tmp_path):
    # CP1252 encoded CSV with quoted commas and currency
    csv_text = 'date,campaign,spend,impressions,clicks,conversions,revenue\r\n05/10/2026,"Diwali, Gold","1,250.50",12000,300,12,"9,000"\r\n'
    cp1252_bytes = csv_text.encode("cp1252")
    res = client.post("/api/v1/marketing/ingest?include_records=true", files={"file": ("win.csv", cp1252_bytes, "text/csv")})
    assert res.status_code == 200
    rec = res.json()["records"][0]
    assert rec["campaign"] == "Diwali, Gold"
    assert rec["spend"] == 1250.5
    assert rec["date"] == "2026-10-05"

    # Cancel incomplete upload
    init = client.post("/api/v1/uploads/init", json={"filename": "cancel.csv", "file_size": 5000})
    assert init.status_code == 200
    uid = init.json()["upload_id"]
    c_res = client.delete(f"/api/v1/uploads/{uid}")
    assert c_res.status_code == 200
    assert client.get(f"/api/v1/uploads/{uid}/status").status_code == 404
