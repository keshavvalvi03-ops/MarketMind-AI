from app.services.marketing_analytics import summarize, detect_failures, detect_opportunities, simulate_budget

SAMPLE = [
    {"date": "2026-10-01", "campaign": "Growth", "spend": 100, "impressions": 10000, "clicks": 300, "conversions": 20, "revenue": 500, "budget": 200},
    {"date": "2026-10-02", "campaign": "Growth", "spend": 80, "impressions": 9000, "clicks": 270, "conversions": 18, "revenue": 450, "budget": 200},
    {"date": "2026-10-01", "campaign": "Weak", "spend": 100, "impressions": 10000, "clicks": 20, "conversions": 0, "revenue": 0, "budget": 100},
]


def test_summary_kpis():
    result = summarize(SAMPLE)
    assert result["record_count"] == 3
    assert result["overall"]["spend"] == 280
    assert result["overall"]["roas"] > 3
    assert len(result["daily_trends"]) == 2


def test_opportunity_and_failure_detection():
    assert any(x["campaign"] == "Growth" for x in detect_opportunities(SAMPLE)["opportunities"])
    assert any(x["campaign"] == "Weak" for x in detect_failures(SAMPLE)["failures"])


def test_scenario_budget_sums_to_requested_total():
    result = simulate_budget(SAMPLE, 300, strategy="performance")
    assert abs(result["allocated_total_budget"] - 300) < 0.01
    assert len(result["allocations"]) == 2
