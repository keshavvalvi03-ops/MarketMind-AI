# Module 2: Failure Detection

Detects underperforming campaigns, shows where each one breaks down, and suggests a corrective strategy.
Code: `app/services/failure_detection.py` (engine), `POST /api/v1/marketing/failures` (API),
`frontend/src/pages/Failures.jsx` (UI, route `/failures`).

## Signals

Every campaign is compared with the account's own blended KPIs for the uploaded period (same benchmarks as Module 1).

| Signal | Funnel stage | Fires when | Weight |
|---|---|---|---|
| `zero_conversions` | conversion | spend ≥ 50 and no conversions | 35 |
| `unprofitable` | value | has conversions, spend ≥ 20, ROAS < 1 | 30 |
| `weak_return` | value | (if profitable) ROAS < 0.5 × account ROAS | 15 |
| `expensive_cpa` | value | CPA ≥ 2 × account CPA | 20 |
| `low_ctr` | click | ≥ 1,000 impressions and CTR < 0.5% or < 0.5 × account CTR | 15 |
| `low_conversion_rate` | conversion | ≥ 30 clicks and conversion rate < 1% or < 0.5 × account | 20 |
| `declining_conversions` | trend | ≥ 4 days, conversions/day down ≥ 25% (later half vs earlier half) | 20 |
| `creative_fatigue` | click | ≥ 1,000 impressions, CTR down ≥ 25% (later half vs earlier half) | 15 |
| `budget_burn` | pacing | ≥ 90% of stated budget used and ROAS < 1 | 15 |

The heaviest signal decides the **diagnosis** (where the funnel breaks).

## Severity and confidence

- Confidence: **high** = ≥ 7 active days and (≥ 200 clicks or ≥ 30 conversions); **medium** = ≥ 3 days and ≥ 30 clicks; else **low**.
- Score = min(100, sum of weights × 1.2) × confidence factor (1.0 / 0.9 / 0.75).
- Severity: critical ≥ 70, high ≥ 45, medium ≥ 25, else low.

## Corrective strategies (first match wins)

| Strategy | When | Budget change |
|---|---|---|
| `check_tracking` | zero conversions but CTR near normal and ≥ 30 clicks (likely a measurement problem) | −50% |
| `pause` | zero conversions otherwise | −100% (−50% if low confidence) |
| `cut_and_fix` | ROAS < 1 | −50% if ROAS < 0.5, else −30%; fix chosen from the weakest funnel stage |
| `tighten_targeting` | profitable but expensive CPA or weak return | none (profitable campaigns are never cut) |
| `fix_landing_page` | low conversion rate | none |
| `refresh_creative` | low or fading CTR | none |
| `investigate_decline` | only a falling trend | none |

Each strategy has steps and a measurable "fixed when" target.

## Money

- **No-return spend (money at risk)**: spend with zero conversions, plus the loss (spend − revenue) when ROAS < 1.
- **Excess cost vs average**: what was paid above the account-average CPA for the same conversions (efficiency, not waste).

## Account alerts

- `account:tracking_outage`: the last ≥ 2 days have spend but zero conversions across the account, after earlier conversions.
- `account:declining`: account conversions down ≥ 15% in the second half of the period.

## Working with Module 1

- `related_opportunity` is set when Module 1 also flags the campaign, with a note to fix the problem before scaling.
- `reallocation` offers the budget freed by cuts to Module 1's opportunities (excluding any flagged campaign), in proportion
  to each one's recommended increase and never more than it. Any remainder is reported as `unallocated` to hold back.

Legacy fields `reasons`, `severity`, `metrics`, `suggested_action`, `count` are kept.
Saving findings to the `recommendations` table and outcome tracking belong to supporting services 3 and 4.
