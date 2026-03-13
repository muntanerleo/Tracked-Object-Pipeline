"""
Declarative configuration for the tracked object ingestion pipeline.

Contains field mappings, allowed enumerations, and quality thresholds.
All pipeline behavior derives from these definitions. To add a new field
or domain, update the appropriate mapping here — no new extraction code
is required.
"""
from __future__ import annotations


# ---------------------------------------------------------------------------
# ISM-wrapped field mappings
#
# Each entry maps an output column name to a dot-delimited path into the
# parsed JSON dict. The extraction engine reads each path, pulls the
# "value" key for the data column and "ism.classification" for the
# companion classification column.
#
# Format: {"output_column_name": "dot.delimited.json.path"}
# The extractor automatically produces two columns per entry:
#   - output_column_name          → field["value"]
#   - output_column_name_classification → field["ism"]["classification"]
# ---------------------------------------------------------------------------

SHARED_ISM_FIELD_MAPPING: dict[str, str] = {
    "affiliation": "ontology.affiliation",
    "nationality": "ontology.nationality",
    "allegiance": "ontology.allegiance",
    "echelon": "ontology.echelon",
    "coi": "ontology.coi",
    "domain": "ontology.domain",
    "enterprise_object_id": "enterpriseObjectId",
    "equipment_condition": "equipment.0.condition",
}

# Top-level scalar fields that are NOT ISM-wrapped.
# Format: {"output_column_name": "dot.delimited.json.path"}
SHARED_SCALAR_FIELD_MAPPING: dict[str, str] = {
    "id": "id",
    "name": "name",
    "source_id": "sourceId",
    "version": "version",
}

# Epoch fields that need conversion to timestamps.
# Format: {"output_column_name": "dot.delimited.json.path"}
SHARED_EPOCH_FIELD_MAPPING: dict[str, str] = {
    "created_date": "createdDate",
    "last_updated_date": "lastUpdatedDate",
}

# Overall classification lives at a unique path — not ISM-wrapped in the
# standard way, so we handle it as a direct scalar extraction.
OVERALL_CLASSIFICATION_PATH: str = "overallClassification.classification"


# ---------------------------------------------------------------------------
# Domain-specific ISM field mappings
#
# Each domain key maps to its metadata block prefix and the field mapping
# within that block. The extraction engine prepends the prefix automatically.
# ---------------------------------------------------------------------------

DOMAIN_ISM_FIELD_MAPPINGS: dict[str, dict[str, str]] = {
    "MARITIME": {
        "sconum": "maritimeMetadata.sconum",
        "imo": "maritimeMetadata.imo",
        "mmsi": "maritimeMetadata.mmsi",
        "hull_number": "maritimeMetadata.hullNumber",
        "pennant_number": "maritimeMetadata.pennantNumber",
        "ship_class": "maritimeMetadata.shipClass",
        "ship_name": "maritimeMetadata.shipName",
    },
    # Add new domains here as they become available:
    # "AIR": {
    #     "tail_number": "airMetadata.tailNumber",
    #     "airframe_type": "airMetadata.airframeType",
    #     ...
    # },
    # "LAND": {
    #     "unit_designation": "landMetadata.unitDesignation",
    #     ...
    # },
}


# ---------------------------------------------------------------------------
# Allowed enumerations for data quality validation
# ---------------------------------------------------------------------------

ALLOWED_DOMAINS: frozenset[str] = frozenset({
    "MARITIME",
    "AIR",
    "LAND",
    "SPACE",
    "SUBSURFACE",
})

ALLOWED_AFFILIATIONS: frozenset[str] = frozenset({
    "F",   # Friendly
    "H",   # Hostile
    "N",   # Neutral
    "U",   # Unknown
    "P",   # Pending
    "S",   # Suspect
    "J",   # Joker
    "K",   # Faker
    "A",   # Assumed Friend
})

ALLOWED_CLASSIFICATIONS: frozenset[str] = frozenset({
    "U",   # Unclassified
    "C",   # Confidential
    "S",   # Secret
    "TS",  # Top Secret
})

LATITUDE_RANGE: tuple[float, float] = (-90.0, 90.0)
LONGITUDE_RANGE: tuple[float, float] = (-180.0, 180.0)


# ---------------------------------------------------------------------------
# Quality thresholds
# ---------------------------------------------------------------------------

# Maximum hours since last_updated_date before an object is flagged stale.
FRESHNESS_THRESHOLD_HOURS: int = 72

# If this percentage of objects have location array cardinality > 1,
# raise an alert to review the snapshot vs. incremental strategy.
LOCATION_CARDINALITY_ALERT_THRESHOLD: float = 0.0

# Same threshold applied to equipment array cardinality.
EQUIPMENT_CARDINALITY_ALERT_THRESHOLD: float = 0.0