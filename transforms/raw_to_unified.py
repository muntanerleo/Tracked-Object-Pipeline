"""
Transform: raw_objects → unified_objects

Reads raw JSON files from the ingestion dataset, extracts shared fields
common to all domains, resolves the latest location, and writes a flat
tabular dataset. This is the source of truth for all tracked objects.

Transaction type: SNAPSHOT (replaces full dataset on each build).

NOTE: Dataset paths below are placeholders. Replace with your actual
Foundry dataset RIDs or paths before deploying.
"""
from __future__ import annotations

import json
import logging

import pandas as pd

from transforms.api import transform, Input, Output

from libraries.flatten import flatten_to_unified

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Foundry dataset paths — update these for your environment.
# ---------------------------------------------------------------------------
RAW_DATASET = "/datasets/tracked_objects/raw_objects"
UNIFIED_DATASET = "/datasets/tracked_objects/unified_objects"


@transform.using(
    raw=Input(RAW_DATASET),
    unified=Output(UNIFIED_DATASET),
)
def compute(raw, unified):
    """
    Read every JSON file in the raw dataset, flatten shared fields into
    a single row per object, and write the unified dataset.

    The raw dataset is expected to contain one JSON file per tracked object,
    delivered from S3. Each file is parsed independently. Files that fail
    to parse are logged and skipped — they do not halt the build.
    """
    rows, errors = _process_raw_files(raw)

    if errors:
        logger.warning(
            "Skipped %d files due to parse/flatten errors. "
            "First error: %s", len(errors), errors[0]
        )

    df = pd.DataFrame(rows) if rows else pd.DataFrame()
    unified.write_table(df)


def _process_raw_files(raw_input) -> tuple[list[dict], list[str]]:
    """
    Iterate raw JSON files and flatten each into a unified row.

    Separates successes from failures so one bad file does not block the
    entire build. Returns a tuple of (successful_rows, error_messages).
    """
    rows: list[dict] = []
    errors: list[str] = []
    fs = raw_input.filesystem()

    for file_status in fs.ls():
        path = file_status.path

        # Skip non-JSON files (e.g., _SUCCESS markers, .crc files).
        if not path.endswith(".json"):
            continue

        try:
            with fs.open(path, "r") as fh:
                data = json.load(fh)

            row = flatten_to_unified(data)
            rows.append(row)

        except json.JSONDecodeError as e:
            errors.append(f"Invalid JSON in {path}: {e}")
        except Exception as e:
            errors.append(f"Failed to process {path}: {e}")

    logger.info(
        "Processed %d objects successfully from %d total files.",
        len(rows), len(rows) + len(errors),
    )

    return rows, errors
