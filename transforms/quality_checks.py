"""
Transform: unified_objects + raw_objects → data_quality_results + dataset_health_metrics

Runs all three tiers of data quality checks:
  - Tier 1: Object-level checks on each row of the unified dataset.
  - Tier 2: Dataset-level aggregate metrics on the unified dataset.
  - Tier 3: Pipeline-level observability (ingestion manifest built by
            the raw transforms; delivery gap detection runs here).

Outputs two datasets:
  - data_quality_results: Append-only, one row per check per object per build.
  - dataset_health_metrics: One row per metric per build.

Transaction type: SNAPSHOT for both outputs.

NOTE: In a production deployment, you may want to split Tier 1 and Tier 2
into separate transforms if the object-level results dataset grows large.
This keeps them together for simplicity during initial rollout.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

import pandas as pd

from transforms.api import transform, Input, Output

from libraries.flatten import flatten_to_unified
from libraries.quality import (
    run_object_checks,
    run_dataset_checks,
)

logger = logging.getLogger(__name__)


RAW_DATASET = "/datasets/tracked_objects/raw_objects"
UNIFIED_DATASET = "/datasets/tracked_objects/unified_objects"
QUALITY_RESULTS_DATASET = "/datasets/tracked_objects/data_quality_results"
HEALTH_METRICS_DATASET = "/datasets/tracked_objects/dataset_health_metrics"


@transform.using(
    raw=Input(RAW_DATASET),
    unified=Input(UNIFIED_DATASET),
    quality_results=Output(QUALITY_RESULTS_DATASET),
    health_metrics=Output(HEALTH_METRICS_DATASET),
)
def compute(raw, unified, quality_results, health_metrics):
    """
    Run Tier 1 and Tier 2 quality checks against the unified dataset,
    using the raw dataset for schema drift and location cardinality checks.
    Write results to both quality output datasets.
    """
    build_ts = datetime.now(timezone.utc).isoformat()

    # Load the unified dataset produced by raw_to_unified.
    unified_df = unified.pandas()

    # Load raw JSON objects for Tier 2 checks that need pre-flattened data.
    raw_objects = _load_raw_objects(raw)

    # ── Tier 1: Object-level checks ──
    all_check_results: list[dict] = []
    for _, row in unified_df.iterrows():
        row_dict = row.to_dict()
        results = run_object_checks(row_dict, build_ts)
        all_check_results.extend(results)

    quality_df = pd.DataFrame(all_check_results) if all_check_results else pd.DataFrame()
    quality_results.write_table(quality_df)

    logger.info(
        "Tier 1: Produced %d check results for %d objects.",
        len(all_check_results), len(unified_df),
    )

    # ── Tier 2: Dataset-level checks ──
    metrics = run_dataset_checks(
        df=unified_df,
        raw_objects=raw_objects,
        dataset_name="unified_objects",
        build_timestamp=build_ts,
        previous_row_count=None,  # TODO: read from prior build's metrics.
    )

    metrics_df = pd.DataFrame(metrics) if metrics else pd.DataFrame()
    health_metrics.write_table(metrics_df)

    logger.info("Tier 2: Produced %d dataset-level metrics.", len(metrics))


def _load_raw_objects(raw_input) -> list[dict]:
    """
    Load and parse all JSON files from the raw dataset.

    Returns a list of parsed dictionaries. Files that fail to parse are
    skipped with a warning — quality checks should still run on the
    objects that did parse.
    """
    objects: list[dict] = []
    fs = raw_input.filesystem()

    for file_status in fs.ls():
        if not file_status.path.endswith(".json"):
            continue
        try:
            with fs.open(file_status.path, "r") as fh:
                objects.append(json.load(fh))
        except Exception as e:
            logger.warning("Could not parse %s for quality checks: %s",
                           file_status.path, e)

    return objects
