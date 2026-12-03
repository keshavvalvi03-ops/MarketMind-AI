"""HTTP tests for Modules 1, 2 and 3 (FastAPI TestClient; no database required)."""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_sample_data_endpoint_returns_valid_records():
    res = client.get("/api/v1/marketing/sample-data")
    assert res.status_code == 200
    body = res.json()
    assert body["validated_records"] == len(body["records"]) == 168


def test_opportunities_endpoint_end_to_end():
    records = client.get("/api/v1/marketing/sample-data").json()["records"]
    res = client.post("/api/v1/marketing/opportunities", json={"records": records})
    assert res.status_code == 200
    body = res.json()
    assert body["count"] >= 3
    assert body["summary"]["projected_revenue_uplift"] > 0
    first = body["opportunities"][0]
    assert {"score", "confidence", "signals", "recommendation", "vs_benchmark"} <= first.keys()


def test_opportunities_rejects_inconsistent_rows():
    bad = {"date": "2026-10-01", "campaign": "X", "spend": 10, "impressions": 5, "clicks": 9, "conversions": 0}
    assert client.post("/api/v1/marketing/opportunities", json={"records": [bad]}).status_code == 422


def test_ingest_can_return_records_for_reuse():
    csv_body = "date,campaign,spend,impressions,clicks,conversions,revenue\n2026-10-01,A,10,1000,20,2,50\n"
    res = client.post("/api/v1/marketing/ingest?include_records=true", files={"file": ("d.csv", csv_body, "text/csv")})
    assert res.status_code == 200
    assert res.json()["records"][0]["campaign"] == "A"
    res = client.post("/api/v1/marketing/ingest", files={"file": ("d.csv", csv_body, "text/csv")})
    assert "records" not in res.json()


def test_failures_endpoint_end_to_end():
    records = client.get("/api/v1/marketing/sample-data").json()["records"]
    res = client.post("/api/v1/marketing/failures", json={"records": records})
    assert res.status_code == 200
    body = res.json()
    assert body["count"] >= 2
    assert {"diagnosis", "strategy", "money", "funnel"} <= body["failures"][0].keys()
    assert "reallocation" in body and "account_alerts" in body


def test_chat_endpoint_answers_from_the_data():
    records = client.get("/api/v1/marketing/sample-data").json()["records"]
    res = client.post("/api/v1/chat", json={"question": "Which campaign is wasting money?", "records": records})
    assert res.status_code == 200
    body = res.json()
    assert body["intent"] == "worst" and body["engine"] == "rules" and body["context"]["campaign"]
    follow = client.post("/api/v1/chat", json={"question": "should I pause it?", "records": records, "context": body["context"]})
    assert follow.json()["context"]["campaign"] == body["context"]["campaign"]


def test_chat_status_defaults_to_rules_only():
    assert client.get("/api/v1/chat/status").json()["llm_enabled"] is False


def test_chat_falls_back_to_rules_when_llm_fails():
    from app.api.v1.endpoints.chat import run_chat
    from app.schemas.chat import ChatRequest
    from app.services.llm import LLMClient

    records = client.get("/api/v1/marketing/sample-data").json()["records"]
    broken = LLMClient("openai", "m", "", "http://127.0.0.1:9", 1)
    out = run_chat(ChatRequest(question="Where should I spend more?", records=records), broken)
    assert out["engine"] == "rules" and "llm_error" in out and out["answer"] == out["rules_answer"]


def test_chat_rejects_empty_question():
    records = client.get("/api/v1/marketing/sample-data").json()["records"]
    assert client.post("/api/v1/chat", json={"question": "", "records": records}).status_code == 422


def test_ingest_rejects_files_over_the_upload_limit(monkeypatch):
    from app.api.v1.endpoints import marketing

    monkeypatch.setattr(marketing, "MAX_UPLOAD_BYTES", 100)
    big = "date,campaign,spend,impressions,clicks,conversions,revenue\n" + "2026-10-01,A,10,1000,20,2,50\n" * 10
    res = client.post("/api/v1/marketing/ingest", files={"file": ("big.csv", big, "text/csv")})
    assert res.status_code == 413


def test_default_upload_limit_is_30_gb():
    from app.api.v1.endpoints import marketing

    assert marketing.MAX_UPLOAD_BYTES == 30720 * 1024 * 1024


def test_ingest_maps_alias_columns_and_explains_customer_datasets():
    csv_body = "Day,Campaign Name,Amount Spent,Impressions,Link Clicks,Purchases,Notes\n05/10/2026,Diwali,\"1,250\",12000,300,12,x\n"
    res = client.post("/api/v1/marketing/ingest?include_records=true", files={"file": ("meta.csv", csv_body, "text/csv")})
    assert res.status_code == 200
    assert res.json()["records"][0]["spend"] == 1250
    assert res.json()["ignored_columns"] == ["Notes"]
    customers = "Income,Kidhome,Teenhome,Recency,MntWines\n58138,0,0,58,635\n"
    res = client.post("/api/v1/marketing/ingest", files={"file": ("ifood.csv", customers, "text/csv")})
    assert res.status_code == 422
    assert "customer-level" in res.json()["detail"]["message"]
