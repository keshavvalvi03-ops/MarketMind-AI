from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_root():
    res = client.get("/")
    assert res.status_code == 200
    assert res.json()["api"] == "/api/v1"


def test_forecast():
    series = [{"date": f"2026-10-{d:02d}", "value": 100 + d * 5} for d in range(1, 15)]
    res = client.post("/api/v1/analytics/forecast", json={"series": series, "horizon": 3})
    assert res.status_code == 200
    body = res.json()
    assert len(body["forecast"]) == 3
    assert body["slope_per_day"] > 0
