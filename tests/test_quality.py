"""
Tests for the data quality library (libraries/quality.py).

Covers all three tiers: object-level checks, dataset-level metrics,
and pipeline-level observability helpers.
"""
from __future__ import annotations

import sys
import os
from datetime import datetime, timezone, timedelta

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# We need pandas for Tier 2 tests.
import pandas as pd

from libraries.flatten import flatten_to_unified
from libraries.quality import (
    # Tier 1
    check_completeness,
    check_validity,
    check_freshness,
    check_classification_consistency,
    run_object_checks,
    # Tier 2
    compute_null_rates,
    compute_row_count,
    compute_domain_distribution,
    compute_location_cardinality,
    compute_schema_drift,
    run_dataset_checks,
    KNOWN_TOP_LEVEL_KEYS,
    # Tier 3
    build_ingestion_manifest_row,
    check_delivery_gaps,
)
from tests.fixtures import (
    make_maritime_object,
    make_minimal_object,
    make_mixed_classification_object,
    make_multi_location_object,
)


CHECK_TS = "2026-03-10T12:00:00+00:00"


# ═══════════════════════════════════════════════════════════════════════════
# TIER 1: Object-Level Checks
# ═══════════════════════════════════════════════════════════════════════════

# ── Completeness ──

def test_completeness_all_present():
    row = flatten_to_unified(make_maritime_object())
    results = check_completeness(row, ("id", "name", "domain"), CHECK_TS)

    assert len(results) == 3
    assert all(r["passed"] for r in results)


def test_completeness_missing_field():
    row = flatten_to_unified(make_minimal_object())
    results = check_completeness(row, ("id", "latest_latitude"), CHECK_TS)

    id_result = next(r for r in results if r["field_name"] == "id")
    lat_result = next(r for r in results if r["field_name"] == "latest_latitude")

    assert id_result["passed"] is True
    assert lat_result["passed"] is False
    assert "null or missing" in lat_result["details"]


# ── Validity ──

def test_validity_valid_maritime_object():
    row = flatten_to_unified(make_maritime_object())
    results = check_validity(row, CHECK_TS)

    # All enumeration and range checks should pass for the standard fixture.
    assert all(r["passed"] for r in results), (
        f"Unexpected failures: {[r for r in results if not r['passed']]}"
    )


def test_validity_bad_domain():
    row = flatten_to_unified(make_maritime_object())
    row["domain"] = "UNDERWATER_BASKET_WEAVING"
    results = check_validity(row, CHECK_TS)

    domain_result = next(
        r for r in results
        if r["field_name"] == "domain" and r["check_name"] == "validity_enum"
    )
    assert domain_result["passed"] is False
    assert "not in allowed set" in domain_result["details"]


def test_validity_latitude_out_of_range():
    row = flatten_to_unified(make_maritime_object())
    row["latest_latitude"] = 999.0
    results = check_validity(row, CHECK_TS)

    lat_result = next(
        r for r in results
        if r["field_name"] == "latest_latitude"
    )
    assert lat_result["passed"] is False
    assert "outside range" in lat_result["details"]


# ── Freshness ──

def test_freshness_recent_object():
    row = flatten_to_unified(make_maritime_object())
    # Set last_updated_date to 1 hour ago — should pass.
    recent = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    row["last_updated_date"] = recent

    results = check_freshness(row, CHECK_TS, threshold_hours=72)
    assert results[0]["passed"] is True


def test_freshness_stale_object():
    row = flatten_to_unified(make_maritime_object())
    # Set last_updated_date to 100 hours ago — should fail.
    stale = (datetime.now(timezone.utc) - timedelta(hours=100)).isoformat()
    row["last_updated_date"] = stale

    results = check_freshness(row, CHECK_TS, threshold_hours=72)
    assert results[0]["passed"] is False
    assert "stale" in results[0]["details"]


def test_freshness_null_date():
    row = {"id": "test-001", "last_updated_date": None}
    results = check_freshness(row, CHECK_TS)
    assert results[0]["passed"] is False
    assert "null" in results[0]["details"]


# ── Classification Consistency ──

def test_classification_consistent():
    row = flatten_to_unified(make_maritime_object())
    fields = ("affiliation", "nationality", "domain")
    results = check_classification_consistency(row, fields, CHECK_TS)

    # Everything is "U" and overall is "U" — all should pass.
    assert all(r["passed"] for r in results)


def test_classification_inconsistent():
    row = flatten_to_unified(make_mixed_classification_object())
    fields = ("affiliation", "nationality", "allegiance")
    results = check_classification_consistency(row, fields, CHECK_TS)

    # overall is "S". affiliation is "S" (pass), nationality is "U" (pass,
    # lower is fine), allegiance is "S" (pass).
    assert all(r["passed"] for r in results)


def test_classification_field_exceeds_overall():
    """Simulate a field classified higher than the overall."""
    row = flatten_to_unified(make_maritime_object())
    # Overall is "U" but set affiliation_classification to "S".
    row["affiliation_classification"] = "S"
    fields = ("affiliation",)
    results = check_classification_consistency(row, fields, CHECK_TS)

    assert results[0]["passed"] is False
    assert "exceeds" in results[0]["details"]


# ── Tier 1 Orchestrator ──

def test_run_object_checks_returns_combined_results():
    row = flatten_to_unified(make_maritime_object())
    # Make freshness pass by setting a recent date.
    row["last_updated_date"] = datetime.now(timezone.utc).isoformat()

    results = run_object_checks(row, CHECK_TS)

    # We should have results from completeness, validity, freshness,
    # and classification consistency. Exact count depends on the number
    # of fields checked, but it should be non-trivial.
    assert len(results) > 10

    check_names = {r["check_name"] for r in results}
    assert "completeness" in check_names
    assert "freshness" in check_names


# ═══════════════════════════════════════════════════════════════════════════
# TIER 2: Dataset-Level Metrics
# ═══════════════════════════════════════════════════════════════════════════

def _make_test_df() -> pd.DataFrame:
    """Build a small DataFrame for Tier 2 tests."""
    rows = [
        flatten_to_unified(make_maritime_object()),
        flatten_to_unified(make_minimal_object()),
    ]
    return pd.DataFrame(rows)


def test_null_rates_computes_per_column():
    df = _make_test_df()
    metrics = compute_null_rates(df, "test_dataset", CHECK_TS)

    # There should be one metric per column.
    assert len(metrics) == len(df.columns)

    # The minimal object has null latitude, so that column's null rate > 0.
    lat_metric = next(
        m for m in metrics if m["metric_name"] == "null_rate__latest_latitude"
    )
    assert lat_metric["metric_value"] > 0


def test_null_rates_empty_df():
    df = pd.DataFrame()
    metrics = compute_null_rates(df, "test", CHECK_TS)
    assert metrics == []


def test_row_count_without_previous():
    df = _make_test_df()
    metrics = compute_row_count(df, "test", CHECK_TS)

    assert len(metrics) == 1
    assert metrics[0]["metric_name"] == "row_count"
    assert metrics[0]["metric_value"] == 2.0


def test_row_count_with_previous():
    df = _make_test_df()
    metrics = compute_row_count(df, "test", CHECK_TS, previous_count=5)

    assert len(metrics) == 2
    delta_metric = next(m for m in metrics if m["metric_name"] == "row_count_delta")
    assert delta_metric["metric_value"] == -3.0


def test_domain_distribution():
    df = _make_test_df()
    metrics = compute_domain_distribution(df, "test", CHECK_TS)

    # Two objects: one MARITIME, one LAND.
    assert len(metrics) == 2
    maritime_metric = next(
        m for m in metrics if "MARITIME" in m["metric_name"]
    )
    assert maritime_metric["metric_value"] == 0.5


def test_location_cardinality_single_locations():
    raw = [make_maritime_object(), make_minimal_object()]
    metrics = compute_location_cardinality(raw, "test", CHECK_TS)

    assert len(metrics) == 1
    # Maritime has 1 location, minimal has 0 — neither has >1.
    assert metrics[0]["metric_value"] == 0.0


def test_location_cardinality_with_multi():
    raw = [make_maritime_object(), make_multi_location_object()]
    metrics = compute_location_cardinality(raw, "test", CHECK_TS)

    # 1 out of 2 objects has >1 location entry.
    assert metrics[0]["metric_value"] == 0.5
    assert "ALERT" in metrics[0]["details"]


def test_schema_drift_no_drift():
    raw = [make_maritime_object()]
    metrics = compute_schema_drift(raw, KNOWN_TOP_LEVEL_KEYS, "test", CHECK_TS)

    assert metrics[0]["metric_value"] == 0.0
    assert "No drift" in metrics[0]["details"]


def test_schema_drift_detects_new_key():
    raw = [make_maritime_object()]
    raw[0]["brandNewField"] = "surprise"

    metrics = compute_schema_drift(raw, KNOWN_TOP_LEVEL_KEYS, "test", CHECK_TS)
    assert metrics[0]["metric_value"] == 1.0
    assert "brandNewField" in metrics[0]["details"]


def test_run_dataset_checks_returns_combined_metrics():
    df = _make_test_df()
    raw = [make_maritime_object(), make_minimal_object()]
    metrics = run_dataset_checks(df, raw, "test", CHECK_TS)

    metric_names = {m["metric_name"] for m in metrics}
    assert "row_count" in metric_names
    assert "location_cardinality_multi_rate" in metric_names
    assert any("null_rate__" in name for name in metric_names)


# ═══════════════════════════════════════════════════════════════════════════
# TIER 3: Pipeline-Level Observability
# ═══════════════════════════════════════════════════════════════════════════

def test_build_ingestion_manifest_row():
    row = build_ingestion_manifest_row(
        filename="test.json",
        file_size_bytes=1024,
        ingestion_timestamp=CHECK_TS,
        processing_status="SUCCESS",
    )
    assert row["filename"] == "test.json"
    assert row["file_size_bytes"] == 1024
    assert row["processing_status"] == "SUCCESS"
    assert row["error_message"] == ""


def test_build_ingestion_manifest_error_row():
    row = build_ingestion_manifest_row(
        filename="bad.json",
        file_size_bytes=0,
        ingestion_timestamp=CHECK_TS,
        processing_status="PARSE_ERROR",
        error_message="Invalid JSON at line 5.",
    )
    assert row["processing_status"] == "PARSE_ERROR"
    assert "line 5" in row["error_message"]


def test_delivery_gaps_detects_gap():
    manifest = pd.DataFrame({
        "ingestion_timestamp": [
            "2026-03-08T00:00:00+00:00",
            "2026-03-08T12:00:00+00:00",
            # 48-hour gap here:
            "2026-03-10T12:00:00+00:00",
        ],
    })
    # Expected cadence is 24 hours, so the 48h gap should be flagged.
    metrics = check_delivery_gaps(manifest, 24.0, CHECK_TS)

    gap_metrics = [m for m in metrics if m["metric_name"] == "delivery_gap_detected"]
    assert len(gap_metrics) >= 1
    assert gap_metrics[0]["metric_value"] > 24.0


def test_delivery_gaps_no_gap():
    now = datetime.now(timezone.utc)
    manifest = pd.DataFrame({
        "ingestion_timestamp": [
            (now - timedelta(hours=6)).isoformat(),
            (now - timedelta(hours=3)).isoformat(),
            now.isoformat(),
        ],
    })
    # Expected cadence is 24 hours — all gaps are well within that.
    metrics = check_delivery_gaps(manifest, 24.0, CHECK_TS)

    # No gap should be detected, and no staleness alert.
    gap_metrics = [m for m in metrics if m["metric_name"] == "delivery_gap_detected"]
    assert len(gap_metrics) == 0


def test_delivery_gaps_empty_manifest():
    manifest = pd.DataFrame({"ingestion_timestamp": []})
    metrics = check_delivery_gaps(manifest, 24.0, CHECK_TS)

    # Should flag a total delivery failure.
    assert len(metrics) == 1
    assert "total delivery failure" in metrics[0]["details"]
