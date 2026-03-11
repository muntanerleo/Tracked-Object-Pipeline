"""
Tests for domain-specific extraction (libraries/domain_extractors.py).
"""
from __future__ import annotations

import sys
import os
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from libraries.domain_extractors import flatten_to_domain, flatten_maritime
from tests.fixtures import (
    make_maritime_object,
    make_mixed_classification_object,
)


# ── flatten_maritime ──────────────────────────────────────────────────────

def test_flatten_maritime_contains_shared_and_domain_fields():
    data = make_maritime_object()
    row = flatten_maritime(data)

    # Shared fields are present.
    assert row["id"] == "59a4e7ed-778c-4b5f-824b-521fca1b9ba7"
    assert row["domain"] == "MARITIME"
    assert row["geopoint"] == "33.78,-120.76"

    # Maritime-specific fields are present.
    assert row["sconum"] == "SS-87654321"
    assert row["sconum_classification"] == "U"
    assert row["imo"] == "IMO 9876543"
    assert row["mmsi"] == "366876543"
    assert row["hull_number"] == "DDG-105"
    assert row["hull_number_classification"] == "U"
    assert row["pennant_number"] == "D47"
    assert row["ship_class"] == "Surface Vessel"
    assert row["ship_name"] == "USS Chin Chong"


def test_flatten_maritime_mixed_classification():
    data = make_mixed_classification_object()
    row = flatten_maritime(data)

    # Domain-specific fields carry their own classification.
    assert row["sconum"] == "SS-SECRET"
    assert row["sconum_classification"] == "S"
    assert row["imo_classification"] == "U"
    assert row["hull_number_classification"] == "S"
    assert row["ship_name_classification"] == "S"


# ── flatten_to_domain ─────────────────────────────────────────────────────

def test_flatten_to_domain_unknown_domain_raises():
    data = make_maritime_object()
    with pytest.raises(ValueError, match="No ISM field mapping"):
        flatten_to_domain(data, "UNKNOWN_DOMAIN")


def test_flatten_to_domain_maritime_matches_convenience_function():
    """flatten_to_domain("MARITIME") and flatten_maritime should give same result."""
    data = make_maritime_object()
    via_generic = flatten_to_domain(data, "MARITIME")
    via_convenience = flatten_maritime(data)
    assert via_generic == via_convenience
