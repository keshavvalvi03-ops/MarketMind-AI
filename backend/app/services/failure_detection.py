"""Module 2: Failure Detection.

Detects underperforming campaigns, explains *where* each one breaks down, and suggests a
corrective strategy with an estimate of the money at stake. Deterministic and rule-based so
every finding can be traced back to the uploaded numbers.

How it works
------------
1. Campaign KPIs come from ``marketing_analytics.summarize`` and are compared with the
   account's own blended KPIs (the same benchmarks Module 1 uses).
2. Nine signals are evaluated per campaign. Each belongs to a funnel stage:
   reach -> click -> conversion -> value, plus trend and pacing.
3. The heaviest signal decides the diagnosis (where the funnel breaks) and the corrective
   strategy. Signal weights add up to a 0-100 severity score, damped when the sample is small.
4. Budget freed by cuts is offered to Module 1's best opportunities as a reallocation plan.
5. Account-level checks catch problems that are not one campaign's fault, such as a
   conversion-tracking outage.
"""
from __future__ import annotations

from typing import Any

import pandas as pd

from app.core.config import settings
from app.services.marketing_analytics import add_kpis, frame, summarize, summarize_from_stats, _num, _safe_div
from app.services.opportunity_detection import _benchmarks, detect_opportunities, detect_opportunities_from_stats

MODEL_NAME = "failure_rules"
MODEL_VERSION = "1.0.0"

CONFIDENCE_VALUE = {"high": 0.85, "medium": 0.65, "low": 0.4}
CONFIDENCE_SCORE_FACTOR = {"high": 1.0, "medium": 0.9, "low": 0.75}
# Share of a reallocated budget assumed to keep the receiving campaign's observed ROAS.
MARGINAL_EFFICIENCY = 0.7

STAGES = {
    "click": {"label": "People see the ad but rarely click", "short": "Clicks"},
    "conversion": {"label": "People click but do not convert", "short": "Conversions"},
    "value": {"label": "Conversions cost more than they return", "short": "Revenue"},
    "trend": {"label": "Results are getting worse over time", "short": "Trend"},
    "pacing": {"label": "Budget is running out without a return", "short": "Budget"},
}


def _confidence(clicks: int, conversions: int, active_days: int) -> str:
    """Failures need enough traffic to be real; clicks matter as much as conversions here."""
    if active_days >= 7 and (clicks >= 200 or conversions >= 30):
        return "high"
    if active_days >= 3 and clicks >= 30:
        return "medium"
    return "low"


def _halves(df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """Per campaign: conversions/day and CTR in the later half of its active days vs the earlier half."""
    out: dict[str, dict[str, Any]] = {}
    daily = df.groupby(["campaign", "date"], as_index=False)[["impressions", "clicks", "conversions"]].sum()
    for name, g in daily.groupby("campaign"):
        g = g.sort_values("date")
        days = len(g)
        info: dict[str, Any] = {"active_days": days, "conversion_change_pct": None, "ctr_change_pct": None,
                                "early_conversions_per_day": None}
        if days >= 4:
            mid = days // 2
            a, b = g.iloc[:mid], g.iloc[mid:]
            c1, c2 = float(a["conversions"].sum()) / len(a), float(b["conversions"].sum()) / len(b)
            info["early_conversions_per_day"] = _num(c1, 2)
            if c1 > 0:
                info["conversion_change_pct"] = _num((c2 - c1) / c1 * 100, 2)
            t1 = _safe_div(float(a["clicks"].sum()), float(a["impressions"].sum()))
            t2 = _safe_div(float(b["clicks"].sum()), float(b["impressions"].sum()))
            if t1 > 0:
                info["ctr_change_pct"] = _num((t2 - t1) / t1 * 100, 2)
        out[str(name)] = info
    return out


def _signals(c: dict[str, Any], bench: dict[str, float], h: dict[str, Any]) -> list[dict[str, Any]]:
    s: list[dict[str, Any]] = []

    def add(id_, stage, weight, label, detail):
        s.append({"id": id_, "stage": stage, "weight": weight, "label": label, "detail": detail})

    if c["spend"] >= 50 and c["conversions"] == 0:
        add("zero_conversions", "conversion", 35, "Meaningful spend with zero conversions",
            f"{c['spend']:,.0f} spent and {c['clicks']:,} clicks, but no conversions recorded.")
    if c["conversions"] > 0 and c["spend"] >= 20 and c["roas"] < 1:
        add("unprofitable", "value", 30, "ROAS below 1.0 with material spend",
            f"Returned {c['roas']:.2f}x: {c['revenue']:,.0f} revenue for {c['spend']:,.0f} spend, a loss of {c['spend'] - c['revenue']:,.0f}.")
    elif c["conversions"] > 0 and c["roas"] >= 1 and bench["roas"] > 0 and c["roas"] < 0.5 * bench["roas"] and c["spend"] >= 20:
        add("weak_return", "value", 15, "Return far below your account average",
            f"ROAS {c['roas']:.2f}x vs account average {bench['roas']:.2f}x.")
    if c["conversions"] > 0 and bench["cpa"] > 0 and c["cpa"] >= 2 * bench["cpa"]:
        add("expensive_cpa", "value", 20, "Customers cost far more than your account average",
            f"CPA {c['cpa']:,.2f} is {c['cpa'] / bench['cpa']:.1f}x the account average of {bench['cpa']:,.2f}.")
    if c["impressions"] >= 1000 and (c["ctr_pct"] < 0.5 or (bench["ctr_pct"] > 0 and c["ctr_pct"] < 0.5 * bench["ctr_pct"])):
        add("low_ctr", "click", 15, "Low CTR (<0.5%) at sufficient impression volume" if c["ctr_pct"] < 0.5 else "Click-through rate well below your account average",
            f"CTR {c['ctr_pct']:.2f}% on {c['impressions']:,} impressions (account {bench['ctr_pct']:.2f}%).")
    if c["clicks"] >= 30 and c["conversions"] > 0 and (c["conversion_rate_pct"] < 1 or (bench["conversion_rate_pct"] > 0 and c["conversion_rate_pct"] < 0.5 * bench["conversion_rate_pct"])):
        add("low_conversion_rate", "conversion", 20, "Low conversion rate after enough clicks",
            f"{c['conversion_rate_pct']:.2f}% of {c['clicks']:,} clicks converted (account {bench['conversion_rate_pct']:.2f}%).")
    if h["conversion_change_pct"] is not None and h["conversion_change_pct"] <= -25 and (h["early_conversions_per_day"] or 0) >= 1:
        add("declining_conversions", "trend", 20, "Conversions are falling",
            f"Daily conversions down {abs(h['conversion_change_pct']):.0f}% in the recent half of the period.")
    if h["ctr_change_pct"] is not None and h["ctr_change_pct"] <= -25 and c["impressions"] >= 1000:
        add("creative_fatigue", "click", 15, "Click-through rate is fading",
            f"CTR down {abs(h['ctr_change_pct']):.0f}% in the recent half, a typical sign the audience is tired of the ad.")
    if c["budget"] is not None and c["budget"] > 0 and c["spend"] / c["budget"] >= 0.9 and c["roas"] < 1:
        add("budget_burn", "pacing", 15, "At least 90% of stated budget consumed while ROAS is below 1",
            f"{c['spend'] / c['budget'] * 100:.0f}% of the {c['budget']:,.0f} budget used at {c['roas']:.2f}x ROAS.")
    return s


def _money_at_risk(c: dict[str, Any], bench: dict[str, float]) -> dict[str, float]:
    if c["conversions"] == 0:
        wasted = c["spend"]
    elif c["roas"] < 1:
        wasted = c["spend"] - c["revenue"]
    else:
        wasted = 0.0
    # Profitable but inefficient: what was paid above the account-average cost for the same conversions.
    excess = max(0.0, c["spend"] - c["conversions"] * bench["cpa"]) if c["conversions"] > 0 and bench["cpa"] > 0 else 0.0
    return {"wasted_spend": _num(max(0.0, wasted), 2), "excess_cost_vs_average": _num(excess, 2),
            # Only real waste counts as "at risk"; excess cost on a profitable campaign is an efficiency figure.
            "at_risk": _num(max(0.0, wasted), 2)}


def _strategy(c: dict[str, Any], signals: list[dict[str, Any]], confidence: str, bench: dict[str, float]) -> dict[str, Any]:
    ids = {x["id"] for x in signals}
    spend = c["spend"]

    if "zero_conversions" in ids:
        healthy_ctr = c["ctr_pct"] >= 0.5 * bench["ctr_pct"] if bench["ctr_pct"] else False
        if healthy_ctr and c["clicks"] >= 30:
            # Clicks look normal, so the most likely cause is broken tracking, not a bad campaign.
            return {
                "action": "check_tracking", "title": "Check conversion tracking before anything else",
                "budget_change": _num(-spend * 0.5, 2), "budget_change_pct": -50.0,
                "steps": [
                    "Complete a test purchase or sign-up yourself and confirm it appears in the ad platform.",
                    "Check that the conversion tag fires on the thank-you page and that it was not removed in a site update.",
                    "Halve the budget until conversions show up again.",
                    "If tracking works, review the landing page: the offer may not match the ad.",
                ],
                "target": f"First conversions recorded within 3 days at a CPA near {bench['cpa']:,.0f}.",
            }
        cut = 1.0 if confidence != "low" else 0.5
        return {
            "action": "pause", "title": "Pause it and move the budget" if cut == 1 else "Halve the budget while you investigate",
            "budget_change": _num(-spend * cut, 2), "budget_change_pct": _num(-cut * 100, 1),
            "steps": [
                "Pause the campaign (or halve it if it has a brand or awareness purpose you must keep).",
                "Confirm conversion tracking works so the result is not a measurement error.",
                "Rebuild with a narrower audience and a new ad before relaunching with a small test budget.",
            ],
            "target": f"Relaunch only with a test budget of about {spend * 0.1:,.0f} and stop again if it gets no conversions.",
        }

    if "unprofitable" in ids:
        cut = 0.5 if c["roas"] < 0.5 else 0.3
        main = "conversion" if "low_conversion_rate" in ids else "click" if ids & {"low_ctr", "creative_fatigue"} else "value"
        fix = {
            "conversion": "Fix the landing page: match the headline to the ad, shorten the form, and check mobile speed.",
            "click": "Refresh the ad creative and tighten targeting to the audiences that do convert.",
            "value": "Exclude audiences, placements or keywords with the highest cost per conversion.",
        }[main]
        return {
            "action": "cut_and_fix", "title": f"Cut the budget by {cut * 100:.0f}% and fix what is broken",
            "budget_change": _num(-spend * cut, 2), "budget_change_pct": _num(-cut * 100, 1),
            "steps": [
                f"Reduce spend by {cut * 100:.0f}% now to limit losses.",
                fix,
                "Lower bids or switch to a target-ROAS bid strategy so the platform stops buying unprofitable traffic.",
                "Review after 7 days; pause if ROAS is still below 1.",
            ],
            "target": f"ROAS above 1.0 (now {c['roas']:.2f}x), then toward the account average of {bench['roas']:.2f}x.",
        }

    if ids & {"expensive_cpa", "weak_return", "budget_burn"}:
        # Reaching here means ROAS >= 1: the campaign makes money, so cutting it would only lose profit.
        return {
            "action": "tighten_targeting", "title": "Tighten targeting to bring cost per customer down",
            "budget_change": 0.0, "budget_change_pct": 0.0,
            "steps": [
                "Find the audiences, keywords or placements with the highest CPA and exclude the worst ones.",
                "Shift bids toward the segments that convert below the account-average CPA.",
                "Keep the budget as it is: the campaign is profitable, so fix efficiency rather than cutting it.",
            ],
            "target": f"CPA below {bench['cpa'] * 1.5:,.0f} (now {c['cpa']:,.0f}; account average {bench['cpa']:,.0f}).",
        }

    if "low_conversion_rate" in ids:
        return {
            "action": "fix_landing_page", "title": "Fix the landing page",
            "budget_change": 0.0, "budget_change_pct": 0.0,
            "steps": [
                "Make sure the landing page repeats the ad's promise in its headline.",
                "Cut form fields to the minimum and test the page on a phone.",
                "A/B test the current page against the simplified one.",
            ],
            "target": f"Conversion rate near the account average of {bench['conversion_rate_pct']:.2f}% (now {c['conversion_rate_pct']:.2f}%).",
        }

    if ids & {"low_ctr", "creative_fatigue"}:
        return {
            "action": "refresh_creative", "title": "Refresh the ad and narrow the audience",
            "budget_change": 0.0, "budget_change_pct": 0.0,
            "steps": [
                "Launch two or three new image and headline variants.",
                "Exclude audiences that have seen the ad many times (cap frequency if the platform allows).",
                "Keep the winner once each variant has about 1,000 impressions.",
            ],
            "target": f"CTR back near the account average of {bench['ctr_pct']:.2f}% (now {c['ctr_pct']:.2f}%).",
        }

    # Only a falling trend: watch closely rather than cut.
    return {
        "action": "investigate_decline", "title": "Find out why results are falling",
        "budget_change": 0.0, "budget_change_pct": 0.0,
        "steps": [
            "Compare the last two weeks with the two before: did bids, audiences, creative or the landing page change?",
            "Check whether a competitor or seasonality explains the drop.",
            "Set an alert to cut spend by 20% if conversions keep falling next week.",
        ],
        "target": "Conversions per day back to the level of the first half of the period.",
    }


def _related(opp: dict[str, Any] | None) -> dict[str, Any] | None:
    """When Module 1 also flags this campaign, say so, so the two modules never silently disagree."""
    if not opp:
        return None
    return {
        "id": opp["id"], "score": opp["score"], "priority": opp["priority"],
        "signals": [x["label"] for x in opp["signals"]],
        "note": "This campaign also shows growth signals. Fix the problem here before scaling it, "
                "and do not move extra budget into it until the fix is confirmed.",
    }


def _account_alerts_from_daily(daily_rows: list[dict[str, Any]], trend_pct: float) -> list[dict[str, Any]]:
    alerts = []
    # Tracking outage: the most recent days have spend but zero conversions, after days with conversions.
    tail = 0
    for row in reversed(daily_rows):
        if float(row["spend"]) > 0 and int(row["conversions"]) == 0:
            tail += 1
        else:
            break
    earlier = daily_rows[: len(daily_rows) - tail]
    had_conversions = sum(int(r["conversions"]) for r in earlier) > 0 if tail < len(daily_rows) else False
    if tail >= 2 and had_conversions:
        alerts.append({
            "id": "account:tracking_outage", "severity": "critical", "title": "Possible conversion-tracking outage",
            "detail": f"The last {tail} days have spend across the account but zero conversions, after conversions earlier in the period.",
            "steps": ["Place a test conversion and check it appears in every ad platform.",
                      "Check for recent website releases, tag manager changes or consent-banner changes.",
                      "Hold budget increases until tracking is confirmed."],
        })
    if trend_pct <= -15:
        alerts.append({
            "id": "account:declining", "severity": "high", "title": "Conversions are falling across the account",
            "detail": f"Account conversions are down {abs(trend_pct):.0f}% in the second half of the period vs the first.",
            "steps": ["Check which campaigns account for most of the drop (see the list below).",
                      "Look for site, offer, pricing or seasonal changes that affect every channel."],
        })
    return alerts


def _account_alerts(df: pd.DataFrame, trend_pct: float) -> list[dict[str, Any]]:
    daily = df.groupby("date", as_index=False)[["spend", "conversions"]].sum().sort_values("date")
    rows = [{"date": str(r.date), "spend": float(r.spend), "conversions": int(r.conversions)} for r in daily.itertuples(index=False)]
    return _account_alerts_from_daily(rows, trend_pct)


def _reallocation(freed: float, opportunities: list[dict[str, Any]], failing: set[str]) -> dict[str, Any]:
    """Offer freed budget to Module 1's opportunities, in proportion to each one's recommended increase."""
    if freed <= 0:
        return {"freed_budget": 0.0, "moves": [], "allocated": 0.0, "unallocated": 0.0, "expected_revenue": 0.0}
    opps = [o for o in opportunities
            if o["campaign"] not in failing and o["recommendation"]["budget_change"] > 0]
    capacity = sum(o["recommendation"]["budget_change"] for o in opps)
    moves, allocated, revenue = [], 0.0, 0.0
    for o in opps:
        share = o["recommendation"]["budget_change"] / capacity if capacity else 0
        amount = min(o["recommendation"]["budget_change"], freed * share)
        rev = amount * o["metrics"]["roas"] * MARGINAL_EFFICIENCY
        allocated += amount
        revenue += rev
        moves.append({"to_campaign": o["campaign"], "amount": _num(amount, 2), "observed_roas": o["metrics"]["roas"],
                      "expected_revenue": _num(rev, 2), "opportunity_score": o["score"]})
    return {"freed_budget": _num(freed, 2), "moves": moves, "allocated": _num(allocated, 2),
            "unallocated": _num(freed - allocated, 2), "expected_revenue": _num(revenue, 2)}


def _detect_failures_core(
    data: dict[str, Any],
    halves: dict[str, dict[str, Any]],
    account_alerts: list[dict[str, Any]],
    opportunities_result: dict[str, Any],
) -> dict[str, Any]:
    bench = _benchmarks(data["overall"])
    opportunities = {o["campaign"]: o for o in opportunities_result["opportunities"]}

    failures: list[dict[str, Any]] = []
    for c in data["campaigns"]:
        h = halves.get(c["campaign"], {"active_days": 0, "conversion_change_pct": None, "ctr_change_pct": None, "early_conversions_per_day": None})
        signals = _signals(c, bench, h)
        if not signals:
            continue
        confidence = _confidence(c["clicks"], c["conversions"], h["active_days"])
        raw = sum(x["weight"] for x in signals)
        score = int(round(min(100, raw * 1.2) * CONFIDENCE_SCORE_FACTOR[confidence]))
        severity = "critical" if score >= 70 else "high" if score >= 45 else "medium" if score >= 25 else "low"
        primary = max(signals, key=lambda x: x["weight"])
        strategy = _strategy(c, signals, confidence, bench)
        money = _money_at_risk(c, bench)
        failures.append({
            "id": f"failure:{strategy['action']}:{c['campaign']}",
            "campaign": c["campaign"],
            "title": f"{c['campaign']}: {primary['label']}",
            "severity": severity,
            "score": score,
            "confidence": confidence,
            "confidence_value": CONFIDENCE_VALUE[confidence],
            "diagnosis": {"stage": primary["stage"], **STAGES[primary["stage"]],
                          # A profitable campaign's "value" problem is cost, not loss: say so accurately.
                          **({"label": "Conversions cost far more than your account average"}
                             if primary["stage"] == "value" and c["roas"] >= 1 else {}),
                          "stages_affected": sorted({x["stage"] for x in signals})},
            "signals": signals,
            "reasons": [x["label"] for x in signals],
            "metrics": {**c, "active_days": h["active_days"], "conversion_change_pct": h["conversion_change_pct"],
                        "ctr_change_pct": h["ctr_change_pct"]},
            "funnel": {"impressions": c["impressions"], "clicks": c["clicks"], "conversions": c["conversions"],
                       "revenue": c["revenue"], "spend": c["spend"],
                       "ctr_pct": c["ctr_pct"], "conversion_rate_pct": c["conversion_rate_pct"], "roas": c["roas"],
                       "benchmark_ctr_pct": bench["ctr_pct"], "benchmark_conversion_rate_pct": bench["conversion_rate_pct"],
                       "benchmark_roas": bench["roas"]},
            "money": money,
            "strategy": strategy,
            "suggested_action": f"{strategy['title']}. {strategy['steps'][0]}",
            "related_opportunity": _related(opportunities.get(c["campaign"])),
        })

    failures.sort(key=lambda f: (f["score"], f["money"]["at_risk"]), reverse=True)

    failing = {f["campaign"] for f in failures}
    freed = sum(-f["strategy"]["budget_change"] for f in failures)
    total_at_risk = sum(f["money"]["at_risk"] for f in failures)
    total_excess = sum(f["money"]["excess_cost_vs_average"] for f in failures)
    trend = data["conversion_trend_pct"]
    days = len(data["daily_trends"])
    dates = [t["date"] for t in data["daily_trends"]]
    warnings = []
    if days < 7:
        warnings.append(f"Only {days} day(s) of data. Short periods can make normal swings look like failures.")
    if all(c["budget"] is None for c in data["campaigns"]):
        warnings.append("No budget column found, so budget-burn problems cannot be detected.")

    limit = max(50, int(settings.DATASET_TOP_CAMPAIGNS_LIMIT))
    severity_by_camp = {f["campaign"]: f["severity"] for f in failures}
    sorted_campaigns = sorted(data["campaigns"], key=lambda c: c["spend"], reverse=True)

    return {
        "failures": failures[:limit],
        "count": len(failures),
        "account_alerts": account_alerts,
        "benchmarks": bench,
        "conversion_trend_pct": trend,
        "summary": {
            "campaigns_analyzed": len(data["campaigns"]),
            "campaigns_flagged": len(failing),
            "by_severity": {s: sum(1 for f in failures if f["severity"] == s) for s in ("critical", "high", "medium", "low")},
            "money_at_risk": _num(total_at_risk, 2),
            "share_of_spend_at_risk_pct": _num(_safe_div(total_at_risk, data["overall"]["spend"]) * 100, 1),
            "excess_cost_vs_average": _num(total_excess, 2),
            "recommended_budget_cut": _num(freed, 2),
            "current_spend": data["overall"]["spend"],
            "current_revenue": data["overall"]["revenue"],
            "period_start": dates[0] if dates else None,
            "period_end": dates[-1] if dates else None,
        },
        "campaigns": [
            {"campaign": c["campaign"], "spend": c["spend"], "revenue": c["revenue"], "roas": c["roas"],
             "cpa": c["cpa"], "conversions": c["conversions"],
             "severity": severity_by_camp.get(c["campaign"])}
            for c in sorted_campaigns[:limit]
        ],
        "reallocation": _reallocation(freed, sorted(opportunities.values(), key=lambda o: o["score"], reverse=True), failing),
        "data_warnings": warnings,
        "assumptions": [
            "Money at risk is spend with no conversions plus the loss on campaigns below 1.0x ROAS.",
            "Excess cost is what flagged campaigns paid above the account-average CPA for the conversions they got.",
            "Budget is only cut on campaigns that lose money; profitable campaigns get efficiency fixes instead.",
            "Benchmarks are your own account averages for the uploaded period, not industry figures.",
            f"Reallocated budget is assumed to earn {int(MARGINAL_EFFICIENCY * 100)}% of the receiving campaign's observed ROAS.",
        ],
        "model": {"name": MODEL_NAME, "version": MODEL_VERSION},
    }


def detect_failures(records: list[dict[str, Any]]) -> dict[str, Any]:
    data = summarize(records)
    df = add_kpis(frame(records))
    halves = _halves(df)
    alerts = _account_alerts(df, data["conversion_trend_pct"])
    opps = detect_opportunities(records)
    return _detect_failures_core(data, halves, alerts, opps)


def detect_failures_from_stats(
    overall_summary: dict[str, Any],
    campaign_rows: list[dict[str, Any]],
    daily_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    data = summarize_from_stats(overall_summary, campaign_rows, daily_rows)
    halves = {
        str(c["campaign"]): {
            "active_days": int(c["active_days"]),
            "conversion_change_pct": c.get("conversion_change_pct"),
            "ctr_change_pct": c.get("ctr_change_pct"),
            "early_conversions_per_day": c.get("early_conversions_per_day"),
        }
        for c in campaign_rows
    }
    alerts = _account_alerts_from_daily(daily_rows, data["conversion_trend_pct"])
    opps = detect_opportunities_from_stats(overall_summary, campaign_rows, daily_rows)
    return _detect_failures_core(data, halves, alerts, opps)
