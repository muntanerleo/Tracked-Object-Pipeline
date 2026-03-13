# Tracked Object Ingestion Pipeline

Flattens multi-domain tracked object JSON files into Ontology-ready datasets
for Palantir Foundry, with geotemporal history and data quality tracking.

## Architecture

```
S3 → raw_objects → unified_objects      (shared fields, flat schema)
                 → maritime_objects     (shared + maritime metadata)
                 → air_objects          (shared + air metadata)
                 → land_objects         (shared + land metadata)
                 → location_history     (exploded location observations)
                 → data_quality_results (object + dataset + pipeline health)
```

## Project Structure

```
tracked_object_pipeline/
├── config/
│   └── tracked_object_schema.json  # JSON Schema (Draft 2020-12) for validation
├── libraries/
│   ├── constants.py           # Field mappings, enumerations, thresholds
│   ├── flatten.py             # ISM-aware extraction, location resolution
│   ├── domain_extractors.py   # Per-domain field mappings and extraction
│   ├── quality.py             # Three-tier data quality check functions
│   ├── schema_validation.py   # JSON Schema validation gate
│   └── mapping_generator.py   # Auto-generate field mappings from schema
├── transforms/
│   ├── raw_to_unified.py      # raw_objects → unified_objects
│   ├── raw_to_maritime.py     # raw_objects → maritime_objects (MARITIME only)
│   ├── raw_to_location_history.py  # raw_objects → location_history (exploded)
│   └── quality_checks.py      # unified + raw → quality results + metrics
├── tests/
│   ├── fixtures.py            # Sample JSON objects for testing
│   ├── test_flatten.py        # Tests for core flattening logic
│   ├── test_domain_extractors.py  # Tests for domain-specific extraction
│   ├── test_quality.py        # Tests for all three quality tiers
│   ├── test_schema_validation.py  # Tests for JSON Schema validation
│   └── test_mapping_generator.py  # Tests for mapping auto-generation
└── config/                    # Quality thresholds, schedule configs
```

## Adding a New Domain

1. Add the domain's ISM field mapping to `DOMAIN_ISM_FIELD_MAPPINGS` in `constants.py`.
2. Add the domain key to `ALLOWED_DOMAINS` in `constants.py`.
3. Register a convenience function in `DOMAIN_EXTRACTOR_REGISTRY` in `domain_extractors.py`.
4. Create a thin transform in `transforms/raw_to_{domain}.py`.
5. Write tests against a new fixture in `tests/fixtures.py`.

No new extraction logic is required — the machinery is already built.

## Adding a New Field

1. Add the field path to the appropriate mapping in `constants.py`
   (either `SHARED_ISM_FIELD_MAPPING` or a domain-specific mapping).
2. The extraction engine automatically produces both value and classification columns.
3. Update tests to assert the new field is extracted correctly.

## Running Tests

```bash
cd tracked_object_pipeline
python -m pytest tests/ -v
```

## Foundry Transforms

The `transforms/` directory contains Foundry Python transform definitions using
the lightweight `@transform.using` API. Each transform is thin — it declares
inputs/outputs, iterates raw JSON files, calls library functions, and writes
the result as a pandas DataFrame.

Before deploying, update the dataset path constants at the top of each transform
file to match your Foundry environment (e.g., `/datasets/tracked_objects/raw_objects`).

**Build DAG:**
```
raw_objects → raw_to_unified.py      → unified_objects
raw_objects → raw_to_maritime.py     → maritime_objects
raw_objects → raw_to_location_history.py → location_history
unified_objects + raw_objects → quality_checks.py → data_quality_results
                                                  → dataset_health_metrics
```

Wave 1 (parallel): raw_to_unified, raw_to_maritime, raw_to_location_history
Wave 2 (after Wave 1): quality_checks

## Data Quality

The quality module (`libraries/quality.py`) implements three tiers:

**Tier 1 — Object-Level:** Per-row checks for completeness (required fields non-null),
validity (values within allowed enumerations and ranges), freshness (staleness window),
and classification consistency (field-level vs. overall).

**Tier 2 — Dataset-Level:** Aggregate metrics per build including null rates per column,
row count deltas, domain distribution shifts, location array cardinality alerts, and
schema drift detection.

**Tier 3 — Pipeline-Level:** Ingestion manifest tracking (file arrival times, sizes,
processing status) and delivery gap detection against expected cadence.

All checks are pure functions — they take data in and return result dicts out.
Thresholds and allowed values are configured in `constants.py`.

## Design Document

See `2026-03-10-tracked-object-pipeline-design.docx` for the full architecture,
schema definitions, flattening strategy, Ontology modeling, and data quality framework.

## Schema Validation

The `libraries/schema_validation.py` module validates parsed JSON objects against
`config/tracked_object_schema.json` (Draft 2020-12) before flattening. It collects
all validation errors rather than stopping at the first, so you get a complete
picture of what's wrong with each file. Invalid objects can be routed to a
quarantine dataset with the specific errors attached.

The schema validates structure and types (required fields, ISM envelope shape,
lat/lon ranges, classification enums). The field mappings in `constants.py`
drive extraction. These are complementary: the schema answers "is this data
shaped correctly?" while the mappings answer "which fields do I extract?"

## Mapping Generator

The `libraries/mapping_generator.py` utility walks the JSON Schema and
auto-generates the field mapping dictionaries that `constants.py` would normally
contain. This is a development-time tool, not a runtime dependency:

```bash
# Generate and review mappings from the schema
python -c "
from libraries.schema_validation import load_schema
from libraries.mapping_generator import generate_shared_mappings, generate_all_domain_mappings, format_mapping_as_python

schema = load_schema('config/tracked_object_schema.json')
ism, scalar, epoch = generate_shared_mappings(schema)
domains = generate_all_domain_mappings(schema)

print(format_mapping_as_python(ism, 'SHARED_ISM_FIELD_MAPPING'))
print()
print(format_mapping_as_python(scalar, 'SHARED_SCALAR_FIELD_MAPPING'))
print()
print(format_mapping_as_python(epoch, 'SHARED_EPOCH_FIELD_MAPPING'))
for key, mapping in domains.items():
    print()
    print(format_mapping_as_python(mapping, f'DOMAIN_{key.upper()}'))
"
```

Fields inside arrays (like `equipment`) are handled via `x-flatten` annotations
in the JSON Schema. The generator reads these annotations and produces
array-index paths (e.g., `equipment.0.condition`) automatically. Arrays
without `x-flatten` (like `location`) are skipped — they have dedicated
extraction logic.

Use `diff_mappings(generated, existing)` to compare generated output against
current constants and surface added, removed, or changed fields.