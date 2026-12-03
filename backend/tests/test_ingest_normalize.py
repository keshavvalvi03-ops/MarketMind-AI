"""Unit tests for upload column mapping (pure Python, no database or web server needed)."""
import pytest

from app.services.ingest_normalize import ColumnMappingError, normalize_rows


def test_canonical_columns_pass_through_unchanged():
    rows = [{"date": "2026-10-01", "campaign": "A", "spend": 10.5, "impressions": 1000, "clicks": 20, "conversions": 2, "revenue": 50, "platform": "google_ads"}]
    out, report = normalize_rows(rows)
    assert out == rows
    assert report["ignored_columns"] == []


def test_aliases_are_mapped_and_extra_columns_ignored():
    rows = [{"Day": "05/10/2026", "Campaign Name": "Diwali Sale", "Amount Spent (INR)": "₹1,250.50", "Impressions": "12,000",
             "Link Clicks": "300", "Purchases": "12", "Purchase Value": "9,000", "Ad Set Notes": "x"}]
    out, report = normalize_rows(rows)
    assert out[0] == {"date": "2026-10-05", "campaign": "Diwali Sale", "spend": 1250.5, "impressions": 12000, "clicks": 300, "conversions": 12, "revenue": 9000.0}
    assert "Ad Set Notes" in report["ignored_columns"]


def test_kaggle_campaign_performance_style_file_is_derived():
    rows = [{"Campaign_ID": 1, "Company": "Innovate", "Campaign_Type": "Email", "Channel_Used": "Google Ads", "Conversion_Rate": 0.04,
             "Acquisition_Cost": "$16,174.00", "ROI": 6.29, "Clicks": 506, "Impressions": 1922, "Date": "2021-01-01"}]
    out, report = normalize_rows(rows)
    r = out[0]
    assert (r["campaign"], r["platform"], r["spend"], r["clicks"], r["conversions"]) == ("1", "Google Ads", 16174.0, 506, 20)
    assert r["revenue"] == pytest.approx(16174.0 * 7.29)
    assert len(report["derived"]) == 2


def test_customer_level_dataset_gets_a_clear_error():
    rows = [{"Income": 58138, "Kidhome": 0, "Teenhome": 0, "Recency": 58, "MntWines": 635, "AcceptedCmp1": 0, "Response": 1}]
    with pytest.raises(ColumnMappingError) as exc:
        normalize_rows(rows)
    assert "customer-level" in exc.value.message
    assert exc.value.missing == ["date", "campaign", "spend", "impressions", "clicks", "conversions"]
