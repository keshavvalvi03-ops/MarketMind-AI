"""Map uploaded columns onto the MarketingRecord format before validation.

Real exports (Kaggle, Meta Ads, Google Ads, spreadsheets) rarely use our exact column names.
This module:
  * matches common aliases case-insensitively ("Ad Spend", "amount_spent" -> spend),
  * drops columns the app does not use instead of rejecting every row,
  * cleans numbers such as "$16,174.00", "Rs 1,200" or "4%",
  * derives `conversions` from a conversion-rate column and `revenue` from an ROI column when needed,
  * explains clearly which required columns are missing (and spots customer-level datasets).
Pure Python on purpose, so it can be unit-tested without the web stack.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

REQUIRED = ("date", "campaign", "spend", "impressions", "clicks", "conversions")
OPTIONAL = ("revenue", "budget", "platform")

# Ordered by priority: the first alias present in the file wins.
ALIASES: dict[str, tuple[str, ...]] = {
    "date": ("date", "day", "report_date", "reporting_date", "campaign_date", "date_start", "reporting_starts", "week", "month"),
    "campaign": ("campaign", "campaign_name", "campaign_title", "ad_set_name", "adset_name", "ad_name", "campaign_id", "xyz_campaign_id"),
    "spend": ("spend", "ad_spend", "amount_spent", "amount_spent_inr", "amount_spent_usd", "spent", "cost", "ad_spend_inr", "acquisition_cost"),
    "impressions": ("impressions", "impr", "views", "reach"),
    "clicks": ("clicks", "link_clicks", "clicks_all"),
    "conversions": ("conversions", "purchases", "orders", "results", "approved_conversion", "total_conversion", "conversion"),
    "revenue": ("revenue", "purchase_value", "conversion_value", "conversions_value", "sales", "revenue_inr", "total_revenue"),
    "budget": ("budget", "total_budget", "campaign_budget"),
    "platform": ("platform", "channel", "channel_used", "source", "network", "publisher_platform"),
}
CONVERSION_RATE = ("conversion_rate", "conv_rate", "cvr", "conversion_rate_pct")
ROI = ("roi", "return_on_investment")
ROAS = ("roas", "return_on_ad_spend", "purchase_roas")

# Columns that mean "one row per customer", not "one row per campaign per day".
CUSTOMER_LEVEL_HINTS = {"income", "kidhome", "teenhome", "recency", "mntwines", "acceptedcmp1", "customer_id", "age", "gender", "marital_status"}

NUMERIC = {"spend", "impressions", "clicks", "conversions", "revenue", "budget"}
INTEGER = {"impressions", "clicks", "conversions"}


class ColumnMappingError(ValueError):
    """Raised when the file cannot be mapped to the required columns."""

    def __init__(self, message: str, missing: list[str], found: list[str]):
        super().__init__(message)
        self.message, self.missing, self.found = message, missing, found


def _key(name: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")


def _to_number(value: Any) -> Any:
    """'$16,174.00' -> 16174.0, '4.5%' -> 4.5; leaves anything unparseable as-is for validation to report."""
    if value is None or isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    if text == "" or text.lower() in {"nan", "none", "null", "-"}:
        return None
    cleaned = re.sub(r"(?i)^(rs\.?|inr|usd)\s*", "", text)
    cleaned = re.sub(r"[,\s$₹€£%]", "", cleaned)
    try:
        return float(cleaned)
    except ValueError:
        return value


DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%m/%d/%Y", "%Y/%m/%d", "%d.%m.%Y", "%d-%b-%Y", "%d %b %Y", "%b %d, %Y")


def _to_iso_date(value: Any) -> Any:
    """Accept common date styles (day-first preferred, as in India); unparseable values are left for validation."""
    if value is None:
        return None
    text = str(value).strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}", text):
        return text[:10]
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return text


def _pick(columns: dict[str, str], aliases: tuple[str, ...]) -> str | None:
    for alias in aliases:
        if alias in columns:
            return columns[alias]
    return None


def build_mapping(headers: list[str]) -> dict[str, Any]:
    """Return {"fields": {target: source_column}, "conversion_rate": col|None, "roi": col|None, "roas": col|None, "ignored": [...]}."""
    columns = {}
    for h in headers:
        columns.setdefault(_key(h), h)
    fields = {}
    for target, aliases in ALIASES.items():
        src = _pick(columns, aliases)
        if src is not None and src not in fields.values():
            fields[target] = src
    extra = {
        "conversion_rate": _pick(columns, CONVERSION_RATE) if "conversions" not in fields else None,
        "roi": _pick(columns, ROI) if "revenue" not in fields else None,
        "roas": _pick(columns, ROAS) if "revenue" not in fields else None,
    }
    used = set(fields.values()) | {v for v in extra.values() if v}
    return {"fields": fields, **extra, "ignored": [h for h in headers if h not in used]}


def normalize_rows(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Rename, clean and derive columns. Returns (rows, report). Raises ColumnMappingError if required data is missing."""
    if not rows:
        return rows, {"column_mapping": {}, "ignored_columns": [], "derived": []}
    headers = list(dict.fromkeys(k for r in rows[:50] if isinstance(r, dict) for k in r))
    m = build_mapping(headers)
    fields = m["fields"]
    derived = []
    if "conversions" not in fields and m["conversion_rate"] and "clicks" in fields:
        derived.append(f"conversions = clicks x {m['conversion_rate']}")
    if "revenue" not in fields and "spend" in fields and (m["roas"] or m["roi"]):
        derived.append(f"revenue = spend x {m['roas']}" if m["roas"] else f"revenue = spend x (1 + {m['roi']})")

    missing = [f for f in REQUIRED if f not in fields and not (f == "conversions" and m["conversion_rate"] and "clicks" in fields)]
    if missing:
        keys = {_key(h) for h in headers}
        if keys & CUSTOMER_LEVEL_HINTS:
            hint = (" This looks like a customer-level dataset (one row per customer). MarketMind needs campaign "
                    "performance data: one row per campaign per day with spend, impressions, clicks and conversions.")
        else:
            hint = " Rename your columns to match, or export a campaign performance report from your ads platform."
        raise ColumnMappingError(f"Missing required column(s): {', '.join(missing)}.{hint}", missing, headers)

    out = []
    for r in rows:
        if not isinstance(r, dict):
            out.append(r)
            continue
        rec = {}
        for target, src in fields.items():
            v = r.get(src)
            rec[target] = _to_number(v) if target in NUMERIC else (None if v is None else v)
        for f in INTEGER:
            if isinstance(rec.get(f), float) and rec[f].is_integer():
                rec[f] = int(rec[f])
        if "conversions" not in fields:
            rate, clicks = _to_number(r.get(m["conversion_rate"])), rec.get("clicks")
            if isinstance(rate, (int, float)) and isinstance(clicks, int):
                frac = rate / 100 if rate > 1 else rate
                rec["conversions"] = min(clicks, max(0, round(clicks * frac)))
            else:
                rec["conversions"] = None
        if "revenue" not in fields and (m["roas"] or m["roi"]):
            spend = rec.get("spend")
            ratio = _to_number(r.get(m["roas"] or m["roi"]))
            if isinstance(spend, (int, float)) and isinstance(ratio, (int, float)):
                rec["revenue"] = round(max(0.0, spend * (ratio if m["roas"] else 1 + ratio)), 2)
        rec["date"] = _to_iso_date(rec.get("date"))
        if rec.get("campaign") is not None:
            rec["campaign"] = str(rec["campaign"])
        if rec.get("platform") is not None:
            rec["platform"] = str(rec["platform"])
        out.append({k: v for k, v in rec.items() if not (k in OPTIONAL and v is None)})
    report = {"column_mapping": fields, "ignored_columns": m["ignored"], "derived": derived}
    return out, report
