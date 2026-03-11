"""
Tests for the core flattening library (libraries/flatten.py).

Organized by function under test, with edge cases grouped alongside
the happy path for each function.
"""
from __future__ import annotations

import sys
import os
import pytest

# Ensure the project root is on the path so "libraries" resolves.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from libraries.flatten import (
    get_nested_value,
    extract_ism_field,
    extract_ism_fields,
    extract_scalar_fields,
    extract_epoch_fields,
    resolve_latest_location,
    derive_geopoint,
    explode_locations,
    flatten_to_unified,
)
from tests.fixtures import (
    make_maritime_object,
    make_minimal_object,
    make_mixed_classification_object,
    make_multi_location_object,
)


# ── get_nested_value ──────────────────────────────────────────────────────

def test_get_nested_value_simple_path():
    data = {"a": {"b": {"c": 42}}}
    assert get_nested_value(data, "a.b.c") == 42


def test_get_nested_value_top_level():
    data = {"name": "hello"}
    assert get_nested_value(data, "name") == "hello"


def test_get_nested_value_list_indexing():
    data = {"items": [{"x": 1}, {"x": 2}]}
    assert get_nested_value(data, "items.0.x") == 1
    assert get_nested_value(data, "items.1.x") == 2


def test_get_nested_value_missing_key_returns_none():
    data = {"a": {"b": 1}}
    assert get_nested_value(data, "a.c.d") is None


def test_get_nested_value_missing_list_index_returns_none():
    data = {"items": [{"x": 1}]}
    assert get_nested_value(data, "items.5.x") is None


def test_get_nested_value_none_data():
    assert get_nested_value({}, "a.b") is None


# ── extract_ism_field ─────────────────────────────────────────────────────

def test_extract_ism_field_from_maritime_object():
    data = make_maritime_object()
    value, classification = extract_ism_field(data, "ontology.affiliation")
    assert value == "F"
    assert classification == "U"


def test_extract_ism_field_equipment_via_list_index():
    data = make_maritime_object()
    value, classification = extract_ism_field(data, "equipment.0.condition")
    assert value == "UNC"
    assert classification == "U"


def test_extract_ism_field_missing_path_returns_nones():
    data = make_maritime_object()
    value, classification = extract_ism_field(data, "nonexistent.path")
    assert value is None
    assert classification is None


def test_extract_ism_field_mixed_classification():
    data = make_mixed_classification_object()
    # affiliation is Secret in this fixture.
    value, classification = extract_ism_field(data, "ontology.affiliation")
    assert value == "H"
    assert classification == "S"
    # nationality is Unclassified in this fixture.
    value, classification = extract_ism_field(data, "ontology.nationality")
    assert value == "RU"
    assert classification == "U"


# ── extract_ism_fields (batch) ────────────────────────────────────────────

def test_extract_ism_fields_produces_value_and_classification_columns():
    data = make_maritime_object()
    mapping = {
        "affiliation": "ontology.affiliation",
        "domain": "ontology.domain",
    }
    result = extract_ism_fields(data, mapping)

    assert result["affiliation"] == "F"
    assert result["affiliation_classification"] == "U"
    assert result["domain"] == "MARITIME"
    assert result["domain_classification"] == "U"


def test_extract_ism_fields_maritime_metadata():
    data = make_maritime_object()
    mapping = {
        "sconum": "maritimeMetadata.sconum",
        "imo": "maritimeMetadata.imo",
        "mmsi": "maritimeMetadata.mmsi",
        "hull_number": "maritimeMetadata.hullNumber",
        "pennant_number": "maritimeMetadata.pennantNumber",
        "ship_class": "maritimeMetadata.shipClass",
        "ship_name": "maritimeMetadata.shipName",
    }
    result = extract_ism_fields(data, mapping)

    assert result["sconum"] == "SS-87654321"
    assert result["imo"] == "IMO 9876543"
    assert result["mmsi"] == "366876543"
    assert result["hull_number"] == "DDG-105"
    assert result["pennant_number"] == "D47"
    assert result["ship_class"] == "Surface Vessel"
    assert result["ship_name"] == "USS Chin Chong"

    # All classifications should be "U" in the standard fixture.
    for col in mapping:
        assert result[f"{col}_classification"] == "U"


# ── extract_scalar_fields ─────────────────────────────────────────────────

def test_extract_scalar_fields():
    data = make_maritime_object()
    mapping = {"id": "id", "name": "name", "source_id": "sourceId"}
    result = extract_scalar_fields(data, mapping)

    assert result["id"] == "59a4e7ed-778c-4b5f-824b-521fca1b9ba7"
    assert result["name"] == "USS Chin Chong"
    assert result["source_id"] == "gide-12345678"


# ── extract_epoch_fields ──────────────────────────────────────────────────

def test_extract_epoch_fields_converts_to_iso():
    data = make_maritime_object()
    mapping = {"created_date": "createdDate"}
    result = extract_epoch_fields(data, mapping)

    # createdDate = 1679630400 → 2023-03-24T04:00:00+00:00
    assert result["created_date"] is not None
    assert "2023-03-24" in result["created_date"]


def test_extract_epoch_fields_missing_returns_none():
    data = {"createdDate": None}
    mapping = {"created_date": "createdDate"}
    result = extract_epoch_fields(data, mapping)
    assert result["created_date"] is None


# ── resolve_latest_location ───────────────────────────────────────────────

def test_resolve_latest_location_single_entry():
    data = make_maritime_object()
    loc = resolve_latest_location(data)

    assert loc["latest_latitude"] == 33.78
    assert loc["latest_longitude"] == -120.76
    assert loc["latest_location_id"] == "a52176c3-b473-4782-b0e4-4b045ed61ec0"
    assert loc["latest_location_derivation"] == "Point"
    assert loc["latest_location_classification"] == "U"
    assert "2025-07-04" in loc["latest_location_timestamp"]


def test_resolve_latest_location_picks_most_recent():
    data = make_multi_location_object()
    loc = resolve_latest_location(data)

    # loc-003 has the latest timestamp (16:00:00).
    assert loc["latest_latitude"] == 36.0
    assert loc["latest_longitude"] == -120.0
    assert loc["latest_location_id"] == "loc-003"


def test_resolve_latest_location_empty_array_returns_nones():
    data = make_minimal_object()
    loc = resolve_latest_location(data)

    assert loc["latest_latitude"] is None
    assert loc["latest_longitude"] is None
    assert loc["latest_location_id"] is None


def test_resolve_latest_location_missing_key_returns_nones():
    data = {"id": "no-location"}
    loc = resolve_latest_location(data)
    assert loc["latest_latitude"] is None


# ── derive_geopoint ───────────────────────────────────────────────────────

def test_derive_geopoint_valid():
    assert derive_geopoint(33.78, -120.76) == "33.78,-120.76"


def test_derive_geopoint_none_lat():
    assert derive_geopoint(None, -120.76) is None


def test_derive_geopoint_none_lon():
    assert derive_geopoint(33.78, None) is None


def test_derive_geopoint_both_none():
    assert derive_geopoint(None, None) is None


# ── explode_locations ─────────────────────────────────────────────────────

def test_explode_locations_single_entry():
    data = make_maritime_object()
    rows = explode_locations(data, "2026-03-10T00:00:00Z")

    assert len(rows) == 1
    assert rows[0]["object_id"] == "59a4e7ed-778c-4b5f-824b-521fca1b9ba7"
    assert rows[0]["latitude"] == 33.78
    assert rows[0]["location_classification"] == "U"
    assert rows[0]["ingestion_timestamp"] == "2026-03-10T00:00:00Z"


def test_explode_locations_multiple_entries():
    data = make_multi_location_object()
    rows = explode_locations(data, "2026-03-10T00:00:00Z")

    assert len(rows) == 3
    location_ids = {row["location_id"] for row in rows}
    assert location_ids == {"loc-001", "loc-002", "loc-003"}


def test_explode_locations_empty_array():
    data = make_minimal_object()
    rows = explode_locations(data, "2026-03-10T00:00:00Z")
    assert rows == []


# ── flatten_to_unified ────────────────────────────────────────────────────

def test_flatten_to_unified_maritime_object():
    data = make_maritime_object()
    row = flatten_to_unified(data)

    # Scalar fields.
    assert row["id"] == "59a4e7ed-778c-4b5f-824b-521fca1b9ba7"
    assert row["name"] == "USS Chin Chong"
    assert row["source_id"] == "gide-12345678"
    assert row["version"] == 6

    # Epoch conversions are present and non-null.
    assert row["created_date"] is not None
    assert row["last_updated_date"] is not None

    # ISM-wrapped fields with classifications.
    assert row["domain"] == "MARITIME"
    assert row["domain_classification"] == "U"
    assert row["affiliation"] == "F"
    assert row["affiliation_classification"] == "U"
    assert row["allegiance"] == "CHN"
    assert row["coi"] == "INDOPACOM"
    assert row["equipment_condition"] == "UNC"

    # Overall classification.
    assert row["overall_classification"] == "U"

    # Location.
    assert row["latest_latitude"] == 33.78
    assert row["latest_longitude"] == -120.76
    assert row["geopoint"] == "33.78,-120.76"


def test_flatten_to_unified_minimal_object():
    """Minimal object should flatten without errors; missing fields are None."""
    data = make_minimal_object()
    row = flatten_to_unified(data)

    assert row["id"] == "minimal-0001"
    assert row["domain"] == "LAND"

    # No maritime metadata, no enterprise object — should be None.
    assert row.get("enterprise_object_id") is None
    assert row["latest_latitude"] is None
    assert row["geopoint"] is None


def test_flatten_to_unified_mixed_classification():
    """Field-level classifications should differ from overall."""
    data = make_mixed_classification_object()
    row = flatten_to_unified(data)

    assert row["overall_classification"] == "S"
    assert row["affiliation_classification"] == "S"
    assert row["nationality_classification"] == "U"  # Lower than overall.
    assert row["allegiance_classification"] == "S"
    assert row["coi_classification"] == "U"
