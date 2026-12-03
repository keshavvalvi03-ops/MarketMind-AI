from __future__ import annotations

from typing import Any
import numpy as np
import pandas as pd

REQUIRED = {"date", "campaign", "spend", "impressions", "clicks", "conversions", "revenue"}


def frame(records: list[dict[str, Any]]) -> pd.DataFrame:
    """Convert already-validated records to a normalized dataframe."""
    df = pd.DataFrame(records)
    missing = REQUIRED - set(df.columns)
    if missing:
        raise ValueError(f"Missing required fields: {', '.join(sorted(missing))}")
    df["date"] = pd.to_datetime(df["date"], errors="raise").dt.date
    for col in ("spend", "impressions", "clicks", "conversions", "revenue"):
        df[col] = pd.to_numeric(df[col], errors="raise")
    if "budget" not in df:
        df["budget"] = np.nan
    else:
        df["budget"] = pd.to_numeric(df["budget"], errors="coerce")
    return df.sort_values("date").reset_index(drop=True)


def _safe_div(numerator: Any, denominator: Any) -> Any:
    n = np.asarray(numerator, dtype=float)
    d = np.asarray(denominator, dtype=float)
    result = np.divide(n, d, out=np.zeros(np.broadcast_shapes(n.shape, d.shape), dtype=float), where=d != 0)
    return float(result) if result.ndim == 0 else result


def add_kpis(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["ctr"] = _safe_div(out["clicks"], out["impressions"]) * 100
    out["cpc"] = _safe_div(out["spend"], out["clicks"])
    out["cpa"] = _safe_div(out["spend"], out["conversions"])
    out["roas"] = _safe_div(out["revenue"], out["spend"])
    out["conversion_rate"] = _safe_div(out["conversions"], out["clicks"]) * 100
    return out


def _num(value: Any, digits: int = 4) -> float:
    v = float(value)
    return round(v, digits) if np.isfinite(v) else 0.0


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    df = add_kpis(frame(records))
    spend, impressions, clicks, conversions, revenue = [float(df[c].sum()) for c in ("spend", "impressions", "clicks", "conversions", "revenue")]
    overall = {
        "spend": _num(spend), "impressions": int(impressions), "clicks": int(clicks),
        "conversions": int(conversions), "revenue": _num(revenue),
        "ctr_pct": _num(_safe_div(clicks, impressions) * 100),
        "cpc": _num(_safe_div(spend, clicks)), "cpa": _num(_safe_div(spend, conversions)),
        "roas": _num(_safe_div(revenue, spend)),
        "conversion_rate_pct": _num(_safe_div(conversions, clicks) * 100),
    }
    grouped = df.groupby("campaign", dropna=False).agg(
        spend=("spend", "sum"), impressions=("impressions", "sum"), clicks=("clicks", "sum"),
        conversions=("conversions", "sum"), revenue=("revenue", "sum"),
        budget=("budget", "max"), last_date=("date", "max"),
    ).reset_index()
    campaigns = []
    for r in grouped.to_dict("records"):
        s, imp, clk, conv, rev = (float(r[k]) for k in ("spend", "impressions", "clicks", "conversions", "revenue"))
        campaigns.append({
            "campaign": str(r["campaign"]), "spend": _num(s), "impressions": int(imp), "clicks": int(clk),
            "conversions": int(conv), "revenue": _num(rev), "budget": None if pd.isna(r["budget"]) else _num(r["budget"]),
            "ctr_pct": _num(_safe_div(clk, imp) * 100), "cpc": _num(_safe_div(s, clk)),
            "cpa": _num(_safe_div(s, conv)), "roas": _num(_safe_div(rev, s)),
            "conversion_rate_pct": _num(_safe_div(conv, clk) * 100), "last_date": str(r["last_date"]),
        })
    daily = df.groupby("date").agg(spend=("spend", "sum"), clicks=("clicks", "sum"), conversions=("conversions", "sum"), revenue=("revenue", "sum")).reset_index()
    trends = [{"date": str(r.date), "spend": _num(r.spend), "clicks": int(r.clicks), "conversions": int(r.conversions), "revenue": _num(r.revenue)} for r in daily.itertuples(index=False)]
    # Relative change compares the first and second halves; when either half is zero, report 0 rather than infinity.
    mid = max(1, len(daily) // 2)
    first = float(daily.iloc[:mid]["conversions"].sum())
    second = float(daily.iloc[mid:]["conversions"].sum())
    growth = ((second - first) / first * 100) if first else (100.0 if second > 0 else 0.0)
    return {"overall": overall, "campaigns": campaigns, "daily_trends": trends, "conversion_trend_pct": _num(growth, 2), "record_count": int(len(df))}


def summarize_from_stats(
    overall_summary: dict[str, Any],
    campaign_rows: list[dict[str, Any]],
    daily_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build the standard summarize() payload from pre-aggregated dataset stats."""
    campaigns = []
    for r in campaign_rows:
        s = float(r["spend"])
        imp = int(r["impressions"])
        clk = int(r["clicks"])
        conv = int(r["conversions"])
        rev = float(r["revenue"])
        campaigns.append({
            "campaign": str(r["campaign"]),
            "spend": _num(s),
            "impressions": imp,
            "clicks": clk,
            "conversions": conv,
            "revenue": _num(rev),
            "budget": None if r.get("budget") is None else _num(r["budget"]),
            "ctr_pct": _num(_safe_div(clk, imp) * 100),
            "cpc": _num(_safe_div(s, clk)),
            "cpa": _num(_safe_div(s, conv)),
            "roas": _num(_safe_div(rev, s)),
            "conversion_rate_pct": _num(_safe_div(conv, clk) * 100),
            "last_date": str(r["last_date"]),
        })
    campaigns.sort(key=lambda c: c["campaign"])
    trends = [
        {
            "date": str(d["date"]),
            "spend": _num(d["spend"]),
            "clicks": int(d["clicks"]),
            "conversions": int(d["conversions"]),
            "revenue": _num(d["revenue"]),
        }
        for d in daily_rows
    ]
    return {
        "overall": overall_summary["overall"],
        "campaigns": campaigns,
        "daily_trends": trends,
        "conversion_trend_pct": overall_summary.get("conversion_trend_pct", 0.0),
        "record_count": int(overall_summary.get("record_count", 0)),
    }


def detect_opportunities(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Module 1 entry point. Implementation lives in ``opportunity_detection`` (imported lazily to avoid a cycle)."""
    from app.services.opportunity_detection import detect_opportunities as _detect

    return _detect(records)


def detect_failures(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Module 2 entry point. Implementation lives in ``failure_detection`` (imported lazily to avoid a cycle)."""
    from app.services.failure_detection import detect_failures as _detect

    return _detect(records)


def simulate_budget(records: list[dict[str, Any]], total_budget: float, strategy: str = "performance", max_change_pct: float = 30) -> dict[str, Any]:
    return simulate_budget_from_campaigns(summarize(records)["campaigns"], total_budget, strategy, max_change_pct)


def simulate_budget_from_campaigns(
    data: list[dict[str, Any]], total_budget: float, strategy: str = "performance", max_change_pct: float = 30
) -> dict[str, Any]:
    if not data:
        raise ValueError("No campaigns to simulate")
    names = [c["campaign"] for c in data]
    current = np.array([max(0.0, c["spend"]) for c in data], dtype=float)
    # Use conservative smoothed efficiency to avoid dividing by zero and to reduce tiny-sample bias.
    weights = np.array([max(0.05, min(10.0, c["roas"])) * np.sqrt(max(1, c["conversions"])) for c in data], dtype=float)
    if strategy == "equal":
        weights = np.ones(len(data), dtype=float)
    elif strategy == "preserve":
        weights = current.copy()
        if weights.sum() == 0:
            weights = np.ones(len(data), dtype=float)
    elif strategy != "performance":
        raise ValueError("strategy must be performance, equal, or preserve")
    proposed = total_budget * weights / weights.sum()
    # Bound each proposed allocation relative to current spend; if all bounds conflict with requested total,
    # renormalize the bounded values to meet the requested total (explicitly marked as normalized).
    if current.sum() > 0 and max_change_pct < 100:
        lower = current * (1 - max_change_pct / 100)
        upper = current * (1 + max_change_pct / 100)
        bounded = np.clip(proposed, lower, upper)
        normalized = not np.isclose(bounded.sum(), total_budget)
        if normalized:
            bounded = bounded * (total_budget / bounded.sum()) if bounded.sum() else proposed
        proposed = bounded
    elif current.sum() == 0:
        normalized = False
    else:
        normalized = False
    results = []
    projected_revenue = 0.0
    current_revenue = 0.0
    for c, budget in zip(data, proposed):
        # Assumes observed ROAS remains constant; it is a scenario estimate, not a forecast guarantee.
        rev = float(budget) * float(c["roas"])
        projected_revenue += rev
        current_revenue += c["revenue"]
        results.append({"campaign": c["campaign"], "current_spend": c["spend"], "proposed_budget": _num(budget), "budget_delta": _num(float(budget) - c["spend"]), "observed_roas": c["roas"], "estimated_revenue": _num(rev)})
    return {"strategy": strategy, "requested_total_budget": _num(total_budget), "allocated_total_budget": _num(sum(x["proposed_budget"] for x in results)), "allocations": results, "baseline_revenue": _num(current_revenue), "estimated_revenue": _num(projected_revenue), "estimated_revenue_delta": _num(projected_revenue - current_revenue), "bounds_renormalized": bool(normalized), "assumptions": ["Historical ROAS is assumed to remain constant as budget changes.", "This is a deterministic scenario estimate, not a causal forecast.", "Small samples and market saturation can make results materially different."]}
