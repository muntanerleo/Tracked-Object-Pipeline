"""
Domain-specific extraction functions for the tracked object pipeline.

Each domain extractor combines the shared field extraction (from flatten.py)
with domain-specific ISM field extraction driven by the mapping dictionaries
in constants.py. The result is a single flat dictionary per object that
contains every column needed by that domain's backing dataset.

Adding a new domain requires two steps:
  1. Add the domain's ISM field mapping to DOMAIN_ISM_FIELD_MAPPINGS in constants.py.
  2. Register the domain key in DOMAIN_EXTRACTOR_REGISTRY below.

No new extraction logic is needed — the machinery is already built.
"""
from __future__ import annotations

import logging
from typing import Any, Callable

from libraries.constants import DOMAIN_ISM_FIELD_MAPPINGS
from libraries.flatten import (
    extract_ism_fields,
    flatten_to_unified,
)

logger = logging.getLogger(__name__)


def flatten_to_domain(
    data: dict[str, Any],
    domain: str,
) -> dict[str, Any]:
    """
    Flatten a parsed JSON object into a domain-specific dataset row.

    Produces the full column set: all shared/unified columns plus the
    domain-specific metadata columns. This is designed so each domain
    transform can call a single function and get a complete row back.

    Args:
        data: A single parsed JSON object dictionary.
        domain: The domain key (e.g., "MARITIME", "AIR", "LAND").
                Must exist in DOMAIN_ISM_FIELD_MAPPINGS.

    Returns:
        A flat dictionary whose keys match the domain dataset schema
        (shared columns + domain-specific columns).

    Raises:
        ValueError: If the domain has no registered field mapping.
    """
    # Start with the full unified record (shared fields).
    record = flatten_to_unified(data)

    # Look up the domain-specific field mapping.
    domain_mapping = DOMAIN_ISM_FIELD_MAPPINGS.get(domain)
    if domain_mapping is None:
        raise ValueError(
            f"No ISM field mapping registered for domain '{domain}'. "
            f"Known domains: {sorted(DOMAIN_ISM_FIELD_MAPPINGS.keys())}. "
            f"Add a mapping to DOMAIN_ISM_FIELD_MAPPINGS in constants.py."
        )

    # Extract domain-specific ISM-wrapped fields and merge them in.
    domain_fields = extract_ism_fields(data, domain_mapping)
    record.update(domain_fields)

    return record


def flatten_maritime(data: dict[str, Any]) -> dict[str, Any]:
    """
    Flatten a maritime tracked object into a full row for maritime_objects.

    Convenience wrapper around flatten_to_domain for the MARITIME domain.

    Args:
        data: A single parsed JSON object dictionary.

    Returns:
        A flat dictionary with shared + maritime-specific columns.
    """
    return flatten_to_domain(data, "MARITIME")


# ---------------------------------------------------------------------------
# Domain extractor registry
#
# Maps domain keys to their extraction functions. The raw-to-domain
# transforms look up their extractor here rather than hard-coding which
# function to call. This keeps the routing logic data-driven.
# ---------------------------------------------------------------------------

DOMAIN_EXTRACTOR_REGISTRY: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "MARITIME": flatten_maritime,
    # "AIR": flatten_air,       # Add when air metadata schema is defined.
    # "LAND": flatten_land,     # Add when land metadata schema is defined.
}
