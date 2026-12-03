# Module 1: Opportunity Detection

Finds campaigns with room to grow and recommends what to do about each one.
Code: `app/services/opportunity_detection.py` (engine), `POST /api/v1/marketing/opportunities` (API),
`frontend/src/pages/Opportunities.jsx` (UI, route `/opportunities`).

## Signals

Every campaign is compared with the account's own blended KPIs for the uploaded period.

| Signal | Fires when | Weight |
|---|---|---|
| `budget_headroom` | budget set, < 80% spent, ROAS ≥ 2, has conversions | 25 |
| `high_roas` | ROAS ≥ 3 and ≥ 3 conversions | 25 |
| `beats_portfolio_roas` | (if not `high_roas`) ROAS ≥ 1.25 × account and ≥ 1.5, ≥ 3 conversions | 15 |
| `efficient_cpa` | profitable, CPA ≤ 80% of account CPA, ≥ 3 conversions | 15 |
| `strong_engagement` | profitable, CTR ≥ 2% and conversion rate ≥ 3% | 15 |
| `rising_momentum` | profitable, ≥ 4 active days, daily conversions up ≥ 20% (later half vs earlier half) | 20 |
| `creative_upside` | profitable, CTR below account but conversion rate ≥ 1.5 × account, ≥ 1,000 impressions | 10 |

A campaign with ROAS below 1 is never reported as an opportunity (that is Module 2).

## Score, priority, confidence

- Confidence: **high** = ≥ 30 conversions and ≥ 7 active days; **medium** = ≥ 10 and ≥ 3; else **low**.
- Score = min(100, sum of weights × 1.2) × confidence factor (1.0 / 0.9 / 0.75).
- Priority: high ≥ 60, medium ≥ 35, else low.

## Recommendations

- **Scale budget**: +20% / 15% / 10% of observed spend by confidence. Momentum alone gets 10%.
- **Use unspent budget**: when `budget_headroom` fires, 1.5 × the normal step, capped at the unspent amount.
- **Refresh creative**: no budget change; impact assumes CTR rises to the account average.
- Expected revenue uses 70% of observed ROAS on new budget (diminishing returns).
- Each recommendation has steps and guardrails (stop if CPA rises > 30% or ROAS falls below max(1, 0.7 × current)).

The response also includes portfolio totals (`summary`), benchmarks, every campaign's ROAS for comparison,
data-quality warnings (short period, < 30 conversions, no budget column) and the assumptions above.
Legacy fields `reasons`, `suggested_action`, `count`, `trend_signal`, `conversion_trend_pct` are kept.

## Not in scope for Module 1

Saving findings to the `recommendations` table and tracking outcomes belong to supporting services 3 and 4.
The engine returns `id` (a stable dedupe key) and `model` name/version so persistence can be added without changing it.
