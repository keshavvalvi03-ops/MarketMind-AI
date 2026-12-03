"""Module 1: Opportunity Detection.

Finds campaigns with room to grow and turns each finding into a concrete, evidence-backed
recommendation. Everything here is deterministic and rule-based so every result can be
explained from the uploaded numbers alone (no LLM, no hidden model state).

How it works
------------
1. Each campaign's KPIs come from ``marketing_analytics.summarize``.
2. Campaigns are compared to *portfolio benchmarks* (the business's own blended KPIs),
   so "good" is relative to the account rather than to an industry guess.
3. Six signals are evaluated per campaign. Each signal that fires adds weight to a 0-100 score.
4. Confidence is derived from sample size (conversions and active days); low-confidence
   findings get smaller budget moves and a lower score.
5. The strongest action type wins (scale budget, use unspent budget, or fix creative/CTR),
   with an estimated impact that assumes *diminishing* marginal returns.
"""
from __future__ import annotations

from typing import Any

import pandas as pd

from app.core.config import settings
from app.services.marketing_analytics import add_kpis, frame, summarize, summarize_from_stats, _num, _safe_div

MODEL_NAME = "opportunity_rules"
MODEL_VERSION = "1.1.0"

# Marginal return on new budget is assumed lower than the observed average return.
MARGINAL_EFFICIENCY = 0.7
# Budget increase per confidence level, as a fraction of observed spend.
STEP_BY_CONFIDENCE = {"high": 0.20, "medium": 0.15, "low": 0.10}
CONFIDENCE_VALUE = {"high": 0.85, "medium": 0.65, "low": 0.4}
CONFIDENCE_SCORE_FACTOR = {"high": 1.0, "medium": 0.9, "low": 0.75}

SCALING_SIGNALS = {"budget_headroom", "high_roas", "beats_portfolio_roas", "efficient_cpa", "strong_engagement", "rising_momentum"}


def _confidence(conversions: int, active_days: int) -> str:
    if conversions >= 30 and active_days >= 7:
        return "high"
    if conversions >= 10 and active_days >= 3:
        return "medium"
    return "low"


def _campaign_momentum(df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """Per-campaign conversions/day in the later half of its active days vs the earlier half."""
    out: dict[str, dict[str, Any]] = {}
    daily = df.groupby(["campaign", "date"], as_index=False)[["conversions", "revenue", "spend"]].sum()
    for name, g in daily.groupby("campaign"):
        g = g.sort_values("date")
        days = len(g)
        if days < 4:
            out[str(name)] = {"active_days": days, "momentum_pct": None}
            continue
        mid = days // 2
        first = float(g.iloc[:mid]["conversions"].sum()) / mid
        second = float(g.iloc[mid:]["conversions"].sum()) / (days - mid)
        pct = ((second - first) / first * 100) if first else (100.0 if second > 0 else 0.0)
        out[str(name)] = {"active_days": days, "momentum_pct": _num(pct, 2)}
    return out


def _benchmarks(overall: dict[str, Any]) -> dict[str, float]:
    return {
        "roas": overall["roas"],
        "cpa": overall["cpa"],
        "ctr_pct": overall["ctr_pct"],
        "conversion_rate_pct": overall["conversion_rate_pct"],
        "revenue_per_conversion": _num(_safe_div(overall["revenue"], overall["conversions"])),
    }


def _signals(c: dict[str, Any], bench: dict[str, float], momentum: float | None) -> list[dict[str, Any]]:
    s: list[dict[str, Any]] = []
    profitable = c["roas"] >= 1 and c["conversions"] > 0

    if c["budget"] is not None and c["budget"] > 0 and c["spend"] < c["budget"] * 0.8 and c["roas"] >= 2 and c["conversions"] > 0:
        used = c["spend"] / c["budget"] * 100
        s.append({"id": "budget_headroom", "label": "High ROAS with less than 80% of stated budget spent", "weight": 25,
                  "detail": f"Only {used:.0f}% of the {c['budget']:,.0f} budget used while returning {c['roas']:.2f}x."})
    if c["roas"] >= 3 and c["conversions"] >= 3:
        s.append({"id": "high_roas", "label": "Strong return on ad spend with repeat conversions", "weight": 25,
                  "detail": f"ROAS {c['roas']:.2f}x across {c['conversions']} conversions."})
    elif profitable and bench["roas"] > 0 and c["roas"] >= 1.25 * bench["roas"] and c["roas"] >= 1.5 and c["conversions"] >= 3:
        s.append({"id": "beats_portfolio_roas", "label": "Return on ad spend well above your account average", "weight": 15,
                  "detail": f"ROAS {c['roas']:.2f}x vs account average {bench['roas']:.2f}x."})
    if profitable and bench["cpa"] > 0 and c["cpa"] > 0 and c["cpa"] <= 0.8 * bench["cpa"] and c["conversions"] >= 3:
        s.append({"id": "efficient_cpa", "label": "Acquires customers cheaper than your account average", "weight": 15,
                  "detail": f"CPA {c['cpa']:,.2f} vs account average {bench['cpa']:,.2f} ({(1 - c['cpa'] / bench['cpa']) * 100:.0f}% cheaper)."})
    if profitable and c["ctr_pct"] >= 2 and c["conversion_rate_pct"] >= 3 and c["spend"] > 0:
        s.append({"id": "strong_engagement", "label": "Above-threshold engagement and conversion efficiency", "weight": 15,
                  "detail": f"CTR {c['ctr_pct']:.2f}% and conversion rate {c['conversion_rate_pct']:.2f}%."})
    if momentum is not None and momentum >= 20 and profitable:
        s.append({"id": "rising_momentum", "label": "Conversions are accelerating", "weight": 20,
                  "detail": f"Daily conversions up {momentum:.0f}% in the recent half of the period."})
    if (profitable and c["impressions"] >= 1000 and bench["ctr_pct"] > 0 and c["ctr_pct"] < bench["ctr_pct"]
            and c["conversion_rate_pct"] >= 1.5 * bench["conversion_rate_pct"] and c["clicks"] >= 20):
        s.append({"id": "creative_upside", "label": "Visitors convert well but too few click the ad", "weight": 10,
                  "detail": f"Conversion rate {c['conversion_rate_pct']:.2f}% (account {bench['conversion_rate_pct']:.2f}%) "
                            f"but CTR only {c['ctr_pct']:.2f}% (account {bench['ctr_pct']:.2f}%)."})
    return s


def _recommend(c: dict[str, Any], signals: list[dict[str, Any]], confidence: str, bench: dict[str, float]) -> dict[str, Any]:
    ids = {x["id"] for x in signals}
    rev_per_conv = _safe_div(c["revenue"], c["conversions"]) or bench["revenue_per_conversion"]

    if ids & SCALING_SIGNALS and c["roas"] >= 1:
        step = STEP_BY_CONFIDENCE[confidence]
        # Momentum alone (no proven efficiency) earns only the smallest test step.
        if not ids & (SCALING_SIGNALS - {"rising_momentum"}):
            step = STEP_BY_CONFIDENCE["low"]
        increase = c["spend"] * step
        action = "scale_budget"
        title = f"Increase budget by {step * 100:.0f}%"
        if "budget_headroom" in ids:
            headroom = c["budget"] - c["spend"]
            # Approved budget justifies a larger step (1.5x), but never beyond what is left.
            increase = min(headroom, increase * 1.5)
            action = "use_unspent_budget"
            title = "Spend more of the budget you already approved"
        marginal_roas = c["roas"] * MARGINAL_EFFICIENCY
        rev = increase * marginal_roas
        conv = _safe_div(increase, c["cpa"]) * MARGINAL_EFFICIENCY if c["cpa"] > 0 else 0.0
        steps = [
            f"Raise daily spend gradually so the total period spend grows by about {increase:,.0f}.",
            "Keep targeting and creative unchanged during the test so the result is attributable.",
            "Review after 7 days or 30 conversions, whichever comes first.",
        ]
        if "creative_upside" in ids:
            steps.append("In parallel, test a new ad headline or image to lift click-through rate.")
        return {
            "action": action, "title": title,
            "budget_change": _num(increase, 2), "budget_change_pct": _num(_safe_div(increase, c["spend"]) * 100, 1),
            "expected_impact": {"revenue": _num(rev, 2), "conversions": _num(conv, 1), "marginal_roas": _num(marginal_roas, 2)},
            "steps": steps,
            "guardrails": [
                f"Pause the increase if CPA rises above {c['cpa'] * 1.3:,.2f} (30% over today's {c['cpa']:,.2f}).",
                f"Pause the increase if ROAS falls below {max(1.0, c['roas'] * 0.7):.2f}x.",
            ],
        }

    # Creative-only opportunity: no new budget, lift CTR toward the account average.
    extra_clicks = c["impressions"] * max(0.0, bench["ctr_pct"] - c["ctr_pct"]) / 100
    extra_conv = extra_clicks * c["conversion_rate_pct"] / 100 * MARGINAL_EFFICIENCY
    return {
        "action": "improve_creative", "title": "Refresh the ad to win more clicks",
        "budget_change": 0.0, "budget_change_pct": 0.0,
        "expected_impact": {"revenue": _num(extra_conv * rev_per_conv, 2), "conversions": _num(extra_conv, 1), "marginal_roas": None},
        "steps": [
            "Write two or three new headline and image variants focused on the offer that already converts.",
            "Run them against the current ad with an even budget split.",
            f"Keep the winner once each variant has about 1,000 impressions; aim for CTR near {bench['ctr_pct']:.2f}%.",
        ],
        "guardrails": ["Do not change the landing page during the test; it is already converting well."],
    }


def _detect_opportunities_core(data: dict[str, Any], momentum: dict[str, dict[str, Any]]) -> dict[str, Any]:
    bench = _benchmarks(data["overall"])

    opportunities: list[dict[str, Any]] = []
    for c in data["campaigns"]:
        m = momentum.get(c["campaign"], {"active_days": 0, "momentum_pct": None})
        signals = _signals(c, bench, m["momentum_pct"])
        if not signals:
            continue
        confidence = _confidence(c["conversions"], m["active_days"])
        raw = sum(x["weight"] for x in signals)
        score = int(round(min(100, raw * 1.2) * CONFIDENCE_SCORE_FACTOR[confidence]))
        priority = "high" if score >= 60 else "medium" if score >= 35 else "low"
        rec = _recommend(c, signals, confidence, bench)
        opportunities.append({
            "id": f"opportunity:{rec['action']}:{c['campaign']}",
            "campaign": c["campaign"],
            "title": f"{c['campaign']}: {rec['title'].lower()}",
            "priority": priority,
            "score": score,
            "confidence": confidence,
            "confidence_value": CONFIDENCE_VALUE[confidence],
            "signals": signals,
            "reasons": [x["label"] for x in signals],
            "metrics": {**c, "active_days": m["active_days"], "momentum_pct": m["momentum_pct"]},
            "vs_benchmark": {
                "roas_pct": _num((_safe_div(c["roas"], bench["roas"]) - 1) * 100, 1) if bench["roas"] else None,
                "cpa_pct": _num((_safe_div(c["cpa"], bench["cpa"]) - 1) * 100, 1) if bench["cpa"] and c["cpa"] else None,
                "ctr_pct": _num((_safe_div(c["ctr_pct"], bench["ctr_pct"]) - 1) * 100, 1) if bench["ctr_pct"] else None,
                "conversion_rate_pct": _num((_safe_div(c["conversion_rate_pct"], bench["conversion_rate_pct"]) - 1) * 100, 1) if bench["conversion_rate_pct"] else None,
            },
            "recommendation": rec,
            "suggested_action": f"{rec['title']}. {rec['steps'][0]}",
        })

    opportunities.sort(key=lambda o: (o["score"], o["recommendation"]["expected_impact"]["revenue"]), reverse=True)

    trend = data["conversion_trend_pct"]
    days = len(data["daily_trends"])
    warnings = []
    if days < 7:
        warnings.append(f"Only {days} day(s) of data. Upload at least 2 weeks for reliable signals.")
    if data["overall"]["conversions"] < 30:
        warnings.append("Fewer than 30 total conversions; treat recommendations as directional.")
    if all(c["budget"] is None for c in data["campaigns"]):
        warnings.append("No budget column found, so unspent-budget opportunities cannot be detected.")

    flagged = {o["campaign"] for o in opportunities}
    total_budget = sum(o["recommendation"]["budget_change"] for o in opportunities)
    total_rev = sum(o["recommendation"]["expected_impact"]["revenue"] for o in opportunities)
    total_conv = sum(o["recommendation"]["expected_impact"]["conversions"] for o in opportunities)
    dates = [t["date"] for t in data["daily_trends"]]

    limit = max(50, int(settings.DATASET_TOP_CAMPAIGNS_LIMIT))
    sorted_campaigns = sorted(data["campaigns"], key=lambda c: c["roas"], reverse=True)
    return {
        "opportunities": opportunities[:limit],
        "count": len(opportunities),
        "conversion_trend_pct": trend,
        "trend_signal": "growth" if trend >= 10 else "decline" if trend <= -10 else "stable",
        "benchmarks": bench,
        "summary": {
            "campaigns_analyzed": len(data["campaigns"]),
            "campaigns_flagged": len(flagged),
            "by_priority": {p: sum(1 for o in opportunities if o["priority"] == p) for p in ("high", "medium", "low")},
            "recommended_budget_increase": _num(total_budget, 2),
            "projected_revenue_uplift": _num(total_rev, 2),
            "projected_conversion_uplift": _num(total_conv, 1),
            "current_spend": data["overall"]["spend"],
            "current_revenue": data["overall"]["revenue"],
            "period_start": dates[0] if dates else None,
            "period_end": dates[-1] if dates else None,
        },
        "campaigns": [
            {"campaign": c["campaign"], "roas": c["roas"], "spend": c["spend"], "revenue": c["revenue"],
             "conversions": c["conversions"], "cpa": c["cpa"], "flagged": c["campaign"] in flagged}
            for c in sorted_campaigns[:limit]
        ],
        "data_warnings": warnings,
        "assumptions": [
            f"New budget is assumed to earn {int(MARGINAL_EFFICIENCY * 100)}% of each campaign's observed ROAS (diminishing returns).",
            "Budget increases scale with confidence: 20% (high), 15% (medium), 10% (low).",
            "Benchmarks are your own account averages for the uploaded period, not industry figures.",
        ],
        "model": {"name": MODEL_NAME, "version": MODEL_VERSION},
    }


def detect_opportunities(records: list[dict[str, Any]]) -> dict[str, Any]:
    data = summarize(records)
    df = add_kpis(frame(records))
    momentum = _campaign_momentum(df)
    return _detect_opportunities_core(data, momentum)


def detect_opportunities_from_stats(
    overall_summary: dict[str, Any],
    campaign_rows: list[dict[str, Any]],
    daily_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    data = summarize_from_stats(overall_summary, campaign_rows, daily_rows)
    momentum = {
        str(c["campaign"]): {"active_days": int(c["active_days"]), "momentum_pct": c.get("momentum_pct")}
        for c in campaign_rows
    }
    return _detect_opportunities_core(data, momentum)
