# Marketing Analytics API

All endpoints are mounted below `/api/v1/marketing`.

## Accepted record format

Each observation represents one campaign on one date. Required fields are `date` (ISO date), `campaign`, `spend`, `impressions`, `clicks`, `conversions`, and `revenue`. Optional fields are `budget` and `platform`.

```json
{
  "date": "2026-10-01",
  "campaign": "Autumn Search",
  "spend": 125.50,
  "impressions": 12000,
  "clicks": 360,
  "conversions": 24,
  "revenue": 630,
  "budget": 200,
  "platform": "Google Ads"
}
```

### Column mapping on upload

`POST /ingest` first maps the file's columns onto these fields (`app/services/ingest_normalize.py`): names are matched case-insensitively against common aliases (for example `Campaign Name`, `Amount Spent`, `Acquisition_Cost` → `spend`, `Channel_Used` → `platform`, `Purchases` → `conversions`), unused columns are ignored and listed in `ignored_columns`, numbers such as `$16,174.00` or `₹1,250` are cleaned, and dates like `05/10/2026` (day first) are converted to ISO. If there is no conversions column but there is a conversion-rate column, `conversions = clicks × rate`; if there is no revenue column, `revenue = spend × ROAS` or `spend × (1 + ROI)`. The response reports `column_mapping`, `ignored_columns` and `derived`. Files missing a required field get one clear error listing the missing columns; customer-level datasets (one row per customer, e.g. Income/Kidhome/MntWines) are identified as such.

Validation rejects negative values, clicks greater than impressions, conversions greater than clicks, malformed dates, and unknown fields. Upload errors identify the invalid row (up to 100 detailed row errors per response).

## Endpoints

- `POST /ingest` — multipart form field named `file`, accepts `.csv` or `.json` up to 50 MB (set `MAX_UPLOAD_MB`; at most `MAX_UPLOAD_RECORDS` rows, default 1,000,000) and returns validation count plus analytics. JSON can be an array or `{ "data": [...] }` / `{ "records": [...] }`.
- `POST /summary` — JSON body `{ "records": [ ... ] }`; returns aggregate KPIs, campaign KPIs, daily trends, and a first-half vs second-half conversion comparison.
- `POST /opportunities` — same body; Module 1. Returns ranked growth opportunities, each with a 0–100 score, priority, confidence, the signals that fired (with numbers), a comparison to account averages, and a concrete recommendation (budget change, expected revenue/conversions, steps, guardrails). See `docs/MODULE_1_OPPORTUNITY_DETECTION.md`.
- `GET /sample-data` — a validated 28-day, 6-campaign demo dataset.
- `POST /ingest?include_records=true` — also returns the validated rows so clients can reuse them.
- `POST /failures` — same body; Module 2. Returns underperforming campaigns, each with a severity score, a diagnosis of where the funnel breaks, the signals that fired, money at risk, a corrective strategy (budget change, steps, target), a link to any Module 1 finding for the same campaign, plus account-level alerts (tracking outage, account-wide decline) and a plan to move freed budget into Module 1's opportunities. See `docs/MODULE_2_FAILURE_DETECTION.md`.
- `POST /scenario` — JSON body `{ "records": [ ... ], "total_budget": 1000, "strategy": "performance", "max_change_pct": 30 }`. Strategies: `performance`, `equal`, `preserve`.

## KPI definitions

- CTR (%) = clicks / impressions × 100
- CPC = spend / clicks
- CPA = spend / conversions
- ROAS = revenue / spend
- Conversion rate (%) = conversions / clicks

Zero denominators return zero so responses remain finite. These KPIs are based on totals for aggregate ratios, not averages of daily ratios.

## Important assumptions

- Opportunity/failure thresholds are transparent rule-based heuristics, not a trained ML model. Tune them to your business, channel, and attribution window.
- `budget` is interpreted as the budget for the reporting period in the uploaded dataset.
- Scenario revenue is estimated by applying historical campaign ROAS to the proposed budget. This is not a causal forecast; saturation and marginal performance changes are not modeled.
- Upload processing is stateless. It does not persist the uploaded records to PostgreSQL. Persisting records requires a deliberate schema/retention decision and is separate from this API implementation.


## Chatbot (Module 3)

- `POST /api/v1/chat` — answer a question about the supplied records. See `docs/MODULE_3_CHATBOT.md`.
- `GET /api/v1/chat/status` — whether an LLM is configured.
