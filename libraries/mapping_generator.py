"""
Generate field mapping dictionaries from a JSON Schema.

Walks the tracked object JSON Schema, identifies ISM-wrapped fields
(objects with "value" + "ism" properties), scalar fields, and epoch
fields, then produces the mapping dictionaries that constants.py
would normally contain.

This is a development-time utility, not a runtime dependency. The
workflow is:
  1. Run the generator against the schema.
  2. Review the output mappings.
  3. Copy them into constants.py (or diff against existing mappings
     to see what changed).

The generator does not auto-update constants.py — you always review
and commit the result. This keeps the extraction config under version
control with an explicit human approval step.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Schema introspection helpers
# ---------------------------------------------------------------------------

def _resolve_ref(ref: str, schema: dict[str, Any]) -> dict[str, Any]:
    """
    Resolve a $ref pointer within the schema's $defs.

    Handles only local refs in the form "#/$defs/typeName".
    Returns the referenced sub-schema, or an empty dict if unresolvable.
    """
    if not ref.startswith("#/$defs/"):
        return {}

    type_name = ref.split("/")[-1]
    return schema.get("$defs", {}).get(type_name, {})


def _is_ism_wrapped(sub_schema: dict[str, Any], schema: dict[str, Any]) -> bool:
    """
    Determine whether a sub-schema describes an ISM-wrapped field.

    An ISM-wrapped field is an object with required ["value", "ism"]
    properties. We check both direct definitions and $ref pointers.
    """
    resolved = sub_schema
    if "$ref" in sub_schema:
        resolved = _resolve_ref(sub_schema["$ref"], schema)

    if resolved.get("type") != "object":
        return False

    required = set(resolved.get("required", []))
    props = set(resolved.get("properties", {}).keys())

    return {"value", "ism"}.issubset(required) or {"value", "ism"}.issubset(props)


def _is_epoch_field(field_name: str, sub_schema: dict[str, Any]) -> bool:
    """
    Heuristic: detect epoch-seconds fields by name and type.

    Epoch fields are integers with names ending in "Date" or "Time"
    (e.g., createdDate, lastUpdatedDate).
    """
    resolved_type = sub_schema.get("type")
    return resolved_type == "integer" and (
        field_name.endswith("Date") or field_name.endswith("Time")
    )


def _camel_to_snake(name: str) -> str:
    """
    Convert a camelCase string to snake_case.

    Handles sequences of uppercase letters (e.g., "IMO" → "imo",
    "hullNumber" → "hull_number", "sourceId" → "source_id").
    """
    s1 = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name)
    s2 = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1)
    return s2.lower()


# ---------------------------------------------------------------------------
# Mapping generators
# ---------------------------------------------------------------------------

def generate_shared_mappings(
    schema: dict[str, Any],
) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """
    Walk the schema's top-level properties and produce shared field mappings.

    Categorizes each top-level field into one of three mapping types:
      - ISM-wrapped fields → SHARED_ISM_FIELD_MAPPING
      - Epoch integer fields → SHARED_EPOCH_FIELD_MAPPING
      - Simple scalar fields → SHARED_SCALAR_FIELD_MAPPING

    For arrays annotated with x-flatten, walks into the item schema and
    generates ISM field mappings using array-index path navigation
    (e.g., "equipment.0.condition"). This eliminates the need for manual
    mapping of array fields.

    Fields that are complex objects without x-flatten (like location,
    overallClassification) or domain metadata blocks are skipped — they
    require dedicated extraction logic.

    Args:
        schema: The full tracked object JSON Schema.

    Returns:
        A tuple of (ism_mapping, scalar_mapping, epoch_mapping).
    """
    properties = schema.get("properties", {})
    defs = schema.get("$defs", {})

    # Fields to skip — they have dedicated extraction logic.
    skip_fields = {
        "location",
        "overallClassification",
        "ontology",
    }

    # Domain metadata blocks are identified by their $ref pointing to
    # a *MetadataBlock $def.
    domain_block_defs = {
        name for name in defs
        if name.endswith("MetadataBlock")
    }

    ism_mapping: dict[str, str] = {}
    scalar_mapping: dict[str, str] = {}
    epoch_mapping: dict[str, str] = {}

    for field_name, field_schema in properties.items():
        if field_name in skip_fields:
            continue

        # Skip domain metadata blocks (handled by generate_domain_mappings).
        if "$ref" in field_schema:
            ref_name = field_schema["$ref"].split("/")[-1]
            if ref_name in domain_block_defs:
                continue

        # Handle arrays with x-flatten annotation.
        if field_schema.get("type") == "array" and "x-flatten" in field_schema:
            array_mappings = _generate_array_flatten_mappings(
                field_name, field_schema, schema
            )
            ism_mapping.update(array_mappings)
            continue

        # Skip unannotated arrays (like location — handled by dedicated logic).
        if field_schema.get("type") == "array":
            continue

        output_name = _camel_to_snake(field_name)

        if _is_ism_wrapped(field_schema, schema):
            ism_mapping[output_name] = field_name
        elif _is_epoch_field(field_name, field_schema):
            epoch_mapping[output_name] = field_name
        elif field_schema.get("type") in ("string", "integer", "number", "boolean"):
            scalar_mapping[output_name] = field_name

    # Also walk into ontology.properties for the nested ISM fields.
    ontology_schema = properties.get("ontology", {})
    ontology_props = ontology_schema.get("properties", {})
    for field_name, field_schema in ontology_props.items():
        output_name = _camel_to_snake(field_name)
        if _is_ism_wrapped(field_schema, schema):
            ism_mapping[output_name] = f"ontology.{field_name}"

    return ism_mapping, scalar_mapping, epoch_mapping


def _generate_array_flatten_mappings(
    field_name: str,
    field_schema: dict[str, Any],
    schema: dict[str, Any],
) -> dict[str, str]:
    """
    Generate ISM field mappings for an array annotated with x-flatten.

    Reads the x-flatten annotation to determine the flattening strategy
    and prefix, then walks the array's item schema to find all
    ISM-wrapped properties and produce mappings with array-index paths.

    Currently supports:
      - strategy "first": extracts from index 0.

    Args:
        field_name: The top-level property name (e.g., "equipment").
        field_schema: The array's schema definition (must contain x-flatten).
        schema: The full tracked object schema (for $ref resolution).

    Returns:
        A dictionary of ISM field mappings with array-index paths
        (e.g., {"equipment_condition": "equipment.0.condition"}).
    """
    flatten_config = field_schema.get("x-flatten", {})
    strategy = flatten_config.get("strategy", "first")
    prefix = flatten_config.get("prefix", _camel_to_snake(field_name))

    if strategy != "first":
        # Only "first" (index 0) is supported for now.
        # Future strategies: "latest" (sort by timestamp), "all" (explode).
        return {}

    # Resolve the items schema (may be a $ref).
    items_schema = field_schema.get("items", {})
    if "$ref" in items_schema:
        items_schema = _resolve_ref(items_schema["$ref"], schema)

    items_props = items_schema.get("properties", {})
    mappings: dict[str, str] = {}

    for prop_name, prop_schema in items_props.items():
        if _is_ism_wrapped(prop_schema, schema):
            output_name = f"{prefix}_{_camel_to_snake(prop_name)}"
            mappings[output_name] = f"{field_name}.0.{prop_name}"

    return mappings


def generate_domain_mapping(
    schema: dict[str, Any],
    domain_metadata_key: str,
) -> dict[str, str]:
    """
    Walk a domain metadata block and produce its ISM field mapping.

    Resolves the $ref for the metadata block (e.g., maritimeMetadataBlock)
    and produces an entry for each ISM-wrapped property within it.

    Args:
        schema: The full tracked object JSON Schema.
        domain_metadata_key: The top-level property name for the domain
                             metadata block (e.g., "maritimeMetadata").

    Returns:
        A dictionary mapping output column names to dot-delimited JSON paths
        (e.g., {"sconum": "maritimeMetadata.sconum"}).

    Raises:
        ValueError: If the domain metadata key is not found in the schema
                    or does not reference a valid metadata block.
    """
    properties = schema.get("properties", {})
    field_schema = properties.get(domain_metadata_key)

    if field_schema is None:
        raise ValueError(
            f"Domain metadata key '{domain_metadata_key}' not found in "
            f"schema properties. Available: {sorted(properties.keys())}"
        )

    # Resolve the $ref to get the metadata block definition.
    if "$ref" in field_schema:
        block_schema = _resolve_ref(field_schema["$ref"], schema)
    else:
        block_schema = field_schema

    block_props = block_schema.get("properties", {})
    mapping: dict[str, str] = {}

    for field_name, prop_schema in block_props.items():
        if _is_ism_wrapped(prop_schema, schema):
            output_name = _camel_to_snake(field_name)
            mapping[output_name] = f"{domain_metadata_key}.{field_name}"

    return mapping


def generate_all_domain_mappings(
    schema: dict[str, Any],
) -> dict[str, dict[str, str]]:
    """
    Discover all domain metadata blocks and generate their mappings.

    Scans the schema's top-level properties for fields that reference
    a *MetadataBlock $def, then generates the ISM field mapping for each.

    Args:
        schema: The full tracked object JSON Schema.

    Returns:
        A dictionary mapping domain metadata keys to their ISM field mappings.
        Example: {"maritimeMetadata": {"sconum": "maritimeMetadata.sconum", ...}}
    """
    properties = schema.get("properties", {})
    defs = schema.get("$defs", {})
    domain_block_defs = {
        name for name in defs if name.endswith("MetadataBlock")
    }

    result: dict[str, dict[str, str]] = {}

    for field_name, field_schema in properties.items():
        if "$ref" not in field_schema:
            continue
        ref_name = field_schema["$ref"].split("/")[-1]
        if ref_name in domain_block_defs:
            mapping = generate_domain_mapping(schema, field_name)
            if mapping:  # Only include domains that have fields defined.
                result[field_name] = mapping

    return result


# ---------------------------------------------------------------------------
# Diff utility: compare generated mappings against existing constants
# ---------------------------------------------------------------------------

def diff_mappings(
    generated: dict[str, str],
    existing: dict[str, str],
) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """
    Compare a generated mapping against an existing one.

    Returns three dicts:
      - added: entries in generated but not in existing (new fields).
      - removed: entries in existing but not in generated (deprecated fields).
      - changed: entries present in both but with different JSON paths.

    Args:
        generated: The mapping produced by the generator.
        existing: The mapping currently in constants.py.

    Returns:
        A tuple of (added, removed, changed) dictionaries.
    """
    gen_keys = set(generated.keys())
    ext_keys = set(existing.keys())

    added = {k: generated[k] for k in gen_keys - ext_keys}
    removed = {k: existing[k] for k in ext_keys - gen_keys}
    changed = {
        k: f"{existing[k]} -> {generated[k]}"
        for k in gen_keys & ext_keys
        if generated[k] != existing[k]
    }

    return added, removed, changed


# ---------------------------------------------------------------------------
# CLI-friendly output
# ---------------------------------------------------------------------------

def format_mapping_as_python(
    mapping: dict[str, str],
    variable_name: str,
    indent: int = 4,
) -> str:
    """
    Format a field mapping dictionary as a Python source string.

    Produces copy-pasteable output for constants.py.

    Args:
        mapping: The field mapping dictionary.
        variable_name: The Python variable name (e.g., "SHARED_ISM_FIELD_MAPPING").
        indent: Number of spaces per indentation level.

    Returns:
        A formatted Python string defining the dictionary.
    """
    pad = " " * indent
    lines = [f"{variable_name}: dict[str, str] = {{"]
    for key, value in sorted(mapping.items()):
        lines.append(f'{pad}"{key}": "{value}",')
    lines.append("}")
    return "\n".join(lines)
