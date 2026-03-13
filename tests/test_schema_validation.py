"""
Tests for the schema validation module (libraries/schema_validation.py).

Tests the validation gate that sits between JSON parsing and flattening.
"""
from __future__ import annotations

import copy
import json
import sys
import os

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from libraries.schema_validation import (
    load_schema,
    validate_object,
    ValidationResult,
)
from tests.fixtures import (
    make_maritime_object,
    make_minimal_object,
    make_mixed_classification_object,
    make_multi_location_object,
)


SCHEMA_PATH = os.path.join(
    os.path.dirname(__file__), "..", "config", "tracked_object_schema.json"
)


@pytest.fixture
def schema():
    """Load the tracked object schema for tests."""
    return load_schema(SCHEMA_PATH)


# ── Schema loading ────────────────────────────────────────────────────────

def test_load_schema_returns_dict():
    schema = load_schema(SCHEMA_PATH)
    assert isinstance(schema, dict)
    assert "$schema" in schema
    assert "$defs" in schema


def test_load_schema_missing_file_raises():
    with pytest.raises(FileNotFoundError, match="Schema file not found"):
        load_schema("/nonexistent/path/schema.json")


# ── Valid objects ─────────────────────────────────────────────────────────

def test_valid_maritime_object(schema):
    data = make_maritime_object()
    result = validate_object(data, schema)
    assert result.valid is True
    assert result.errors == []
    assert result.error_count() == 0
    assert result.error_summary() == ""


def test_valid_minimal_object(schema):
    """Minimal object has empty arrays but should still pass."""
    data = make_minimal_object()
    result = validate_object(data, schema)
    assert result.valid is True


def test_valid_mixed_classification_object(schema):
    data = make_mixed_classification_object()
    result = validate_object(data, schema)
    assert result.valid is True


def test_valid_multi_location_object(schema):
    data = make_multi_location_object()
    result = validate_object(data, schema)
    assert result.valid is True


# ── Missing required fields ───────────────────────────────────────────────

def test_missing_required_id(schema):
    data = make_maritime_object()
    del data["id"]
    result = validate_object(data, schema)
    assert result.valid is False
    assert any(e.validator == "required" for e in result.errors)
    assert any("id" in e.message for e in result.errors)


def test_missing_required_ontology(schema):
    data = make_maritime_object()
    del data["ontology"]
    result = validate_object(data, schema)
    assert result.valid is False
    assert any("ontology" in e.message for e in result.errors)


def test_missing_required_location(schema):
    data = make_maritime_object()
    del data["location"]
    result = validate_object(data, schema)
    assert result.valid is False


def test_missing_required_domain_in_ontology(schema):
    data = make_maritime_object()
    del data["ontology"]["domain"]
    result = validate_object(data, schema)
    assert result.valid is False
    assert any("domain" in e.message for e in result.errors)


# ── Type violations ───────────────────────────────────────────────────────

def test_wrong_type_version(schema):
    data = make_maritime_object()
    data["version"] = "not_an_integer"
    result = validate_object(data, schema)
    assert result.valid is False
    assert any(e.path == "version" for e in result.errors)


def test_wrong_type_created_date(schema):
    data = make_maritime_object()
    data["createdDate"] = "not_an_epoch"
    result = validate_object(data, schema)
    assert result.valid is False


def test_location_latitude_out_of_range(schema):
    data = make_maritime_object()
    data["location"][0]["latitude"] = 999.0
    result = validate_object(data, schema)
    assert result.valid is False
    assert any("maximum" in e.message.lower() or "999" in e.message for e in result.errors)


def test_location_longitude_out_of_range(schema):
    data = make_maritime_object()
    data["location"][0]["longitude"] = -200.0
    result = validate_object(data, schema)
    assert result.valid is False


# ── ISM-wrapped field violations ──────────────────────────────────────────

def test_ism_wrapped_field_missing_value(schema):
    data = make_maritime_object()
    del data["ontology"]["affiliation"]["value"]
    result = validate_object(data, schema)
    assert result.valid is False
    assert any("value" in e.message for e in result.errors)


def test_ism_wrapped_field_missing_ism(schema):
    data = make_maritime_object()
    del data["ontology"]["domain"]["ism"]
    result = validate_object(data, schema)
    assert result.valid is False


def test_invalid_classification_enum(schema):
    data = make_maritime_object()
    data["overallClassification"]["classification"] = "INVALID"
    result = validate_object(data, schema)
    assert result.valid is False
    assert any("enum" in e.validator or "INVALID" in e.message for e in result.errors)


# ── Multiple errors collected ─────────────────────────────────────────────

def test_multiple_errors_collected(schema):
    """Validation should report all errors, not just the first."""
    data = make_maritime_object()
    del data["id"]
    del data["name"]
    data["version"] = "wrong_type"

    result = validate_object(data, schema)
    assert result.valid is False
    # Should have at least 3 errors: 2 missing required + 1 wrong type.
    assert result.error_count() >= 3


def test_error_summary_contains_all_paths(schema):
    data = make_maritime_object()
    del data["id"]
    data["version"] = "wrong"

    result = validate_object(data, schema)
    summary = result.error_summary()
    assert "id" in summary
    assert "version" in summary


# ── Additional properties (schema drift) ──────────────────────────────────

def test_additional_top_level_properties_allowed(schema):
    """
    The schema uses additionalProperties: true at the top level,
    so unknown keys should NOT cause validation failures. Schema drift
    is detected by the quality module, not by the JSON Schema validator.
    """
    data = make_maritime_object()
    data["brandNewField"] = "surprise"
    result = validate_object(data, schema)
    assert result.valid is True


# ── ValidationError serialization ─────────────────────────────────────────

def test_validation_error_to_dict(schema):
    data = make_maritime_object()
    del data["id"]
    result = validate_object(data, schema)

    assert result.valid is False
    error_dict = result.errors[0].to_dict()
    assert "path" in error_dict
    assert "message" in error_dict
    assert "validator" in error_dict
    assert "schema_path" in error_dict


# ── No schema provided ────────────────────────────────────────────────────

def test_validate_with_empty_schema_catches_everything(schema):
    """Validating against a permissive schema should pass anything."""
    data = make_maritime_object()
    permissive = {"type": "object"}
    result = validate_object(data, schema=permissive)
    assert result.valid is True


def test_validate_with_strict_schema_catches_extras():
    """A schema with additionalProperties: false should flag extra keys."""
    data = {"id": "test", "extra_field": "surprise"}
    strict = {
        "type": "object",
        "properties": {"id": {"type": "string"}},
        "additionalProperties": False,
    }
    result = validate_object(data, schema=strict)
    assert result.valid is False
