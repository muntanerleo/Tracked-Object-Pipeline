"""
Transform: raw_objects → maritime_objects

Reads raw JSON files, filters to maritime-domain objects, and flattens
both shared and maritime-specific fields into a single flat dataset.
This dataset backs the MaritimeVessel object type in the Ontology.

Transaction type: SNAPSHOT.
"""
from __future__ import annotations

import json
import logging

import pandas as pd

from transforms.api import transform, Input, Output

from libraries.domain_extractors import flatten_maritime

logger = logging.getLogger(__name__)


RAW_DATASET = "/datasets/tracked_objects/raw_objects"
MARITIME_DATASET = "/datasets/tracked_objects/maritime_objects"


@transform.using(
    raw=Input(RAW_DATASET),
    maritime=Output(MARITIME_DATASET),
)
def compute(raw, maritime):
    """
    Read every JSON file in the raw dataset, keep only maritime objects,
    flatten shared + maritime-specific fields, and write the output.
    """
    rows, errors = _process_maritime_files(raw)

    if errors:
        logger.warning(
            "Skipped %d maritime files due to errors. First: %s",
            len(errors), errors[0],
        )

    df = pd.DataFrame(rows) if rows else pd.DataFrame()
    maritime.write_table(df)


def _process_maritime_files(raw_input) -> tuple[list[dict], list[str]]:
    """
    Iterate raw JSON files, filter to MARITIME domain, and flatten each
    into a complete maritime row.
    """
    rows: list[dict] = []
    errors: list[str] = []
    fs = raw_input.filesystem()

    for file_status in fs.ls():
        path = file_status.path
        if not path.endswith(".json"):
            continue

        try:
            with fs.open(path, "r") as fh:
                data = json.load(fh)

            # Route by domain — skip non-maritime objects.
            domain = _extract_domain(data)
            if domain != "MARITIME":
                continue

            row = flatten_maritime(data)
            rows.append(row)

        except json.JSONDecodeError as e:
            errors.append(f"Invalid JSON in {path}: {e}")
        except Exception as e:
            errors.append(f"Failed to process {path}: {e}")

    logger.info("Processed %d maritime objects.", len(rows))
    return rows, errors


def _extract_domain(data: dict) -> str | None:
    """
    Pull the domain value from the ontology block without full flattening.

    This is a lightweight check used for routing before we commit to the
    full flatten_maritime call.
    """
    ontology = data.get("ontology", {})
    domain_field = ontology.get("domain", {})
    return domain_field.get("value")
