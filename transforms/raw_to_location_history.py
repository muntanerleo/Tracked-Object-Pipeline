"""
Transform: raw_objects → location_history

Reads raw JSON files and explodes the location array from each object
into one row per observation. This dataset feeds the geotemporal series
sync for Gaia temporal replay.

Transaction type: SNAPSHOT.

When the location cardinality alert fires (objects with >1 location entry
become common), consider migrating this to an incremental transform with
deduplication on (object_id, location_id).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

import pandas as pd

from transforms.api import transform, Input, Output

from libraries.flatten import explode_locations

logger = logging.getLogger(__name__)


RAW_DATASET = "/datasets/tracked_objects/raw_objects"
LOCATION_HISTORY_DATASET = "/datasets/tracked_objects/location_history"


@transform.using(
    raw=Input(RAW_DATASET),
    location_history=Output(LOCATION_HISTORY_DATASET),
)
def compute(raw, location_history):
    """
    Read every JSON file in the raw dataset, explode the location array
    into individual observations, and write the location history dataset.
    """
    ingestion_ts = datetime.now(timezone.utc).isoformat()
    rows, errors = _process_location_files(raw, ingestion_ts)

    if errors:
        logger.warning(
            "Skipped %d files during location explosion. First: %s",
            len(errors), errors[0],
        )

    df = pd.DataFrame(rows) if rows else pd.DataFrame()
    location_history.write_table(df)


def _process_location_files(
    raw_input,
    ingestion_timestamp: str,
) -> tuple[list[dict], list[str]]:
    """
    Iterate raw JSON files and explode each object's location array.

    Objects with empty location arrays produce zero rows — this is expected
    and not treated as an error.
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

            location_rows = explode_locations(data, ingestion_timestamp)
            rows.extend(location_rows)

        except json.JSONDecodeError as e:
            errors.append(f"Invalid JSON in {path}: {e}")
        except Exception as e:
            errors.append(f"Failed to process {path}: {e}")

    logger.info(
        "Produced %d location history rows from raw files.", len(rows),
    )
    return rows, errors
