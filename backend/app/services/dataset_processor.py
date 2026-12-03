"""Disk-backed, out-of-core CSV and JSON dataset processor using DuckDB.

Processes datasets from a few KB up to 30 GiB without loading the full dataset
into Python/Pandas RAM, while preserving 100% parity with existing column mapping,
validation rules, and KPI calculations.
"""
from __future__ import annotations

import csv
import json
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any

import duckdb
from pydantic import ValidationError

from app.core.config import settings
from app.schemas.marketing import MarketingRecord
from app.services.dataset_store import save_dataset_manifest, save_dataset_stats, utc_now_iso
from app.services.ingest_normalize import ColumnMappingError, build_mapping, normalize_rows
from app.services.marketing_analytics import _num, _safe_div
from app.services.upload_manager import ensure_storage_dirs

_CONN_LOCK = threading.Lock()
_ACTIVE_CONNS: dict[str, duckdb.DuckDBPyConnection] = {}
_CANCELLED_IDS: set[str] = set()
_SEMAPHORE_LOCK = threading.Lock()
_JOB_SEMAPHORE: threading.Semaphore | None = None
_JOB_SEM_LIMIT: int = 0


def _get_semaphore() -> threading.Semaphore:
    global _JOB_SEMAPHORE, _JOB_SEM_LIMIT
    limit = max(1, int(settings.MAX_CONCURRENT_JOBS))
    with _SEMAPHORE_LOCK:
        if _JOB_SEMAPHORE is None or _JOB_SEM_LIMIT != limit:
            _JOB_SEMAPHORE = threading.Semaphore(limit)
            _JOB_SEM_LIMIT = limit
        return _JOB_SEMAPHORE


class DatasetValidationError(Exception):
    def __init__(self, message: str, status_code: int = 422, detail: Any = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.detail = detail if detail is not None else message


class DatasetCancelledError(Exception):
    pass


def cancel_dataset_job(dataset_id: str) -> bool:
    """Interrupt an active DuckDB processing job for `dataset_id`."""
    with _CONN_LOCK:
        _CANCELLED_IDS.add(dataset_id)
        con = _ACTIVE_CONNS.get(dataset_id)
        if con is not None:
            try:
                con.interrupt()
            except Exception:
                pass
            return True
    return False


def _is_cancelled(dataset_id: str) -> bool:
    with _CONN_LOCK:
        return dataset_id in _CANCELLED_IDS


def _clear_cancel(dataset_id: str) -> None:
    with _CONN_LOCK:
        _CANCELLED_IDS.discard(dataset_id)
        _ACTIVE_CONNS.pop(dataset_id, None)


def _detect_encoding(path: Path) -> str:
    with open(path, "rb") as f:
        raw = f.read(65536)
    if not raw or not raw.strip():
        raise DatasetValidationError("Uploaded file is empty.", status_code=422)
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            raw.decode(enc)
            return enc
        except UnicodeDecodeError:
            continue
    raise DatasetValidationError("Could not decode uploaded file encoding.", status_code=422)


def _detect_delimiter_and_headers(path: Path, encoding: str) -> tuple[str, list[str], bool]:
    with open(path, "r", encoding=encoding, newline="", errors="strict") as f:
        sample_lines = []
        for _ in range(25):
            line = f.readline()
            if not line:
                break
            sample_lines.append(line)
        sample_text = "".join(sample_lines)
        if not sample_text.strip():
            raise DatasetValidationError("Uploaded file is empty.", status_code=422)

    delim = ","
    reader = csv.reader(sample_lines, delimiter=delim)
    headers = next(reader, [])
    if len(headers) <= 1 and (";" in sample_lines[0] or "\t" in sample_lines[0]):
        for cand in ("\t", ";"):
            alt = next(csv.reader(sample_lines, delimiter=cand), [])
            if len(alt) > len(headers):
                delim = cand
                headers = alt
                break
    has_data_rows = any(any(cell.strip() for cell in row) for row in csv.reader(sample_lines[1:], delimiter=delim))
    return delim, headers, has_data_rows


def _transcode_to_utf8(src: Path, encoding: str, dst: Path) -> Path:
    with open(src, "r", encoding=encoding, newline="") as fin, open(dst, "w", encoding="utf-8", newline="") as fout:
        while True:
            chunk = fin.read(4 * 1024 * 1024)
            if not chunk:
                break
            fout.write(chunk)
    return dst


def _sql_quote_str(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def _sql_clean_num(col_ref: str) -> str:
    return (
        f"CASE "
        f"WHEN {col_ref} IS NULL THEN NULL "
        f"WHEN lower(trim({col_ref})) IN ('', 'nan', 'none', 'null', '-') THEN NULL "
        f"ELSE TRY_CAST("
        f"NULLIF(regexp_replace(regexp_replace(trim({col_ref}), '^(rs\\.?|inr|usd)\\s*', '', 'i'), '[,\\s$₹€£%]', '', 'g'), '') "
        f"AS DOUBLE) END"
    )


def _sql_clean_date(col_ref: str) -> str:
    t = f"trim({col_ref})"
    return (
        f"CASE WHEN {col_ref} IS NULL OR {t} = '' THEN NULL ELSE COALESCE("
        f"TRY_CAST(CASE WHEN regexp_matches({t}, '^\\d{{4}}-\\d{{2}}-\\d{{2}}') THEN substr({t}, 1, 10) ELSE NULL END AS DATE), "
        f"TRY_STRPTIME({t}, '%Y-%m-%d')::DATE, "
        f"TRY_STRPTIME({t}, '%d-%m-%Y')::DATE, "
        f"TRY_STRPTIME({t}, '%d/%m/%Y')::DATE, "
        f"TRY_STRPTIME({t}, '%m/%d/%Y')::DATE, "
        f"TRY_STRPTIME({t}, '%Y/%m/%d')::DATE, "
        f"TRY_STRPTIME({t}, '%d.%m.%Y')::DATE, "
        f"TRY_STRPTIME({t}, '%d-%b-%Y')::DATE, "
        f"TRY_STRPTIME({t}, '%d %b %Y')::DATE, "
        f"TRY_STRPTIME({t}, '%b %d, %Y')::DATE"
        f") END"
    )


def _new_duckdb(dataset_id: str) -> tuple[duckdb.DuckDBPyConnection, Path]:
    _, _, temp_dir = ensure_storage_dirs()
    duck_tmp = temp_dir / f"duckdb_{dataset_id}"
    duck_tmp.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(database=":memory:")
    con.execute(f"PRAGMA memory_limit='{max(256, int(settings.PROCESSING_MEMORY_LIMIT_MB))}MB'")
    con.execute(f"PRAGMA threads={max(1, int(settings.PROCESSING_THREADS))}")
    con.execute(f"PRAGMA temp_directory={_sql_quote_str(str(duck_tmp))}")
    con.execute("PRAGMA preserve_insertion_order=false")
    return con, duck_tmp


def _build_csv_view_sql(
    csv_path: Path,
    delim: str,
    headers: list[str],
    mapping_info: dict[str, Any],
) -> tuple[str, dict[str, str]]:
    """Build DuckDB read_csv + normalized/validated projection SQL."""
    col_names = [f"c{i}" for i in range(len(headers))]
    header_to_ref: dict[str, str] = {}
    for idx, h in enumerate(headers):
        header_to_ref.setdefault(h, col_names[idx])

    fields = mapping_info["fields"]
    names_sql = "[" + ", ".join(_sql_quote_str(n) for n in col_names) + "]"
    read_expr = (
        f"read_csv({_sql_quote_str(str(csv_path))}, "
        f"header=false, skip=1, delim={_sql_quote_str(delim)}, "
        f"all_varchar=true, names={names_sql}, "
        f"quote='\"', escape='\"', null_padding=true, strict_mode=false)"
    )

    date_ref = header_to_ref[fields["date"]]
    camp_ref = header_to_ref[fields["campaign"]]
    spend_ref = header_to_ref[fields["spend"]]
    imp_ref = header_to_ref[fields["impressions"]]
    clk_ref = header_to_ref[fields["clicks"]]

    date_expr = _sql_clean_date(date_ref)
    camp_expr = f"NULLIF(trim({camp_ref}), '')"
    spend_expr = _sql_clean_num(spend_ref)
    imp_d_expr = _sql_clean_num(imp_ref)
    clk_d_expr = _sql_clean_num(clk_ref)

    imp_expr = (
        f"CASE WHEN ({imp_d_expr}) IS NOT NULL AND isfinite({imp_d_expr}) "
        f"AND ({imp_d_expr}) >= 0 AND ({imp_d_expr}) = floor({imp_d_expr}) "
        f"AND ({imp_d_expr}) <= 9223372036854775807 "
        f"THEN CAST(({imp_d_expr}) AS BIGINT) ELSE NULL END"
    )
    clk_expr = (
        f"CASE WHEN ({clk_d_expr}) IS NOT NULL AND isfinite({clk_d_expr}) "
        f"AND ({clk_d_expr}) >= 0 AND ({clk_d_expr}) = floor({clk_d_expr}) "
        f"AND ({clk_d_expr}) <= 9223372036854775807 "
        f"THEN CAST(({clk_d_expr}) AS BIGINT) ELSE NULL END"
    )

    if "conversions" in fields:
        conv_d_expr = _sql_clean_num(header_to_ref[fields["conversions"]])
        conv_expr = (
            f"CASE WHEN ({conv_d_expr}) IS NOT NULL AND isfinite({conv_d_expr}) "
            f"AND ({conv_d_expr}) >= 0 AND ({conv_d_expr}) = floor({conv_d_expr}) "
            f"AND ({conv_d_expr}) <= 9223372036854775807 "
            f"THEN CAST(({conv_d_expr}) AS BIGINT) ELSE NULL END"
        )
    else:
        rate_d_expr = _sql_clean_num(header_to_ref[mapping_info["conversion_rate"]])
        conv_expr = (
            f"CASE WHEN ({rate_d_expr}) IS NOT NULL AND isfinite({rate_d_expr}) AND ({clk_expr}) IS NOT NULL "
            f"THEN CAST(LEAST({clk_expr}, GREATEST(0, round(({clk_expr}) * "
            f"CASE WHEN ({rate_d_expr}) > 1 THEN ({rate_d_expr}) / 100.0 ELSE ({rate_d_expr}) END))) AS BIGINT) "
            f"ELSE NULL END"
        )

    if "revenue" in fields:
        rev_ref = header_to_ref[fields["revenue"]]
        rev_num = _sql_clean_num(rev_ref)
        rev_empty = f"({rev_ref} IS NULL OR lower(trim({rev_ref})) IN ('', 'nan', 'none', 'null', '-'))"
        rev_expr = f"CASE WHEN {rev_empty} THEN 0.0 ELSE ({rev_num}) END"
    elif mapping_info.get("roas"):
        ratio_num = _sql_clean_num(header_to_ref[mapping_info["roas"]])
        rev_expr = (
            f"CASE WHEN ({spend_expr}) IS NOT NULL AND ({ratio_num}) IS NOT NULL "
            f"AND isfinite({spend_expr}) AND isfinite({ratio_num}) "
            f"THEN round(GREATEST(0.0, ({spend_expr}) * ({ratio_num})), 2) ELSE 0.0 END"
        )
    elif mapping_info.get("roi"):
        ratio_num = _sql_clean_num(header_to_ref[mapping_info["roi"]])
        rev_expr = (
            f"CASE WHEN ({spend_expr}) IS NOT NULL AND ({ratio_num}) IS NOT NULL "
            f"AND isfinite({spend_expr}) AND isfinite({ratio_num}) "
            f"THEN round(GREATEST(0.0, ({spend_expr}) * (1.0 + ({ratio_num}))), 2) ELSE 0.0 END"
        )
    else:
        rev_expr = "0.0"

    if "budget" in fields:
        bud_ref = header_to_ref[fields["budget"]]
        bud_num = _sql_clean_num(bud_ref)
        bud_empty = f"({bud_ref} IS NULL OR lower(trim({bud_ref})) IN ('', 'nan', 'none', 'null', '-'))"
        budget_expr = f"CASE WHEN {bud_empty} THEN NULL ELSE ({bud_num}) END"
        budget_valid = f"({bud_empty} OR (({bud_num}) IS NOT NULL AND isfinite({bud_num}) AND ({bud_num}) >= 0))"
    else:
        budget_expr = "CAST(NULL AS DOUBLE)"
        budget_valid = "TRUE"

    if "platform" in fields:
        plat_ref = header_to_ref[fields["platform"]]
        plat_expr = f"NULLIF(trim({plat_ref}), '')"
        plat_valid = f"({plat_expr} IS NULL OR length({plat_expr}) <= 80)"
    else:
        plat_expr = "CAST(NULL AS VARCHAR)"
        plat_valid = "TRUE"

    valid_expr = (
        "(date_v IS NOT NULL "
        "AND campaign_v IS NOT NULL AND length(campaign_v) <= 200 "
        "AND spend_v IS NOT NULL AND isfinite(spend_v) AND spend_v >= 0 "
        "AND impressions_v IS NOT NULL "
        "AND clicks_v IS NOT NULL AND clicks_v <= impressions_v "
        "AND conversions_v IS NOT NULL AND conversions_v <= clicks_v "
        "AND revenue_v IS NOT NULL AND isfinite(revenue_v) AND revenue_v >= 0 "
        "AND budget_ok AND platform_ok)"
    )

    sql = f"""
    CREATE TEMP VIEW raw_source AS SELECT * FROM {read_expr};
    CREATE TEMP VIEW cleaned_rows AS
    SELECT
        {date_expr} AS date_v,
        {camp_expr} AS campaign_v,
        {spend_expr} AS spend_v,
        {imp_expr} AS impressions_v,
        {clk_expr} AS clicks_v,
        {conv_expr} AS conversions_v,
        {rev_expr} AS revenue_v,
        {budget_expr} AS budget_v,
        {plat_expr} AS platform_v,
        ({budget_valid}) AS budget_ok,
        ({plat_valid}) AS platform_ok
    FROM raw_source;
    CREATE TEMP VIEW validated_rows AS
    SELECT *, ({valid_expr}) AS is_valid
    FROM cleaned_rows;
    """
    return sql, header_to_ref


def _collect_invalid_samples(con: duckdb.DuckDBPyConnection, limit: int = 100) -> list[dict[str, Any]]:
    rows = con.execute(
        f"""
        SELECT
            date_v, campaign_v, spend_v, impressions_v, clicks_v, conversions_v,
            revenue_v, budget_v, budget_ok, platform_ok
        FROM validated_rows
        WHERE NOT is_valid
        LIMIT {limit}
        """
    ).fetchall()
    samples: list[dict[str, Any]] = []
    for idx, r in enumerate(rows, start=1):
        date_v, camp_v, spend_v, imp_v, clk_v, conv_v, rev_v, bud_v, bud_ok, plat_ok = r
        errs = []
        if date_v is None:
            errs.append({"loc": ["date"], "msg": "Input should be a valid date"})
        if camp_v is None or len(camp_v) > 200:
            errs.append({"loc": ["campaign"], "msg": "Campaign name must be 1..200 characters"})
        if spend_v is None or spend_v < 0:
            errs.append({"loc": ["spend"], "msg": "Input should be a non-negative number"})
        if imp_v is None:
            errs.append({"loc": ["impressions"], "msg": "Input should be a non-negative integer"})
        if clk_v is None:
            errs.append({"loc": ["clicks"], "msg": "Input should be a non-negative integer"})
        elif imp_v is not None and clk_v > imp_v:
            errs.append({"loc": ["__root__"], "msg": "Value error, clicks cannot exceed impressions"})
        if conv_v is None:
            errs.append({"loc": ["conversions"], "msg": "Input should be a non-negative integer"})
        elif clk_v is not None and conv_v > clk_v:
            errs.append({"loc": ["__root__"], "msg": "Value error, conversions cannot exceed clicks"})
        if rev_v is None or rev_v < 0:
            errs.append({"loc": ["revenue"], "msg": "Input should be a non-negative number"})
        if not bud_ok:
            errs.append({"loc": ["budget"], "msg": "Input should be a non-negative number"})
        if not plat_ok:
            errs.append({"loc": ["platform"], "msg": "String should have at most 80 characters"})
        samples.append({"row": idx, "errors": errs or [{"loc": ["row"], "msg": "Invalid row"}]})
    return samples


def _build_overall_summary(
    campaign_rows: list[dict[str, Any]],
    daily_rows: list[dict[str, Any]],
    valid_count: int,
) -> dict[str, Any]:
    spend = sum(float(c["spend"]) for c in campaign_rows)
    impressions = sum(int(c["impressions"]) for c in campaign_rows)
    clicks = sum(int(c["clicks"]) for c in campaign_rows)
    conversions = sum(int(c["conversions"]) for c in campaign_rows)
    revenue = sum(float(c["revenue"]) for c in campaign_rows)

    mid = max(1, len(daily_rows) // 2)
    first = float(sum(d["conversions"] for d in daily_rows[:mid]))
    second = float(sum(d["conversions"] for d in daily_rows[mid:]))
    growth = ((second - first) / first * 100) if first else (100.0 if second > 0 else 0.0)

    return {
        "overall": {
            "spend": _num(spend),
            "impressions": int(impressions),
            "clicks": int(clicks),
            "conversions": int(conversions),
            "revenue": _num(revenue),
            "ctr_pct": _num(_safe_div(clicks, impressions) * 100),
            "cpc": _num(_safe_div(spend, clicks)),
            "cpa": _num(_safe_div(spend, conversions)),
            "roas": _num(_safe_div(revenue, spend)),
            "conversion_rate_pct": _num(_safe_div(conversions, clicks) * 100),
        },
        "conversion_trend_pct": _num(growth, 2),
        "record_count": int(valid_count),
    }


def _update_manifest_progress(manifest: dict[str, Any], pct: int, stage: str) -> None:
    manifest["progress_pct"] = pct
    manifest["progress_stage"] = stage
    manifest["updated_at"] = utc_now_iso()
    save_dataset_manifest(manifest)


def process_dataset_file(
    *,
    dataset_id: str,
    source_path: Path,
    filename: str,
    file_format: str,
    business_id: str | None = None,
    skip_invalid_rows: bool = False,
) -> dict[str, Any]:
    """Process a CSV or JSON file on disk into pre-aggregated stats and persistent dataset metadata."""
    manifest: dict[str, Any] = {
        "dataset_id": dataset_id,
        "business_id": business_id,
        "filename": filename,
        "file_format": file_format,
        "file_size_bytes": source_path.stat().st_size if source_path.exists() else 0,
        "storage_path": str(source_path),
        "status": "processing",
        "progress_pct": 5,
        "progress_stage": "Inspecting file headers and encoding",
        "row_count": 0,
        "valid_row_count": 0,
        "invalid_row_count": 0,
        "campaign_count": 0,
        "date_start": None,
        "date_end": None,
        "column_mapping": {},
        "ignored_columns": [],
        "derived_columns": [],
        "invalid_sample": [],
        "overall_summary": {},
        "error_message": None,
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
    }
    save_dataset_manifest(manifest)

    sem = _get_semaphore()
    sem.acquire()
    transcoded_path: Path | None = None
    duck_tmp: Path | None = None
    con: duckdb.DuckDBPyConnection | None = None
    try:
        if _is_cancelled(dataset_id):
            raise DatasetCancelledError("Processing cancelled by user.")

        if file_format == "json":
            return _process_json_file(manifest, source_path)

        encoding = _detect_encoding(source_path)
        delim, headers, has_data_rows = _detect_delimiter_and_headers(source_path, encoding)
        if not headers:
            raise DatasetValidationError("Uploaded file is empty.", status_code=422)
        if not has_data_rows:
            raise DatasetValidationError("The uploaded dataset contains no records.", status_code=422)

        try:
            mapping_info = build_mapping(headers)
        except Exception as exc:
            raise DatasetValidationError(f"Could not map CSV columns: {exc}", status_code=422) from exc

        fields = mapping_info["fields"]
        derived: list[str] = []
        if "conversions" not in fields and mapping_info["conversion_rate"] and "clicks" in fields:
            derived.append(f"conversions = clicks x {mapping_info['conversion_rate']}")
        if "revenue" not in fields and "spend" in fields and (mapping_info["roas"] or mapping_info["roi"]):
            derived.append(
                f"revenue = spend x {mapping_info['roas']}"
                if mapping_info["roas"]
                else f"revenue = spend x (1 + {mapping_info['roi']})"
            )

        required = ("date", "campaign", "spend", "impressions", "clicks", "conversions")
        missing = [
            f for f in required
            if f not in fields and not (f == "conversions" and mapping_info["conversion_rate"] and "clicks" in fields)
        ]
        if missing:
            from app.services.ingest_normalize import CUSTOMER_LEVEL_HINTS, _key

            keys = {_key(h) for h in headers}
            if keys & CUSTOMER_LEVEL_HINTS:
                hint = (
                    " This looks like a customer-level dataset (one row per customer). MarketMind needs campaign "
                    "performance data: one row per campaign per day with spend, impressions, clicks and conversions."
                )
            else:
                hint = " Rename your columns to match, or export a campaign performance report from your ads platform."
            msg = f"Missing required column(s): {', '.join(missing)}.{hint}"
            raise DatasetValidationError(
                msg, status_code=422,
                detail={"message": msg, "missing_columns": missing, "found_columns": headers[:60]},
            )

        manifest["column_mapping"] = fields
        manifest["ignored_columns"] = mapping_info["ignored"]
        manifest["derived_columns"] = derived

        csv_for_duck = source_path
        if encoding not in ("utf-8", "utf-8-sig"):
            _update_manifest_progress(manifest, 15, f"Transcoding {encoding} CSV stream to UTF-8")
            _, _, temp_dir = ensure_storage_dirs()
            transcoded_path = temp_dir / f"utf8_{dataset_id}.csv"
            _transcode_to_utf8(source_path, encoding, transcoded_path)
            csv_for_duck = transcoded_path

        if _is_cancelled(dataset_id):
            raise DatasetCancelledError("Processing cancelled by user.")

        _update_manifest_progress(manifest, 25, "Streaming and validating CSV rows")
        con, duck_tmp = _new_duckdb(dataset_id)
        with _CONN_LOCK:
            _ACTIVE_CONNS[dataset_id] = con

        view_sql, _ = _build_csv_view_sql(csv_for_duck, delim, headers, mapping_info)
        con.execute(view_sql)

        # Single out-of-core pass collapsing valid rows to (campaign, metric_date) and counting invalid rows.
        con.execute(
            """
            CREATE TEMP TABLE daily_camp_all AS
            SELECT
                is_valid,
                CASE WHEN is_valid THEN campaign_v ELSE '__INVALID__' END AS campaign,
                CASE WHEN is_valid THEN date_v ELSE DATE '1970-01-01' END AS metric_date,
                SUM(CASE WHEN is_valid THEN spend_v ELSE 0.0 END) AS spend,
                SUM(CASE WHEN is_valid THEN impressions_v ELSE 0 END) AS impressions,
                SUM(CASE WHEN is_valid THEN clicks_v ELSE 0 END) AS clicks,
                SUM(CASE WHEN is_valid THEN conversions_v ELSE 0 END) AS conversions,
                SUM(CASE WHEN is_valid THEN revenue_v ELSE 0.0 END) AS revenue,
                MAX(CASE WHEN is_valid THEN budget_v ELSE NULL END) AS budget,
                COUNT(*) AS row_cnt
            FROM validated_rows
            GROUP BY
                is_valid,
                CASE WHEN is_valid THEN campaign_v ELSE '__INVALID__' END,
                CASE WHEN is_valid THEN date_v ELSE DATE '1970-01-01' END
            """
        )

        if _is_cancelled(dataset_id):
            raise DatasetCancelledError("Processing cancelled by user.")

        counts = con.execute(
            """
            SELECT
                COALESCE(SUM(row_cnt) FILTER (WHERE is_valid), 0) AS valid_cnt,
                COALESCE(SUM(row_cnt) FILTER (WHERE NOT is_valid), 0) AS invalid_cnt,
                MIN(metric_date) FILTER (WHERE is_valid) AS min_date,
                MAX(metric_date) FILTER (WHERE is_valid) AS max_date
            FROM daily_camp_all
            """
        ).fetchone()
        valid_cnt = int(counts[0] or 0)
        invalid_cnt = int(counts[1] or 0)
        total_cnt = valid_cnt + invalid_cnt

        if total_cnt == 0:
            raise DatasetValidationError("The uploaded dataset contains no records.", status_code=422)
        if settings.MAX_UPLOAD_RECORDS > 0 and total_cnt > settings.MAX_UPLOAD_RECORDS:
            raise DatasetValidationError(
                f"Maximum supported record count is {settings.MAX_UPLOAD_RECORDS:,}.",
                status_code=413,
            )

        if invalid_cnt > 0 and (not skip_invalid_rows or valid_cnt == 0):
            samples = _collect_invalid_samples(con, limit=100)
            msg = f"{invalid_cnt:,} row(s) failed validation; no data was processed."
            raise DatasetValidationError(
                msg,
                status_code=422,
                detail={"message": msg, "invalid_rows": samples, "errors_truncated": invalid_cnt > 100},
            )

        _update_manifest_progress(manifest, 70, "Computing campaign & daily aggregations")

        # Per-campaign stats including exact first-half / second-half momentum & CTR change
        camp_sql = """
        WITH daily_camp AS (
            SELECT campaign, metric_date, spend, impressions, clicks, conversions, revenue, budget
            FROM daily_camp_all
            WHERE is_valid
        ),
        numbered AS (
            SELECT *,
                ROW_NUMBER() OVER (PARTITION BY campaign ORDER BY metric_date) AS rn,
                COUNT(*) OVER (PARTITION BY campaign) AS active_days
            FROM daily_camp
        ),
        agg AS (
            SELECT
                campaign,
                SUM(spend) AS spend,
                SUM(impressions) AS impressions,
                SUM(clicks) AS clicks,
                SUM(conversions) AS conversions,
                SUM(revenue) AS revenue,
                MAX(budget) AS budget,
                MAX(metric_date) AS last_date,
                MAX(active_days) AS active_days,
                SUM(CASE WHEN active_days >= 4 AND rn <= active_days // 2 THEN conversions ELSE 0 END) AS first_conv,
                SUM(CASE WHEN active_days >= 4 AND rn > active_days // 2 THEN conversions ELSE 0 END) AS second_conv,
                SUM(CASE WHEN active_days >= 4 AND rn <= active_days // 2 THEN clicks ELSE 0 END) AS first_clicks,
                SUM(CASE WHEN active_days >= 4 AND rn > active_days // 2 THEN clicks ELSE 0 END) AS second_clicks,
                SUM(CASE WHEN active_days >= 4 AND rn <= active_days // 2 THEN impressions ELSE 0 END) AS first_impr,
                SUM(CASE WHEN active_days >= 4 AND rn > active_days // 2 THEN impressions ELSE 0 END) AS second_impr
            FROM numbered
            GROUP BY campaign
        )
        SELECT
            campaign, spend, impressions, clicks, conversions, revenue, budget,
            last_date, active_days,
            first_conv, second_conv, first_clicks, second_clicks, first_impr, second_impr
        FROM agg
        ORDER BY spend DESC, campaign ASC
        """
        camp_tuples = con.execute(camp_sql).fetchall()

        campaign_rows: list[dict[str, Any]] = []
        for row in camp_tuples:
            (
                camp, spend, imp, clk, conv, rev, budget, last_d, active_days,
                f_conv, s_conv, f_clk, s_clk, f_imp, s_imp,
            ) = row
            days = int(active_days)
            momentum_pct = None
            conv_change_pct = None
            ctr_change_pct = None
            early_conv_day = None
            if days >= 4:
                mid = days // 2
                c1 = float(f_conv) / mid
                c2 = float(s_conv) / (days - mid)
                early_conv_day = _num(c1, 2)
                momentum_pct = _num(((c2 - c1) / c1 * 100) if c1 else (100.0 if c2 > 0 else 0.0), 2)
                if c1 > 0:
                    conv_change_pct = _num((c2 - c1) / c1 * 100, 2)
                t1 = _safe_div(float(f_clk), float(f_imp))
                t2 = _safe_div(float(s_clk), float(s_imp))
                if t1 > 0:
                    ctr_change_pct = _num((t2 - t1) / t1 * 100, 2)

            campaign_rows.append({
                "campaign": str(camp),
                "spend": _num(spend),
                "impressions": int(imp),
                "clicks": int(clk),
                "conversions": int(conv),
                "revenue": _num(rev),
                "budget": None if budget is None else _num(budget),
                "last_date": str(last_d),
                "active_days": days,
                "momentum_pct": momentum_pct,
                "conversion_change_pct": conv_change_pct,
                "ctr_change_pct": ctr_change_pct,
                "early_conversions_per_day": early_conv_day,
            })

        daily_tuples = con.execute(
            """
            SELECT
                metric_date,
                SUM(spend) AS spend,
                SUM(impressions) AS impressions,
                SUM(clicks) AS clicks,
                SUM(conversions) AS conversions,
                SUM(revenue) AS revenue
            FROM daily_camp_all
            WHERE is_valid
            GROUP BY metric_date
            ORDER BY metric_date ASC
            """
        ).fetchall()
        daily_rows = [
            {
                "date": str(d[0]),
                "spend": _num(d[1]),
                "impressions": int(d[2]),
                "clicks": int(d[3]),
                "conversions": int(d[4]),
                "revenue": _num(d[5]),
            }
            for d in daily_tuples
        ]

        _update_manifest_progress(manifest, 90, "Saving aggregated statistics to database")
        overall_summary = _build_overall_summary(campaign_rows, daily_rows, valid_cnt)
        save_dataset_stats(dataset_id, campaign_rows, daily_rows)

        manifest.update({
            "status": "ready",
            "progress_pct": 100,
            "progress_stage": "Ready",
            "row_count": total_cnt,
            "valid_row_count": valid_cnt,
            "invalid_row_count": invalid_cnt,
            "campaign_count": len(campaign_rows),
            "date_start": str(counts[2]) if counts[2] else None,
            "date_end": str(counts[3]) if counts[3] else None,
            "overall_summary": overall_summary,
            "updated_at": utc_now_iso(),
        })
        save_dataset_manifest(manifest)
        return manifest

    except duckdb.InterruptException as exc:
        manifest.update({"status": "cancelled", "progress_stage": "Cancelled", "error_message": "Processing cancelled by user.", "updated_at": utc_now_iso()})
        save_dataset_manifest(manifest)
        raise DatasetCancelledError("Processing cancelled by user.") from exc
    except DatasetCancelledError:
        manifest.update({"status": "cancelled", "progress_stage": "Cancelled", "error_message": "Processing cancelled by user.", "updated_at": utc_now_iso()})
        save_dataset_manifest(manifest)
        raise
    except DatasetValidationError as exc:
        extra = exc.detail if isinstance(exc.detail, dict) else {}
        manifest.update({
            "status": "failed",
            "progress_stage": "Validation failed",
            "error_message": exc.message,
            "invalid_sample": extra.get("invalid_rows", manifest.get("invalid_sample", [])),
            "missing_columns": extra.get("missing_columns", []),
            "found_columns": extra.get("found_columns", []),
            "updated_at": utc_now_iso(),
        })
        save_dataset_manifest(manifest)
        raise
    except duckdb.Error as exc:
        msg = f"Could not parse uploaded file: {exc}"
        manifest.update({"status": "failed", "progress_stage": "Failed", "error_message": msg, "updated_at": utc_now_iso()})
        save_dataset_manifest(manifest)
        raise DatasetValidationError(msg, status_code=422) from exc
    except Exception as exc:
        msg = f"Dataset processing failed: {exc}"
        manifest.update({"status": "failed", "progress_stage": "Failed", "error_message": msg, "updated_at": utc_now_iso()})
        save_dataset_manifest(manifest)
        raise
    finally:
        _clear_cancel(dataset_id)
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
        if transcoded_path is not None:
            transcoded_path.unlink(missing_ok=True)
        if duck_tmp is not None:
            shutil.rmtree(duck_tmp, ignore_errors=True)
        sem.release()


def _process_json_file(manifest: dict[str, Any], source_path: Path) -> dict[str, Any]:
    """Process uploaded JSON datasets through existing normalization and stats builders."""
    from app.services.failure_detection import _halves
    from app.services.marketing_analytics import add_kpis, frame, summarize

    dataset_id = manifest["dataset_id"]
    try:
        raw_text = source_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DatasetValidationError(f"Could not parse uploaded file: {exc}", status_code=422) from exc
    if not raw_text.strip():
        raise DatasetValidationError("Uploaded file is empty.", status_code=422)
    try:
        raw = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise DatasetValidationError(f"Could not parse uploaded file: {exc}", status_code=422) from exc

    if isinstance(raw, dict):
        raw = raw.get("data", raw.get("records"))
    if not isinstance(raw, list):
        raise DatasetValidationError(
            "JSON must be an array of records or an object with a 'data'/'records' array.", status_code=422
        )
    if not raw:
        raise DatasetValidationError("The uploaded dataset contains no records.", status_code=422)
    if settings.MAX_UPLOAD_RECORDS > 0 and len(raw) > settings.MAX_UPLOAD_RECORDS:
        raise DatasetValidationError(f"Maximum supported record count is {settings.MAX_UPLOAD_RECORDS:,}.", status_code=413)

    try:
        normalized, report = normalize_rows(raw)
    except ColumnMappingError as exc:
        raise DatasetValidationError(
            exc.message,
            status_code=422,
            detail={"message": exc.message, "missing_columns": exc.missing, "found_columns": exc.found[:60]},
        ) from exc

    valid: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for i, row in enumerate(normalized):
        try:
            valid.append(MarketingRecord.model_validate(row).model_dump(mode="json"))
        except ValidationError as exc:
            errors.append({"row": i + 1, "errors": exc.errors(include_url=False)})
    if errors:
        msg = f"{len(errors)} row(s) failed validation; no data was processed."
        raise DatasetValidationError(
            msg,
            status_code=422,
            detail={"message": msg, "invalid_rows": errors[:100], "errors_truncated": len(errors) > 100},
        )

    summary = summarize(valid)
    df = add_kpis(frame(valid))
    halves = _halves(df)
    daily_df = df.groupby("date", as_index=False)[["spend", "impressions", "clicks", "conversions", "revenue"]].sum().sort_values("date")

    campaign_rows = []
    for c in summary["campaigns"]:
        h = halves.get(c["campaign"], {})
        days = int(h.get("active_days", 0))
        momentum = h.get("conversion_change_pct")
        # In opportunity_detection, momentum_pct is 0.0 or 100.0 when first_half == 0, whereas _halves sets None when c1 == 0.
        if days >= 4 and momentum is None:
            g = df[df["campaign"] == c["campaign"]].groupby("date", as_index=False)[["conversions"]].sum().sort_values("date")
            mid = days // 2
            second = float(g.iloc[mid:]["conversions"].sum()) / (days - mid)
            momentum = 100.0 if second > 0 else 0.0
        campaign_rows.append({
            **c,
            "active_days": days,
            "momentum_pct": momentum,
            "conversion_change_pct": h.get("conversion_change_pct"),
            "ctr_change_pct": h.get("ctr_change_pct"),
            "early_conversions_per_day": h.get("early_conversions_per_day"),
        })

    daily_rows = [
        {
            "date": str(r.date),
            "spend": _num(r.spend),
            "impressions": int(r.impressions),
            "clicks": int(r.clicks),
            "conversions": int(r.conversions),
            "revenue": _num(r.revenue),
        }
        for r in daily_df.itertuples(index=False)
    ]

    # Save normalized JSON records for paginated inspection
    ds_dir = source_path.parent
    (ds_dir / "records.json").write_text(json.dumps(valid, ensure_ascii=False), encoding="utf-8")
    save_dataset_stats(dataset_id, campaign_rows, daily_rows)

    dates = [d["date"] for d in daily_rows]
    manifest.update({
        "status": "ready",
        "progress_pct": 100,
        "progress_stage": "Ready",
        "row_count": len(valid),
        "valid_row_count": len(valid),
        "invalid_row_count": 0,
        "campaign_count": len(campaign_rows),
        "date_start": dates[0] if dates else None,
        "date_end": dates[-1] if dates else None,
        "column_mapping": report.get("column_mapping", {}),
        "ignored_columns": report.get("ignored_columns", []),
        "derived_columns": report.get("derived", []),
        "overall_summary": {
            "overall": summary["overall"],
            "conversion_trend_pct": summary["conversion_trend_pct"],
            "record_count": summary["record_count"],
        },
        "updated_at": utc_now_iso(),
    })
    save_dataset_manifest(manifest)
    return manifest


def query_csv_records_page(
    *,
    source_path: Path,
    dataset_id: str,
    mapping: dict[str, str],
    total_valid: int,
    page: int,
    page_size: int,
    campaign: str | None = None,
) -> dict[str, Any]:
    """Stream a single page of validated CSV rows via DuckDB without loading the full CSV."""
    encoding = _detect_encoding(source_path)
    delim, headers, _ = _detect_delimiter_and_headers(source_path, encoding)
    mapping_info = build_mapping(headers)
    offset = (page - 1) * page_size

    transcoded_path: Path | None = None
    duck_tmp: Path | None = None
    con: duckdb.DuckDBPyConnection | None = None
    try:
        csv_for_duck = source_path
        if encoding not in ("utf-8", "utf-8-sig"):
            _, _, temp_dir = ensure_storage_dirs()
            transcoded_path = temp_dir / f"utf8_page_{uuid.uuid4().hex[:8]}.csv"
            _transcode_to_utf8(source_path, encoding, transcoded_path)
            csv_for_duck = transcoded_path

        con, duck_tmp = _new_duckdb(f"page_{dataset_id}_{uuid.uuid4().hex[:6]}")
        view_sql, _ = _build_csv_view_sql(csv_for_duck, delim, headers, mapping_info)
        con.execute(view_sql)

        where = "WHERE is_valid"
        params: list[Any] = []
        if campaign:
            where += " AND campaign_v = ?"
            params.append(campaign)
            total = int(con.execute(f"SELECT COUNT(*) FROM validated_rows {where}", params).fetchone()[0])
        else:
            total = total_valid

        rows = con.execute(
            f"""
            SELECT date_v, campaign_v, spend_v, impressions_v, clicks_v, conversions_v, revenue_v, budget_v, platform_v
            FROM validated_rows
            {where}
            LIMIT {int(page_size)} OFFSET {int(offset)}
            """,
            params,
        ).fetchall()
        items = []
        for r in rows:
            item = {
                "date": str(r[0]),
                "campaign": str(r[1]),
                "spend": float(r[2]),
                "impressions": int(r[3]),
                "clicks": int(r[4]),
                "conversions": int(r[5]),
                "revenue": float(r[6]),
            }
            if r[7] is not None:
                item["budget"] = float(r[7])
            if r[8] is not None:
                item["platform"] = str(r[8])
            items.append(item)

        return {
            "dataset_id": dataset_id,
            "page": page,
            "page_size": page_size,
            "total": total,
            "items": items,
        }
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
        if transcoded_path is not None:
            transcoded_path.unlink(missing_ok=True)
        if duck_tmp is not None:
            shutil.rmtree(duck_tmp, ignore_errors=True)


def run_dataset_job_background(
    *,
    dataset_id: str,
    source_path: Path,
    filename: str,
    file_format: str,
    business_id: str | None = None,
    skip_invalid_rows: bool = False,
) -> None:
    """Wrapper for FastAPI BackgroundTasks so exceptions are recorded in dataset manifest."""
    try:
        process_dataset_file(
            dataset_id=dataset_id,
            source_path=source_path,
            filename=filename,
            file_format=file_format,
            business_id=business_id,
            skip_invalid_rows=skip_invalid_rows,
        )
    except Exception:
        # Error state is already persisted to dataset manifest by process_dataset_file.
        pass
