"""Module 2 engine tests. Pure pandas/numpy, no database or web server needed."""
import csv
from datetime import date, timedelta
from pathlib import Path

from app.services.failure_detection import detect_failures

SAMPLE_CSV = Path(__file__).resolve().parents[1] / "app" / "data" / "sample_marketing_data.csv"


def _sample():
    with open(SAMPLE_CSV, newline="") as f:
        return list(csv.DictReader(f))


def _series(name, days, spend, imp, clicks, conv, rev, budget=None, conv_step=0, click_step=0):
    start = date(2026, 10, 1)
    rows = []
    for d in range(days):
        k = max(0, clicks + click_step * d)
        cv = min(k, max(0, conv + conv_step * d))
        rows.append({"date": (start + timedelta(days=d)).isoformat(), "campaign": name, "spend": spend,
                     "impressions": imp, "clicks": k, "conversions": cv, "revenue": rev * cv / conv if conv else 0,
                     **({"budget": budget} if budget is not None else {})})
    return rows


HEALTHY = _series("Healthy", 14, spend=100, imp=5000, clicks=150, conv=8, rev=600)


def by_campaign(result):
    return {f["campaign"]: f for f in result["failures"]}


def test_sample_flags_the_losers_and_leaves_the_winners_alone():
    r = detect_failures(_sample())
    f = by_campaign(r)
    assert f["Display - Awareness"]["severity"] == "critical"
    assert f["Meta - Lookalike"]["severity"] == "critical"
    assert not {"Search - Brand", "Meta - Retargeting", "Search - Generic"} & f.keys()
    assert f["Display - Awareness"]["strategy"]["action"] == "pause"
    assert r["summary"]["money_at_risk"] > 0


def test_every_failure_is_explained_and_ranked():
    r = detect_failures(_sample())
    assert [x["score"] for x in r["failures"]] == sorted((x["score"] for x in r["failures"]), reverse=True)
    for f in r["failures"]:
        assert f["severity"] in {"critical", "high", "medium", "low"}
        assert f["diagnosis"]["stage"] in {"click", "conversion", "value", "trend", "pacing"}
        assert f["signals"] and all(s["detail"] for s in f["signals"])
        assert f["reasons"] == [s["label"] for s in f["signals"]]
        assert f["strategy"]["steps"] and f["strategy"]["target"] and f["suggested_action"]


def test_profitable_campaigns_are_never_cut():
    for f in detect_failures(_sample())["failures"]:
        if f["metrics"]["roas"] >= 1:
            assert f["strategy"]["budget_change"] == 0
            assert f["money"]["at_risk"] == 0


def test_conflict_with_module_1_is_surfaced():
    f = by_campaign(detect_failures(_sample()))
    assert f["LinkedIn - B2B Leads"]["related_opportunity"] is not None
    assert f["Display - Awareness"]["related_opportunity"] is None


def test_zero_conversions_with_normal_clicks_points_to_tracking():
    rows = HEALTHY + _series("Silent", 10, spend=100, imp=5000, clicks=150, conv=0, rev=0)
    f = by_campaign(detect_failures(rows))["Silent"]
    assert f["strategy"]["action"] == "check_tracking"
    assert f["money"]["wasted_spend"] == 1000


def test_deep_loss_gets_a_bigger_cut_than_mild_loss():
    rows = HEALTHY + _series("Deep", 14, spend=100, imp=5000, clicks=150, conv=4, rev=30) \
                  + _series("Mild", 14, spend=100, imp=5000, clicks=150, conv=4, rev=80)
    f = by_campaign(detect_failures(rows))
    assert f["Deep"]["strategy"]["budget_change_pct"] == -50.0
    assert f["Mild"]["strategy"]["budget_change_pct"] == -30.0
    assert f["Deep"]["money"]["at_risk"] == 1400 - 14 * 30


def test_decline_and_creative_fatigue_are_detected():
    rows = HEALTHY + _series("Fading", 14, spend=100, imp=5000, clicks=200, conv=14, rev=1400, conv_step=-1, click_step=-10)
    ids = {s["id"] for s in by_campaign(detect_failures(rows))["Fading"]["signals"]}
    assert {"declining_conversions", "creative_fatigue"} <= ids


def test_tracking_outage_raises_an_account_alert():
    rows = _series("A", 10, spend=100, imp=5000, clicks=150, conv=8, rev=600)
    for r in rows[-3:]:
        r["conversions"], r["revenue"] = 0, 0
    alerts = {a["id"] for a in detect_failures(rows)["account_alerts"]}
    assert "account:tracking_outage" in alerts


def test_reallocation_targets_only_healthy_opportunities_and_stays_within_freed_budget():
    r = detect_failures(_sample())
    plan = r["reallocation"]
    failing = {f["campaign"] for f in r["failures"]}
    assert plan["allocated"] <= plan["freed_budget"] + 0.01
    assert abs(plan["allocated"] + plan["unallocated"] - plan["freed_budget"]) < 0.05
    assert plan["moves"] and all(m["to_campaign"] not in failing for m in plan["moves"])


def test_no_failures_in_a_healthy_account():
    r = detect_failures(HEALTHY + _series("AlsoHealthy", 14, spend=100, imp=5000, clicks=160, conv=9, rev=700))
    assert r["count"] == 0 and r["reallocation"]["moves"] == []
