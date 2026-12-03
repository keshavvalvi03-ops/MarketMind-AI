"""Module 1 engine tests. Pure pandas/numpy, no database or web server needed."""
import csv
from datetime import date, timedelta
from pathlib import Path

from app.services.opportunity_detection import detect_opportunities

SAMPLE_CSV = Path(__file__).resolve().parents[1] / "app" / "data" / "sample_marketing_data.csv"


def _sample():
    with open(SAMPLE_CSV, newline="") as f:
        return list(csv.DictReader(f))


def _series(name, days, spend, imp, clicks, conv, rev, budget=None, conv_growth=0):
    start = date(2026, 10, 1)
    return [
        {"date": (start + timedelta(days=d)).isoformat(), "campaign": name, "spend": spend, "impressions": imp,
         "clicks": clicks, "conversions": conv + conv_growth * d, "revenue": rev + (rev / max(conv, 1)) * conv_growth * d,
         **({"budget": budget} if budget is not None else {})}
        for d in range(days)
    ]


def test_sample_dataset_finds_expected_winners_and_skips_losers():
    result = detect_opportunities(_sample())
    flagged = {o["campaign"] for o in result["opportunities"]}
    assert {"Search - Brand", "Meta - Retargeting", "Search - Generic"} <= flagged
    # Zero-revenue and break-even campaigns are Module 2 territory, never growth opportunities.
    assert "Display - Awareness" not in flagged
    assert "Meta - Lookalike" not in flagged
    assert result["summary"]["campaigns_analyzed"] == 6
    assert result["count"] == len(result["opportunities"])


def test_results_are_ranked_and_fully_explained():
    result = detect_opportunities(_sample())
    scores = [o["score"] for o in result["opportunities"]]
    assert scores == sorted(scores, reverse=True)
    for o in result["opportunities"]:
        assert 0 <= o["score"] <= 100
        assert o["priority"] in {"high", "medium", "low"}
        assert o["confidence"] in {"high", "medium", "low"}
        assert o["signals"] and all(s["detail"] for s in o["signals"])
        assert o["reasons"] == [s["label"] for s in o["signals"]]
        rec = o["recommendation"]
        assert rec["steps"] and rec["guardrails"]
        assert rec["expected_impact"]["revenue"] >= 0
        assert o["suggested_action"]


def test_unspent_budget_increase_never_exceeds_headroom():
    rows = _series("Winner", 10, spend=100, imp=5000, clicks=200, conv=10, rev=600, budget=1050)  # spend 1000 of 1050
    rows += _series("Filler", 10, spend=100, imp=5000, clicks=50, conv=1, rev=90)
    opp = next(o for o in detect_opportunities(rows)["opportunities"] if o["campaign"] == "Winner")
    assert opp["recommendation"]["action"] == "scale_budget"  # >80% used, so headroom signal must not fire
    rows = _series("Winner", 10, spend=100, imp=5000, clicks=200, conv=10, rev=600, budget=1200)  # 83% used
    rows += _series("Filler", 10, spend=100, imp=5000, clicks=50, conv=1, rev=90)
    opp = next(o for o in detect_opportunities(rows)["opportunities"] if o["campaign"] == "Winner")
    assert opp["recommendation"]["budget_change"] <= 200 + 1e-6


def test_low_sample_size_lowers_confidence_and_step():
    big = _series("Big", 14, spend=100, imp=5000, clicks=200, conv=10, rev=600)
    small = _series("Small", 2, spend=100, imp=5000, clicks=200, conv=2, rev=600)
    result = detect_opportunities(big + small)
    by = {o["campaign"]: o for o in result["opportunities"]}
    assert by["Big"]["confidence"] == "high"
    assert by["Small"]["confidence"] == "low"
    assert by["Big"]["recommendation"]["budget_change_pct"] == 20.0
    assert by["Small"]["recommendation"]["budget_change_pct"] == 10.0


def test_rising_momentum_is_detected():
    rows = _series("Riser", 10, spend=100, imp=5000, clicks=150, conv=2, rev=150, conv_growth=1)
    rows += _series("Flat", 10, spend=100, imp=5000, clicks=150, conv=4, rev=500)
    by = {o["campaign"]: o for o in detect_opportunities(rows)["opportunities"]}
    assert any(s["id"] == "rising_momentum" for s in by["Riser"]["signals"])
    assert by["Riser"]["metrics"]["momentum_pct"] > 20


def test_unprofitable_campaigns_are_never_scaled():
    rows = _series("Loser", 14, spend=100, imp=5000, clicks=200, conv=10, rev=20, conv_growth=2)  # ROAS ~0.46
    assert detect_opportunities(rows)["campaigns"][0]["roas"] < 1
    result = detect_opportunities(rows)
    assert all(o["campaign"] != "Loser" for o in result["opportunities"])


def test_warnings_for_thin_data_and_missing_budget():
    result = detect_opportunities(_series("Only", 3, spend=10, imp=1000, clicks=20, conv=1, rev=40))
    text = " ".join(result["data_warnings"])
    assert "day(s) of data" in text and "30 total conversions" in text and "budget" in text
