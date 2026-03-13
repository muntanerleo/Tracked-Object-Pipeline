"""
Tests for the mapping generator utility (libraries/mapping_generator.py).

Verifies that walking the JSON Schema produces mappings that match
the hand-written ones in constants.py.
"""
from __future__ import annotations

import sys
import os

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from libraries.schema_validation import load_schema
from libraries.mapping_generator import (
    generate_shared_mappings,
    generate_domain_mapping,
    generate_all_domain_mappings,
    diff_mappings,
    format_mapping_as_python,
    _camel_to_snake,
    _is_ism_wrapped,
    _resolve_ref,
)
from libraries.constants import (
    SHARED_ISM_FIELD_MAPPING,
    SHARED_SCALAR_FIELD_MAPPING,
    SHARED_EPOCH_FIELD_MAPPING,
    DOMAIN_ISM_FIELD_MAPPINGS,
)


SCHEMA_PATH = os.path.join(
    os.path.dirname(__file__), "..", "config", "tracked_object_schema.json"
)


@pytest.fixture
def schema():
    return load_schema(SCHEMA_PATH)


# ── camelCase to snake_case ───────────────────────────────────────────────

def test_camel_to_snake_simple():
    assert _camel_to_snake("hullNumber") == "hull_number"


def test_camel_to_snake_already_lowercase():
    assert _camel_to_snake("name") == "name"


def test_camel_to_snake_abbreviation():
    assert _camel_to_snake("sourceId") == "source_id"


def test_camel_to_snake_all_caps():
    assert _camel_to_snake("IMO") == "imo"


def test_camel_to_snake_multi_word():
    assert _camel_to_snake("lastUpdatedDate") == "last_updated_date"


def test_camel_to_snake_enterprise():
    assert _camel_to_snake("enterpriseObjectId") == "enterprise_object_id"


# ── $ref resolution ───────────────────────────────────────────────────────

def test_resolve_ref_valid(schema):
    result = _resolve_ref("#/$defs/ismWrappedString", schema)
    assert result.get("type") == "object"
    assert "value" in result.get("required", [])


def test_resolve_ref_invalid():
    result = _resolve_ref("#/$defs/nonexistent", {"$defs": {}})
    assert result == {}


def test_resolve_ref_non_local():
    result = _resolve_ref("https://external.com/schema", {})
    assert result == {}


# ── ISM-wrapped detection ─────────────────────────────────────────────────

def test_is_ism_wrapped_direct(schema):
    sub_schema = {
        "type": "object",
        "required": ["value", "ism"],
        "properties": {"value": {"type": "string"}, "ism": {}},
    }
    assert _is_ism_wrapped(sub_schema, schema) is True


def test_is_ism_wrapped_via_ref(schema):
    sub_schema = {"$ref": "#/$defs/ismWrappedString"}
    assert _is_ism_wrapped(sub_schema, schema) is True


def test_is_not_ism_wrapped_scalar(schema):
    sub_schema = {"type": "string"}
    assert _is_ism_wrapped(sub_schema, schema) is False


def test_is_not_ism_wrapped_array(schema):
    sub_schema = {"type": "array", "items": {"type": "string"}}
    assert _is_ism_wrapped(sub_schema, schema) is False


# ── Shared mapping generation ─────────────────────────────────────────────

def test_generate_shared_ism_mappings_match_constants(schema):
    """
    Generated ISM mappings should contain all entries from the
    hand-written SHARED_ISM_FIELD_MAPPING in constants.py, including
    equipment fields derived from x-flatten annotations.
    """
    ism, _, _ = generate_shared_mappings(schema)

    for key, path in SHARED_ISM_FIELD_MAPPING.items():
        assert key in ism, (
            f"Missing ISM mapping for '{key}'. "
            f"Generated keys: {sorted(ism.keys())}"
        )
        assert ism[key] == path, (
            f"Path mismatch for '{key}': "
            f"generated '{ism[key]}', expected '{path}'"
        )


def test_generate_shared_scalar_mappings_match_constants(schema):
    """
    Generated scalar mappings should contain all entries from
    SHARED_SCALAR_FIELD_MAPPING.
    """
    _, scalar, _ = generate_shared_mappings(schema)

    for key, path in SHARED_SCALAR_FIELD_MAPPING.items():
        assert key in scalar, f"Missing scalar mapping for '{key}'."
        assert scalar[key] == path


def test_generate_shared_epoch_mappings_match_constants(schema):
    """
    Generated epoch mappings should contain all entries from
    SHARED_EPOCH_FIELD_MAPPING.
    """
    _, _, epoch = generate_shared_mappings(schema)

    for key, path in SHARED_EPOCH_FIELD_MAPPING.items():
        assert key in epoch, f"Missing epoch mapping for '{key}'."
        assert epoch[key] == path


def test_generate_shared_ism_excludes_location(schema):
    """
    Location has dedicated extraction logic and should not appear
    in the ISM mapping.
    """
    ism, _, _ = generate_shared_mappings(schema)
    assert "location" not in ism
    assert "overall_classification" not in ism


def test_generate_shared_ism_includes_equipment_via_xflatten(schema):
    """
    Equipment fields should be auto-generated from the x-flatten
    annotation, using array-index paths like equipment.0.condition.
    """
    ism, _, _ = generate_shared_mappings(schema)
    assert "equipment_condition" in ism
    assert ism["equipment_condition"] == "equipment.0.condition"
    assert "equipment_equipment_type" in ism
    assert ism["equipment_equipment_type"] == "equipment.0.equipmentType"
    assert "equipment_operational_status" in ism
    assert ism["equipment_operational_status"] == "equipment.0.operationalStatus"


def test_xflatten_uses_prefix_from_annotation(schema):
    """All equipment fields should be prefixed with 'equipment_'."""
    ism, _, _ = generate_shared_mappings(schema)
    equipment_fields = {k: v for k, v in ism.items() if v.startswith("equipment.")}
    for key in equipment_fields:
        assert key.startswith("equipment_"), (
            f"Expected 'equipment_' prefix on '{key}'"
        )


def test_unannotated_array_is_skipped(schema):
    """
    The location array has no x-flatten annotation, so it should
    be skipped entirely (handled by dedicated resolve_latest_location).
    """
    ism, scalar, epoch = generate_shared_mappings(schema)
    all_keys = set(ism) | set(scalar) | set(epoch)
    location_keys = {k for k in all_keys if "location" in k.lower() and "latest" not in k.lower()}
    assert location_keys == set()


def test_generate_shared_ism_includes_ontology_fields(schema):
    """The generator should walk into ontology.properties."""
    ism, _, _ = generate_shared_mappings(schema)

    ontology_fields = {"affiliation", "nationality", "allegiance", "echelon", "domain", "coi"}
    for field in ontology_fields:
        assert field in ism, f"Missing ontology field '{field}' in ISM mapping."
        assert ism[field].startswith("ontology."), (
            f"Expected 'ontology.' prefix for '{field}', got '{ism[field]}'."
        )


# ── Domain mapping generation ─────────────────────────────────────────────

def test_generate_maritime_domain_mapping_matches_constants(schema):
    """
    Generated maritime mapping should match the hand-written
    DOMAIN_ISM_FIELD_MAPPINGS["MARITIME"].
    """
    mapping = generate_domain_mapping(schema, "maritimeMetadata")
    existing = DOMAIN_ISM_FIELD_MAPPINGS["MARITIME"]

    for key, path in existing.items():
        assert key in mapping, f"Missing maritime field '{key}'."
        assert mapping[key] == path, (
            f"Path mismatch for '{key}': "
            f"generated '{mapping[key]}', expected '{path}'"
        )


def test_generate_domain_mapping_invalid_key_raises(schema):
    with pytest.raises(ValueError, match="not found"):
        generate_domain_mapping(schema, "nonexistentMetadata")


def test_generate_all_domain_mappings_finds_maritime(schema):
    """Should discover maritimeMetadata as a domain metadata block."""
    all_domains = generate_all_domain_mappings(schema)
    assert "maritimeMetadata" in all_domains
    assert "sconum" in all_domains["maritimeMetadata"]


def test_generate_all_domain_mappings_skips_empty_domains(schema):
    """Air and land metadata blocks have no fields defined yet."""
    all_domains = generate_all_domain_mappings(schema)
    # airMetadata and landMetadata have empty properties, so they
    # should not appear (only domains with actual fields are included).
    assert "airMetadata" not in all_domains
    assert "landMetadata" not in all_domains


# ── Diff utility ──────────────────────────────────────────────────────────

def test_diff_no_changes():
    existing = {"a": "path.a", "b": "path.b"}
    generated = {"a": "path.a", "b": "path.b"}
    added, removed, changed = diff_mappings(generated, existing)

    assert added == {}
    assert removed == {}
    assert changed == {}


def test_diff_detects_added():
    existing = {"a": "path.a"}
    generated = {"a": "path.a", "b": "path.b"}
    added, removed, changed = diff_mappings(generated, existing)

    assert "b" in added
    assert removed == {}
    assert changed == {}


def test_diff_detects_removed():
    existing = {"a": "path.a", "b": "path.b"}
    generated = {"a": "path.a"}
    added, removed, changed = diff_mappings(generated, existing)

    assert added == {}
    assert "b" in removed
    assert changed == {}


def test_diff_detects_changed_path():
    existing = {"a": "old.path"}
    generated = {"a": "new.path"}
    added, removed, changed = diff_mappings(generated, existing)

    assert added == {}
    assert removed == {}
    assert "a" in changed
    assert "old.path" in changed["a"]
    assert "new.path" in changed["a"]


# ── Python output formatting ─────────────────────────────────────────────

def test_format_mapping_as_python():
    mapping = {"beta": "path.beta", "alpha": "path.alpha"}
    output = format_mapping_as_python(mapping, "MY_MAPPING")

    assert "MY_MAPPING: dict[str, str] = {" in output
    assert '"alpha": "path.alpha",' in output
    assert '"beta": "path.beta",' in output
    assert output.endswith("}")


def test_format_empty_mapping():
    output = format_mapping_as_python({}, "EMPTY")
    assert "EMPTY: dict[str, str] = {" in output
    assert output.strip().endswith("}")


# ── Integration: generated matches hand-written ───────────────────────────

def test_full_round_trip_no_drift(schema):
    """
    The generated mappings should produce zero drift when compared
    against the hand-written constants. This proves the schema and
    the constants are in sync.
    """
    ism, scalar, epoch = generate_shared_mappings(schema)

    # ISM fields (including x-flatten-derived equipment fields).
    added, removed, changed = diff_mappings(ism, SHARED_ISM_FIELD_MAPPING)
    assert removed == {}, (
        f"Constants have ISM fields not found in schema: {removed}"
    )
    assert changed == {}, (
        f"Path mismatches between schema and constants: {changed}"
    )

    # Scalar fields.
    added, removed, changed = diff_mappings(scalar, SHARED_SCALAR_FIELD_MAPPING)
    assert removed == {}, f"Constants have scalar fields not in schema: {removed}"
    assert changed == {}, f"Scalar path mismatches: {changed}"

    # Epoch fields.
    added, removed, changed = diff_mappings(epoch, SHARED_EPOCH_FIELD_MAPPING)
    assert removed == {}, f"Constants have epoch fields not in schema: {removed}"
    assert changed == {}, f"Epoch path mismatches: {changed}"


def test_full_round_trip_maritime_no_drift(schema):
    """Maritime domain mapping should match between schema and constants."""
    generated = generate_domain_mapping(schema, "maritimeMetadata")
    existing = DOMAIN_ISM_FIELD_MAPPINGS["MARITIME"]

    added, removed, changed = diff_mappings(generated, existing)
    assert removed == {}, f"Constants have maritime fields not in schema: {removed}"
    assert changed == {}, f"Maritime path mismatches: {changed}"
