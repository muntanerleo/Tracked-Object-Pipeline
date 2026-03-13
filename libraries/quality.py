"""
Data quality check functions for the tracked object pipeline.

Organized into three tiers matching the design document:
  - Tier 1: Object-level checks (per-row validation)
  - Tier 2: Dataset-level checks (aggregate metrics per build)
  - Tier 3: Pipeline-level checks (delivery and operational health)

Every function is pure: it takes data in and returns quality results out.
No I/O, no mutations, no side effects. The transforms call these functions
and persist the results to their respective quality datasets.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone, timedelta
from typing import Any, Optional

import pandas as pd

from libraries.constants import (
    ALLOWED_DOMAINS,
    ALLOWED_AFFILIATIONS,
    ALLOWED_CLASSIFICATIONS,
    LATITUDE_RANGE,
    LONGITUDE_RANGE,
    FRESHNESS_THRESHOLD_HOURS,
    LOCATION_CARDINALITY_ALERT_THRESHOLD,
    EQUIPMENT_CARDINALITY_ALERT_THRESHOLD,
)

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════
# TIER 1: Object-Level Quality Checks
#
# Each check examines one row (a flat dict from the unified or domain
# dataset) and returns a list of check results. A check result is a dict
# with: object_id, check_name, field_name, passed, check_timestamp, details.
# ═══════════════════════════════════════════════════════════════════════════

def _make_result(
    object_id: str,
    check_name: str,
    field_name: str,
    passed: bool,
    check_timestamp: str,
    details: str = "",
) -> dict[str, Any]:
    """Build a single quality check result row."""
    return {
        "object_id": object_id,
        "check_name": check_name,
        "field_name": field_name,
        "passed": passed,
        "check_timestamp": check_timestamp,
        "details": details,
    }


def check_completeness(
    row: dict[str, Any],
    required_fields: tuple[str, ...],
    check_timestamp: str,
) -> list[dict[str, Any]]:
    """
    Verify that required fields are non-null.

    Args:
        row: A flat dictionary representing one object.
        required_fields: Tuple of field names that must be present and non-null.
        check_timestamp: ISO 8601 timestamp for this check run.

    Returns:
        One result per required field indicating pass/fail.
    """
    object_id = row.get("id", "UNKNOWN")
    results = []

    for field in required_fields:
        value = row.get(field)
        passed = value is not None
        details = "" if passed else f"Field '{field}' is null or missing."
        results.append(_make_result(
            object_id, "completeness", field, passed, check_timestamp, details
        ))

    return results


def check_validity(
    row: dict[str, Any],
    check_timestamp: str,
) -> list[dict[str, Any]]:
    """
    Verify that field values fall within expected ranges or enumerations.

    Checks domain, affiliation, classification, latitude, and longitude
    against the allowed sets and ranges defined in constants.py.

    Args:
        row: A flat dictionary representing one object.
        check_timestamp: ISO 8601 timestamp for this check run.

    Returns:
        One result per validated field.
    """
    object_id = row.get("id", "UNKNOWN")
    results = []

    # Enumeration checks: (field_name, allowed_values).
    enum_checks = [
        ("domain", ALLOWED_DOMAINS),
        ("affiliation", ALLOWED_AFFILIATIONS),
        ("overall_classification", ALLOWED_CLASSIFICATIONS),
    ]
    for field, allowed in enum_checks:
        value = row.get(field)
        if value is None:
            # Null values are caught by completeness, not validity.
            continue
        passed = value in allowed
        details = "" if passed else (
            f"Value '{value}' not in allowed set: {sorted(allowed)}"
        )
        results.append(_make_result(
            object_id, "validity_enum", field, passed, check_timestamp, details
        ))

    # Range checks: (field_name, min, max).
    range_checks = [
        ("latest_latitude", *LATITUDE_RANGE),
        ("latest_longitude", *LONGITUDE_RANGE),
    ]
    for field, min_val, max_val in range_checks:
        value = row.get(field)
        if value is None:
            continue
        try:
            num = float(value)
            passed = min_val <= num <= max_val
            details = "" if passed else (
                f"Value {num} outside range [{min_val}, {max_val}]."
            )
        except (ValueError, TypeError):
            passed = False
            details = f"Value '{value}' is not numeric."
        results.append(_make_result(
            object_id, "validity_range", field, passed, check_timestamp, details
        ))

    return results


def check_freshness(
    row: dict[str, Any],
    check_timestamp: str,
    threshold_hours: int = FRESHNESS_THRESHOLD_HOURS,
) -> list[dict[str, Any]]:
    """
    Verify that the object's last_updated_date is within the staleness window.

    Args:
        row: A flat dictionary representing one object.
        check_timestamp: ISO 8601 timestamp for this check run.
        threshold_hours: Maximum hours since last update before flagging.

    Returns:
        A single-element list with the freshness check result.
    """
    object_id = row.get("id", "UNKNOWN")
    last_updated = row.get("last_updated_date")

    if last_updated is None:
        return [_make_result(
            object_id, "freshness", "last_updated_date",
            False, check_timestamp, "last_updated_date is null.",
        )]

    try:
        # Handle both ISO strings and datetime objects.
        if isinstance(last_updated, str):
            updated_dt = datetime.fromisoformat(last_updated)
        else:
            updated_dt = last_updated

        now = datetime.now(timezone.utc)
        # Ensure timezone-aware comparison.
        if updated_dt.tzinfo is None:
            updated_dt = updated_dt.replace(tzinfo=timezone.utc)

        age_hours = (now - updated_dt).total_seconds() / 3600
        passed = age_hours <= threshold_hours
        details = "" if passed else (
            f"Object is {age_hours:.1f} hours stale "
            f"(threshold: {threshold_hours}h)."
        )
    except (ValueError, TypeError) as e:
        passed = False
        details = f"Could not parse last_updated_date: {e}"

    return [_make_result(
        object_id, "freshness", "last_updated_date",
        passed, check_timestamp, details,
    )]


def check_classification_consistency(
    row: dict[str, Any],
    classification_fields: tuple[str, ...],
    check_timestamp: str,
) -> list[dict[str, Any]]:
    """
    Flag fields whose classification exceeds or contradicts the overall.

    This does not enforce a strict hierarchy rule — it surfaces anomalies
    for human review. A field classified higher than the overall is not
    necessarily wrong, but it warrants attention.

    Args:
        row: A flat dictionary representing one object.
        classification_fields: Tuple of base field names whose
            <name>_classification column should be compared to overall.
        check_timestamp: ISO 8601 timestamp for this check run.

    Returns:
        One result per field that has a classification mismatch.
    """
    # Classification hierarchy for comparison (lower index = lower level).
    hierarchy = ["U", "C", "S", "TS"]

    object_id = row.get("id", "UNKNOWN")
    overall = row.get("overall_classification")
    results = []

    if overall is None:
        return results

    overall_rank = hierarchy.index(overall) if overall in hierarchy else -1

    for field in classification_fields:
        field_class = row.get(f"{field}_classification")
        if field_class is None:
            continue

        field_rank = hierarchy.index(field_class) if field_class in hierarchy else -1

        # Flag if the field's classification is higher than overall.
        passed = field_rank <= overall_rank
        details = "" if passed else (
            f"Field classification '{field_class}' exceeds "
            f"overall classification '{overall}'."
        )
        results.append(_make_result(
            object_id, "classification_consistency",
            field, passed, check_timestamp, details,
        ))

    return results


# ---------------------------------------------------------------------------
# Tier 1 orchestrator: runs all object-level checks on a single row.
# ---------------------------------------------------------------------------

# Default required fields for completeness checks.
DEFAULT_REQUIRED_FIELDS: tuple[str, ...] = (
    "id", "name", "domain", "affiliation",
    "latest_latitude", "latest_longitude",
)

# Default fields to check for classification consistency.
DEFAULT_CLASSIFICATION_FIELDS: tuple[str, ...] = (
    "affiliation", "nationality", "allegiance", "echelon",
    "coi", "domain", "enterprise_object_id", "equipment_condition",
)


def run_object_checks(
    row: dict[str, Any],
    check_timestamp: str,
    required_fields: tuple[str, ...] = DEFAULT_REQUIRED_FIELDS,
    classification_fields: tuple[str, ...] = DEFAULT_CLASSIFICATION_FIELDS,
) -> list[dict[str, Any]]:
    """
    Run all Tier 1 (object-level) quality checks on a single flattened row.

    Collects results from completeness, validity, freshness, and
    classification consistency checks into a single list.

    Args:
        row: A flat dictionary representing one object.
        check_timestamp: ISO 8601 timestamp for this check run.
        required_fields: Fields to check for completeness.
        classification_fields: Fields to check for classification consistency.

    Returns:
        A list of check result dictionaries.
    """
    results: list[dict[str, Any]] = []
    results.extend(check_completeness(row, required_fields, check_timestamp))
    results.extend(check_validity(row, check_timestamp))
    results.extend(check_freshness(row, check_timestamp))
    results.extend(check_classification_consistency(
        row, classification_fields, check_timestamp
    ))
    return results


# ═══════════════════════════════════════════════════════════════════════════
# TIER 2: Dataset-Level Quality Metrics
#
# Each function takes a pandas DataFrame (the output of a flattening
# transform) and returns a list of metric rows. A metric row is a dict
# with: dataset_name, build_timestamp, metric_name, metric_value, details.
# ═══════════════════════════════════════════════════════════════════════════

def _make_metric(
    dataset_name: str,
    build_timestamp: str,
    metric_name: str,
    metric_value: float,
    details: str = "",
) -> dict[str, Any]:
    """Build a single dataset-level metric row."""
    return {
        "dataset_name": dataset_name,
        "build_timestamp": build_timestamp,
        "metric_name": metric_name,
        "metric_value": metric_value,
        "details": details,
    }


def compute_null_rates(
    df: pd.DataFrame,
    dataset_name: str,
    build_timestamp: str,
) -> list[dict[str, Any]]:
    """
    Compute the null rate for every column in the DataFrame.

    Args:
        df: The flattened dataset as a pandas DataFrame.
        dataset_name: Identifier for this dataset (e.g., "unified_objects").
        build_timestamp: ISO 8601 timestamp of the current build.

    Returns:
        One metric row per column with the null percentage.
    """
    if df.empty:
        return []

    total_rows = len(df)
    metrics = []

    for col in df.columns:
        null_count = int(df[col].isna().sum())
        null_rate = null_count / total_rows
        metrics.append(_make_metric(
            dataset_name, build_timestamp,
            f"null_rate__{col}", null_rate,
            f"{null_count}/{total_rows} null values.",
        ))

    return metrics


def compute_row_count(
    df: pd.DataFrame,
    dataset_name: str,
    build_timestamp: str,
    previous_count: Optional[int] = None,
) -> list[dict[str, Any]]:
    """
    Compute the total row count and delta from previous build.

    Args:
        df: The flattened dataset as a pandas DataFrame.
        dataset_name: Identifier for this dataset.
        build_timestamp: ISO 8601 timestamp of the current build.
        previous_count: Row count from the prior build (None if first build).

    Returns:
        One or two metric rows: row_count and optionally row_count_delta.
    """
    current_count = len(df)
    metrics = [_make_metric(
        dataset_name, build_timestamp,
        "row_count", float(current_count),
    )]

    if previous_count is not None:
        delta = current_count - previous_count
        metrics.append(_make_metric(
            dataset_name, build_timestamp,
            "row_count_delta", float(delta),
            f"Previous: {previous_count}, Current: {current_count}.",
        ))

    return metrics


def compute_domain_distribution(
    df: pd.DataFrame,
    dataset_name: str,
    build_timestamp: str,
) -> list[dict[str, Any]]:
    """
    Compute the proportion of objects per domain.

    Only meaningful for the unified dataset where multiple domains coexist.

    Args:
        df: The flattened dataset containing a "domain" column.
        dataset_name: Identifier for this dataset.
        build_timestamp: ISO 8601 timestamp of the current build.

    Returns:
        One metric row per domain with its proportional share.
    """
    if df.empty or "domain" not in df.columns:
        return []

    total = len(df)
    counts = df["domain"].value_counts()
    metrics = []

    for domain_val, count in counts.items():
        proportion = count / total
        metrics.append(_make_metric(
            dataset_name, build_timestamp,
            f"domain_share__{domain_val}", proportion,
            f"{count}/{total} objects.",
        ))

    return metrics


def compute_location_cardinality(
    raw_objects: list[dict[str, Any]],
    dataset_name: str,
    build_timestamp: str,
    alert_threshold: float = LOCATION_CARDINALITY_ALERT_THRESHOLD,
) -> list[dict[str, Any]]:
    """
    Compute the percentage of objects with >1 location entry.

    This is the early-warning metric for the snapshot-to-incremental
    migration decision documented in the design (Section 6.4).

    Args:
        raw_objects: List of parsed JSON dicts (pre-flattening) so we can
                     inspect the raw location array lengths.
        dataset_name: Identifier for this dataset.
        build_timestamp: ISO 8601 timestamp of the current build.
        alert_threshold: Percentage threshold that triggers an alert.

    Returns:
        A single metric row with the multi-location percentage.
    """
    if not raw_objects:
        return []

    total = len(raw_objects)
    multi_count = sum(
        1 for obj in raw_objects
        if len(obj.get("location", [])) > 1
    )
    rate = multi_count / total

    details = f"{multi_count}/{total} objects have >1 location entry."
    if rate > alert_threshold:
        details += (
            f" ALERT: exceeds threshold of {alert_threshold:.1%}. "
            "Review snapshot vs. incremental strategy."
        )

    return [_make_metric(
        dataset_name, build_timestamp,
        "location_cardinality_multi_rate", rate, details,
    )]


def compute_schema_drift(
    raw_objects: list[dict[str, Any]],
    known_top_level_keys: frozenset[str],
    dataset_name: str,
    build_timestamp: str,
) -> list[dict[str, Any]]:
    """
    Detect new top-level keys in the raw JSON that are not yet handled.

    Args:
        raw_objects: List of parsed JSON dicts.
        known_top_level_keys: The set of top-level keys the pipeline
                              currently processes.
        dataset_name: Identifier for this dataset.
        build_timestamp: ISO 8601 timestamp of the current build.

    Returns:
        One metric row per unknown key found, plus a summary metric.
    """
    observed_keys: set[str] = set()
    for obj in raw_objects:
        observed_keys.update(obj.keys())

    unknown_keys = observed_keys - known_top_level_keys
    metrics = []

    # Summary metric: count of unknown keys.
    metrics.append(_make_metric(
        dataset_name, build_timestamp,
        "schema_drift_unknown_key_count", float(len(unknown_keys)),
        f"Unknown keys: {sorted(unknown_keys)}" if unknown_keys else "No drift.",
    ))

    return metrics


def compute_equipment_cardinality(
    raw_objects: list[dict[str, Any]],
    dataset_name: str,
    build_timestamp: str,
    alert_threshold: float = EQUIPMENT_CARDINALITY_ALERT_THRESHOLD,
) -> list[dict[str, Any]]:
    """
    Compute the percentage of objects with >1 equipment entry.

    Mirrors the location cardinality alert. The pipeline currently flattens
    equipment by taking index 0. If objects start carrying multiple equipment
    entries, this alert fires so you can decide whether to explode equipment
    into a separate dataset (like location_history) or adopt a different
    flattening strategy.

    Args:
        raw_objects: List of parsed JSON dicts (pre-flattening).
        dataset_name: Identifier for this dataset.
        build_timestamp: ISO 8601 timestamp of the current build.
        alert_threshold: Percentage threshold that triggers an alert.

    Returns:
        A single metric row with the multi-equipment percentage.
    """
    if not raw_objects:
        return []

    total = len(raw_objects)
    multi_count = sum(
        1 for obj in raw_objects
        if len(obj.get("equipment", [])) > 1
    )
    rate = multi_count / total

    details = f"{multi_count}/{total} objects have >1 equipment entry."
    if rate > alert_threshold:
        details += (
            f" ALERT: exceeds threshold of {alert_threshold:.1%}. "
            "Review equipment flattening strategy."
        )

    return [_make_metric(
        dataset_name, build_timestamp,
        "equipment_cardinality_multi_rate", rate, details,
    )]


# The top-level keys the pipeline currently processes. Used by schema drift
# detection. Update this when you add support for new top-level blocks.
KNOWN_TOP_LEVEL_KEYS: frozenset[str] = frozenset({
    "version", "overallClassification", "id", "name", "sourceId",
    "createdDate", "lastUpdatedDate", "maritimeMetadata", "airMetadata",
    "landMetadata", "location", "equipment", "ontology",
    "enterpriseObjectId",
})


def run_dataset_checks(
    df: pd.DataFrame,
    raw_objects: list[dict[str, Any]],
    dataset_name: str,
    build_timestamp: str,
    previous_row_count: Optional[int] = None,
) -> list[dict[str, Any]]:
    """
    Run all Tier 2 (dataset-level) quality checks.

    Collects null rates, row counts, domain distribution, location
    cardinality, equipment cardinality, and schema drift into a single
    list of metric rows.

    Args:
        df: The flattened output DataFrame.
        raw_objects: The parsed JSON dicts (for cardinality and schema
                     drift checks that need pre-flattened data).
        dataset_name: Identifier for this dataset.
        build_timestamp: ISO 8601 timestamp of the current build.
        previous_row_count: Row count from prior build (None if first build).

    Returns:
        A list of metric dictionaries.
    """
    metrics: list[dict[str, Any]] = []
    metrics.extend(compute_null_rates(df, dataset_name, build_timestamp))
    metrics.extend(compute_row_count(
        df, dataset_name, build_timestamp, previous_row_count
    ))
    metrics.extend(compute_domain_distribution(
        df, dataset_name, build_timestamp
    ))
    metrics.extend(compute_location_cardinality(
        raw_objects, dataset_name, build_timestamp
    ))
    metrics.extend(compute_equipment_cardinality(
        raw_objects, dataset_name, build_timestamp
    ))
    metrics.extend(compute_schema_drift(
        raw_objects, KNOWN_TOP_LEVEL_KEYS, dataset_name, build_timestamp
    ))
    return metrics


# ═══════════════════════════════════════════════════════════════════════════
# TIER 3: Pipeline-Level Observability
#
# Functions for tracking file delivery, ingestion health, and build status.
# ═══════════════════════════════════════════════════════════════════════════

def build_ingestion_manifest_row(
    filename: str,
    file_size_bytes: int,
    ingestion_timestamp: str,
    processing_status: str,
    error_message: str = "",
) -> dict[str, Any]:
    """
    Create a single row for the ingestion_manifest dataset.

    Called once per file during raw dataset processing to track what was
    delivered, when, and whether it processed successfully.

    Args:
        filename: Name or path of the ingested file.
        file_size_bytes: Size of the file in bytes.
        ingestion_timestamp: ISO 8601 timestamp of processing.
        processing_status: One of "SUCCESS", "PARSE_ERROR", "FLATTEN_ERROR".
        error_message: Description of the error (empty for successful files).

    Returns:
        A flat dictionary for one manifest row.
    """
    return {
        "filename": filename,
        "file_size_bytes": file_size_bytes,
        "ingestion_timestamp": ingestion_timestamp,
        "processing_status": processing_status,
        "error_message": error_message,
    }


def check_delivery_gaps(
    manifest_df: pd.DataFrame,
    expected_cadence_hours: float,
    check_timestamp: str,
) -> list[dict[str, Any]]:
    """
    Detect gaps in file delivery that exceed the expected cadence.

    Analyzes the ingestion_manifest to find periods where no files arrived
    for longer than expected. Returns metric rows for the monitoring dataset.

    Args:
        manifest_df: The ingestion_manifest DataFrame with an
                     "ingestion_timestamp" column (ISO 8601 strings).
        expected_cadence_hours: The expected maximum gap between deliveries.
        check_timestamp: ISO 8601 timestamp of this check run.

    Returns:
        A list of metric rows, one per detected gap.
    """
    if manifest_df.empty:
        return [_make_metric(
            "ingestion_manifest", check_timestamp,
            "delivery_gap_detected", 1.0,
            "No files in manifest — possible total delivery failure.",
        )]

    timestamps = pd.to_datetime(manifest_df["ingestion_timestamp"], utc=True)
    timestamps = pd.Series(timestamps).sort_values()

    metrics = []
    for i in range(1, len(timestamps)):
        gap_hours = (timestamps.iloc[i] - timestamps.iloc[i - 1]).total_seconds() / 3600
        if gap_hours > expected_cadence_hours:
            metrics.append(_make_metric(
                "ingestion_manifest", check_timestamp,
                "delivery_gap_detected", gap_hours,
                f"Gap of {gap_hours:.1f}h between "
                f"{timestamps.iloc[i-1].isoformat()} and "
                f"{timestamps.iloc[i].isoformat()} "
                f"(expected max: {expected_cadence_hours}h).",
            ))

    # Also check staleness: time since last delivery.
    now = datetime.now(timezone.utc)
    last_delivery = timestamps.iloc[-1]
    hours_since_last = (now - last_delivery).total_seconds() / 3600
    if hours_since_last > expected_cadence_hours:
        metrics.append(_make_metric(
            "ingestion_manifest", check_timestamp,
            "delivery_stale", hours_since_last,
            f"No delivery in {hours_since_last:.1f}h "
            f"(expected max: {expected_cadence_hours}h).",
        ))

    return metrics
