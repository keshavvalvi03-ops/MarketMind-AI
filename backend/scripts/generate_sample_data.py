"""Regenerate app/data/sample_marketing_data.csv (deterministic).

Run from backend/:  python -m scripts.generate_sample_data

Six campaigns over 28 days, each with a story the detectors should find:
- Search - Brand / Meta - Retargeting / Search - Generic: profitable with unspent budget (Module 1)
- LinkedIn - B2B Leads: modest ROAS but conversions rising (Module 1, low priority)
- Meta - Lookalike: barely breaks even, expensive CPA, conversions declining (Module 2)
- Display - Awareness: weak CTR that keeps falling, no conversions, budget almost gone (Module 2)
"""
from __future__ import annotations

import csv
import math
import random
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "app" / "data" / "sample_marketing_data.csv"

# name: (platform, period budget, daily spend, CTR %, conversion rate %, revenue per conversion,
#        daily conversion growth, daily CTR drift, CPM)
CAMPAIGNS = {
    "Search - Brand": ("google_ads", 60000, 1500, 6.0, 5.0, 700, 0.000, 0.000, 300),
    "Search - Generic": ("google_ads", 90000, 2600, 2.4, 3.2, 1500, 0.000, 0.000, 300),
    "Meta - Retargeting": ("meta_ads", 50000, 1000, 1.1, 7.5, 1300, 0.020, 0.000, 220),
    "Meta - Lookalike": ("meta_ads", 80000, 2400, 1.2, 2.2, 1200, -0.022, 0.000, 220),
    "Display - Awareness": ("google_ads", 40000, 1400, 0.32, 0.0, 1100, 0.000, -0.018, 150),
    "LinkedIn - B2B Leads": ("linkedin_ads", 70000, 2200, 0.9, 2.0, 2600, 0.025, 0.000, 400),
}


def generate(days: int = 28, start: date = date(2026, 9, 21), seed: int = 7) -> list[dict]:
    rnd = random.Random(seed)
    rows = []
    for d in range(days):
        day = start + timedelta(days=d)
        for name, (platform, budget, spend0, ctr, cr, rpc, growth, ctr_drift, cpm) in CAMPAIGNS.items():
            wave = 1 + 0.08 * math.sin(d / 3)
            spend = round(spend0 * (1 + rnd.uniform(-0.1, 0.1)), 2)
            impressions = int(spend / cpm * 1000)
            day_ctr = max(0.05, ctr * (1 + ctr_drift * d))
            clicks = int(impressions * day_ctr / 100 * rnd.uniform(0.9, 1.1) * (1 + max(growth, 0) * d * 0.3))
            conv_rate = cr / 100 * max(0.1, 1 + growth * d) * wave * rnd.uniform(0.85, 1.15)
            conversions = min(clicks, int(round(clicks * conv_rate)))
            revenue = round(conversions * rpc * rnd.uniform(0.9, 1.1), 2)
            rows.append({"date": day.isoformat(), "campaign": name, "platform": platform, "spend": spend,
                         "impressions": impressions, "clicks": clicks, "conversions": conversions,
                         "revenue": revenue, "budget": budget})
    return rows


if __name__ == "__main__":
    data = generate()
    with open(OUT, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(data[0]))
        writer.writeheader()
        writer.writerows(data)
    print(f"Wrote {len(data)} rows to {OUT}")
