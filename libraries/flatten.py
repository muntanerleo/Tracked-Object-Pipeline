"""
Pure functions for flattening ISM-wrapped JSON objects into flat dictionaries.

Every function in this module is pure: it takes a dictionary (or primitive)
as input and returns a new dictionary (or primitive) as output. No side
effects, no mutations, no I/O. This makes the flattening logic independently
testable and composable.

The core abstraction is the *field mapping* — a dictionary that maps output
column names to dot-delimited paths into the source JSON. The extraction
engine walks each mapping entry, navigates the path, and pulls the value
and its classification. Adding a new field means adding one mapping entry
in constants.py, not writing new extraction code here.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Path navigation
# ---------------------------------------------------------------------------

def get_nested_value(data: dict[str, Any], path: str) -> Any:
    """
    Navigate a dot-delimited path into a nested dictionary.

    Supports integer path segments for list indexing (e.g., "equipment.0.condition"
    navigates to data["equipment"][0]["condition"]).

    Args:
        data: The source dictionary to navigate.
        path: Dot-delimited path (e.g., "ontology.domain").

    Returns:
        The value at the path, or None if any segment is missing.
    """
    current = data
    for segment in path.split("."):
        if current is None:
            return None

        # Handle list indexing when the segment is a digit.
        if isinstance(current, list):
            try:
                current = current[int(segment)]
            except (IndexError, ValueError):
                return None
        elif isinstance(current, dict):
            current = current.get(segment)
        else:
            return None

    return current


# ---------------------------------------------------------------------------
# ISM-aware field extraction
# ---------------------------------------------------------------------------

def extract_ism_field(
    data: dict[str, Any],
    path: str,
) -> tuple[Any, Optional[str]]:
    """
    Extract a value and its classification from an ISM-wrapped field.

    Most fields in the source JSON follow this shape:
        {"value": <data>, "ism": {"classification": "U", ...}}

    This function navigates to the field at *path*, pulls the "value" key
    for the data, and "ism.classification" for the classification string.

    Args:
        data: The parsed JSON dictionary.
        path: Dot-delimited path to the ISM-wrapped field
              (e.g., "ontology.affiliation").

    Returns:
        A tuple of (value, classification). Both are None if the path
        does not resolve or the field lacks the expected structure.
    """
    field = get_nested_value(data, path)

    if not isinstance(field, dict):
        return (None, None)

    value = field.get("value")
    classification = get_nested_value(field, "ism.classification")

    return (value, classification)


def extract_ism_fields(
    data: dict[str, Any],
    field_mapping: dict[str, str],
) -> dict[str, Any]:
    """
    Apply a field mapping to extract all ISM-wrapped fields into a flat dict.

    For each entry in the mapping, this produces two output keys:
      - column_name          → the field's value
      - column_name_classification → the field's ISM classification

    Args:
        data: The parsed JSON dictionary.
        field_mapping: Maps output column names to dot-delimited JSON paths.

    Returns:
        A flat dictionary with value and classification columns for every
        mapped field.
    """
    result: dict[str, Any] = {}

    for column_name, json_path in field_mapping.items():
        value, classification = extract_ism_field(data, json_path)
        result[column_name] = value
        result[f"{column_name}_classification"] = classification

    return result


# ---------------------------------------------------------------------------
# Scalar field extraction (non-ISM-wrapped)
# ---------------------------------------------------------------------------

def extract_scalar_fields(
    data: dict[str, Any],
    field_mapping: dict[str, str],
) -> dict[str, Any]:
    """
    Extract simple scalar fields (no ISM wrapper) into a flat dict.

    Args:
        data: The parsed JSON dictionary.
        field_mapping: Maps output column names to dot-delimited JSON paths.

    Returns:
        A flat dictionary with one entry per mapped field.
    """
    return {
        column_name: get_nested_value(data, json_path)
        for column_name, json_path in field_mapping.items()
    }


# ---------------------------------------------------------------------------
# Epoch timestamp conversion
# ---------------------------------------------------------------------------

def extract_epoch_fields(
    data: dict[str, Any],
    field_mapping: dict[str, str],
) -> dict[str, Any]:
    """
    Extract epoch-seconds fields and convert them to ISO 8601 timestamps.

    Args:
        data: The parsed JSON dictionary.
        field_mapping: Maps output column names to dot-delimited JSON paths
                       where the value is an integer epoch (seconds).

    Returns:
        A flat dictionary with ISO 8601 timestamp strings (or None if the
        source value is missing or not a valid epoch).
    """
    result: dict[str, Any] = {}

    for column_name, json_path in field_mapping.items():
        raw = get_nested_value(data, json_path)
        result[column_name] = _epoch_to_iso(raw)

    return result


def _epoch_to_iso(epoch: Any) -> Optional[str]:
    """
    Convert an epoch-seconds value to an ISO 8601 string.

    Returns None for non-numeric or missing values rather than raising.
    """
    if epoch is None:
        return None
    try:
        return datetime.fromtimestamp(int(epoch), tz=timezone.utc).isoformat()
    except (ValueError, TypeError, OSError):
        return None


# ---------------------------------------------------------------------------
# Location resolution
# ---------------------------------------------------------------------------

def resolve_latest_location(data: dict[str, Any]) -> dict[str, Any]:
    """
    Extract the most recent location entry from the location array.

    Sorts by the "timestamp" field (descending) and returns flat columns
    for the latest observation. If the location array is empty or missing,
    returns None for every location column.

    Args:
        data: The parsed JSON dictionary containing a "location" array.

    Returns:
        A flat dictionary with keys: latest_latitude, latest_longitude,
        latest_location_timestamp, latest_location_id,
        latest_location_derivation, latest_location_classification.
    """
    empty_location = {
        "latest_latitude": None,
        "latest_longitude": None,
        "latest_location_timestamp": None,
        "latest_location_id": None,
        "latest_location_derivation": None,
        "latest_location_classification": None,
    }

    locations = data.get("location")
    if not locations or not isinstance(locations, list):
        return empty_location

    # Sort by timestamp descending; entries missing a timestamp sort last.
    sorted_locations = sorted(
        locations,
        key=lambda loc: loc.get("timestamp", ""),
        reverse=True,
    )

    latest = sorted_locations[0]
    classification = get_nested_value(latest, "ism.classification")

    return {
        "latest_latitude": latest.get("latitude"),
        "latest_longitude": latest.get("longitude"),
        "latest_location_timestamp": latest.get("timestamp"),
        "latest_location_id": latest.get("id"),
        "latest_location_derivation": latest.get("derivation"),
        "latest_location_classification": classification,
    }


def derive_geopoint(latitude: Any, longitude: Any) -> Optional[str]:
    """
    Derive a Foundry-compatible geopoint string from lat/lon.

    Foundry's geopoint property expects "latitude,longitude" as a string
    (e.g., "33.78,-120.76") using WGS 84 coordinates.

    Args:
        latitude: Latitude value (numeric or None).
        longitude: Longitude value (numeric or None).

    Returns:
        A "lat,lon" string, or None if either coordinate is missing.
    """
    if latitude is None or longitude is None:
        return None
    try:
        return f"{float(latitude)},{float(longitude)}"
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------------------
# Location history explosion
# ---------------------------------------------------------------------------

def explode_locations(
    data: dict[str, Any],
    ingestion_timestamp: str,
) -> list[dict[str, Any]]:
    """
    Explode the location array into one flat dict per observation.

    Each dict in the returned list represents a single row in the
    location_history dataset.

    Args:
        data: The parsed JSON dictionary.
        ingestion_timestamp: ISO 8601 timestamp of when this record was
                             processed (set by the calling transform).

    Returns:
        A list of flat dictionaries, one per location entry. Returns an
        empty list if the location array is missing or empty.
    """
    object_id = data.get("id")
    locations = data.get("location")

    if not locations or not isinstance(locations, list):
        return []

    rows: list[dict[str, Any]] = []
    for loc in locations:
        classification = get_nested_value(loc, "ism.classification")
        rows.append({
            "object_id": object_id,
            "location_id": loc.get("id"),
            "timestamp": loc.get("timestamp"),
            "latitude": loc.get("latitude"),
            "longitude": loc.get("longitude"),
            "derivation": loc.get("derivation"),
            "location_classification": classification,
            "ingestion_timestamp": ingestion_timestamp,
        })

    return rows


# ---------------------------------------------------------------------------
# Unified record assembly
# ---------------------------------------------------------------------------

def flatten_to_unified(data: dict[str, Any]) -> dict[str, Any]:
    """
    Flatten a parsed JSON object into a unified dataset row.

    Combines scalar fields, ISM-wrapped fields, epoch conversions, latest
    location resolution, overall classification, and geopoint derivation
    into a single flat dictionary ready for DataFrame insertion.

    This function imports field mappings from constants to keep the
    extraction logic declarative and data-driven.

    Args:
        data: A single parsed JSON object dictionary.

    Returns:
        A flat dictionary whose keys match the unified dataset schema.
    """
    # Import here to keep this module's function signatures clean
    # and avoid circular dependencies if constants ever references flatten.
    from libraries.constants import (
        SHARED_ISM_FIELD_MAPPING,
        SHARED_SCALAR_FIELD_MAPPING,
        SHARED_EPOCH_FIELD_MAPPING,
        OVERALL_CLASSIFICATION_PATH,
    )

    # 1. Scalar fields (id, name, source_id, version).
    record = extract_scalar_fields(data, SHARED_SCALAR_FIELD_MAPPING)

    # 2. Epoch timestamp fields (created_date, last_updated_date).
    record.update(extract_epoch_fields(data, SHARED_EPOCH_FIELD_MAPPING))

    # 3. ISM-wrapped fields (affiliation, domain, etc. + classifications).
    record.update(extract_ism_fields(data, SHARED_ISM_FIELD_MAPPING))

    # 4. Overall classification (unique path, not ISM-wrapped).
    record["overall_classification"] = get_nested_value(
        data, OVERALL_CLASSIFICATION_PATH
    )

    # 5. Latest location + geopoint derivation.
    location = resolve_latest_location(data)
    record.update(location)
    record["geopoint"] = derive_geopoint(
        location["latest_latitude"],
        location["latest_longitude"],
    )

    return record
