"""
Test fixtures for the tracked object pipeline.

Contains sample JSON structures that mirror real production data.
These fixtures are used across all test modules.
"""
from __future__ import annotations


def make_maritime_object() -> dict:
    """
    Return a complete maritime tracked object matching the production schema.

    This is derived from the sample file:
    59a4e7ed-778c-4b5f-824b-521fca1b9ba7_20260310_110600.json
    """
    ism_block = {
        "banner": "UNCLASSIFIED//REL TO USA, AUS, CAN, GBR, NZL",
        "classification": "U",
        "ownerProducer": ["USA"],
        "releaseableTo": ["USA", "AUS", "CAN", "GBR", "NZL"],
        "disseminationControls": ["REL"],
        "sciControls": ["U"],
    }

    def ism_wrap(value, classification="U"):
        """Wrap a value in the standard ISM envelope."""
        ism = {**ism_block, "classification": classification}
        return {"value": value, "ism": ism}

    return {
        "version": 6,
        "overallClassification": {
            "banner": "UNCLASSIFIED//REL TO USA, AUS, CAN, GBR, NZL",
            "classification": "U",
            "ownerProducer": ["USA"],
            "releaseableTo": ["USA", "AUS", "CAN", "GBR", "NZL"],
            "disseminationControls": ["REL"],
            "sciControls": ["U"],
        },
        "id": "59a4e7ed-778c-4b5f-824b-521fca1b9ba7",
        "name": "USS Chin Chong",
        "sourceId": "gide-12345678",
        "createdDate": 1679630400,
        "lastUpdatedDate": 1751663985,
        "maritimeMetadata": {
            "sconum": ism_wrap("SS-87654321"),
            "imo": ism_wrap("IMO 9876543"),
            "mmsi": ism_wrap("366876543"),
            "hullNumber": ism_wrap("DDG-105"),
            "pennantNumber": ism_wrap("D47"),
            "shipClass": ism_wrap("Surface Vessel"),
            "shipName": ism_wrap("USS Chin Chong"),
        },
        "location": [
            {
                "ism": ism_block,
                "id": "a52176c3-b473-4782-b0e4-4b045ed61ec0",
                "timestamp": "2025-07-04T17:19:45.298641Z",
                "latitude": 33.78,
                "longitude": -120.76,
                "derivation": "Point",
            }
        ],
        "equipment": [
            {
                "condition": ism_wrap("UNC"),
            }
        ],
        "ontology": {
            "affiliation": ism_wrap("F"),
            "nationality": ism_wrap("CH"),
            "echelon": ism_wrap("SHIP"),
            "domain": ism_wrap("MARITIME"),
            "allegiance": ism_wrap("CHN"),
            "coi": ism_wrap("INDOPACOM"),
        },
        "enterpriseObjectId": ism_wrap("oms-4f4091f0"),
    }


def make_minimal_object() -> dict:
    """
    Return a minimal tracked object with only required top-level fields.

    Useful for testing graceful handling of missing optional fields.
    """
    return {
        "id": "minimal-0001",
        "name": "Minimal Object",
        "sourceId": "src-0001",
        "version": 1,
        "createdDate": 1700000000,
        "lastUpdatedDate": 1700000000,
        "overallClassification": {"classification": "U"},
        "ontology": {
            "domain": {
                "value": "LAND",
                "ism": {"classification": "U"},
            },
        },
        "location": [],
        "equipment": [],
    }


def make_mixed_classification_object() -> dict:
    """
    Return an object where field-level classifications differ from the overall.

    This tests the scenario confirmed in production where individual fields
    carry higher classification than the overall classification.
    """
    ism_u = {
        "classification": "U",
        "banner": "UNCLASSIFIED",
        "ownerProducer": ["USA"],
        "releaseableTo": ["USA"],
        "disseminationControls": [],
        "sciControls": [],
    }
    ism_s = {
        "classification": "S",
        "banner": "SECRET",
        "ownerProducer": ["USA"],
        "releaseableTo": ["USA"],
        "disseminationControls": [],
        "sciControls": [],
    }

    return {
        "id": "mixed-class-0001",
        "name": "Mixed Classification Vessel",
        "sourceId": "src-mixed",
        "version": 2,
        "createdDate": 1700000000,
        "lastUpdatedDate": 1700000000,
        "overallClassification": {"classification": "S"},
        "ontology": {
            "affiliation": {"value": "H", "ism": ism_s},
            "nationality": {"value": "RU", "ism": ism_u},
            "echelon": {"value": "SHIP", "ism": ism_u},
            "domain": {"value": "MARITIME", "ism": ism_u},
            "allegiance": {"value": "RUS", "ism": ism_s},
            "coi": {"value": "EUCOM", "ism": ism_u},
        },
        "enterpriseObjectId": {"value": "oms-mixed", "ism": ism_u},
        "maritimeMetadata": {
            "sconum": {"value": "SS-SECRET", "ism": ism_s},
            "imo": {"value": "IMO 1111111", "ism": ism_u},
            "mmsi": {"value": "123456789", "ism": ism_u},
            "hullNumber": {"value": "DDG-999", "ism": ism_s},
            "pennantNumber": {"value": "D99", "ism": ism_u},
            "shipClass": {"value": "Submarine", "ism": ism_u},
            "shipName": {"value": "Mixed Classification Vessel", "ism": ism_s},
        },
        "location": [
            {
                "ism": ism_s,
                "id": "loc-mixed-001",
                "timestamp": "2025-06-01T10:00:00Z",
                "latitude": 55.0,
                "longitude": 30.0,
                "derivation": "Point",
            },
        ],
        "equipment": [{"condition": {"value": "OPR", "ism": ism_u}}],
    }


def make_multi_location_object() -> dict:
    """
    Return an object with multiple location entries.

    Tests that latest-location resolution picks the most recent timestamp
    and that location history explosion produces the correct row count.
    """
    ism = {
        "classification": "U",
        "banner": "UNCLASSIFIED",
        "ownerProducer": ["USA"],
        "releaseableTo": ["USA"],
        "disseminationControls": [],
        "sciControls": [],
    }

    return {
        "id": "multi-loc-0001",
        "name": "Multi Location Object",
        "sourceId": "src-multi",
        "version": 3,
        "createdDate": 1700000000,
        "lastUpdatedDate": 1700000000,
        "overallClassification": {"classification": "U"},
        "ontology": {
            "domain": {"value": "AIR", "ism": ism},
            "affiliation": {"value": "F", "ism": ism},
            "nationality": {"value": "US", "ism": ism},
            "echelon": {"value": "UNIT", "ism": ism},
            "allegiance": {"value": "USA", "ism": ism},
            "coi": {"value": "CENTCOM", "ism": ism},
        },
        "enterpriseObjectId": {"value": "oms-multi", "ism": ism},
        "location": [
            {
                "ism": ism,
                "id": "loc-001",
                "timestamp": "2025-06-01T08:00:00Z",
                "latitude": 34.0,
                "longitude": -118.0,
                "derivation": "Point",
            },
            {
                "ism": ism,
                "id": "loc-002",
                "timestamp": "2025-06-01T12:00:00Z",
                "latitude": 35.0,
                "longitude": -119.0,
                "derivation": "Point",
            },
            {
                "ism": ism,
                "id": "loc-003",
                "timestamp": "2025-06-01T16:00:00Z",
                "latitude": 36.0,
                "longitude": -120.0,
                "derivation": "Point",
            },
        ],
        "equipment": [],
    }
