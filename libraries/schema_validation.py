"""
Schema validation for tracked object JSON files.

Validates parsed JSON dictionaries against the tracked object JSON Schema
before flattening. This module sits between json.load() and the flattening
functions, catching structural problems early with actionable error messages.

The schema lives in config/tracked_object_schema.json and is loaded once
at module import time. Validation uses the jsonschema library with
Draft 2020-12 support.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import jsonschema
from jsonschema import Draft202012Validator

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Schema loading
# ---------------------------------------------------------------------------

def load_schema(schema_path: str | Path) -> dict[str, Any]:
    """
    Load and return a JSON Schema from a file path.

    Args:
        schema_path: Path to the JSON Schema file.

    Returns:
        The parsed schema as a dictionary.

    Raises:
        FileNotFoundError: If the schema file does not exist.
        json.JSONDecodeError: If the schema file is not valid JSON.
        jsonschema.SchemaError: If the schema itself is not valid JSON Schema.
    """
    schema_path = Path(schema_path)

    if not schema_path.exists():
        raise FileNotFoundError(
            f"Schema file not found: {schema_path}. "
            f"Expected at: {schema_path.absolute()}"
        )

    with open(schema_path, "r") as fh:
        schema = json.load(fh)

    # Validate the schema itself to catch authoring errors early.
    Draft202012Validator.check_schema(schema)

    return schema


# Default schema path relative to the project root.
_DEFAULT_SCHEMA_PATH = Path(__file__).parent.parent / "config" / "tracked_object_schema.json"

# Load the schema once at import time. If the schema file is missing
# (e.g., in a test environment that doesn't have config/), this will
# be None and validate_object will require an explicit schema argument.
try:
    _DEFAULT_SCHEMA = load_schema(_DEFAULT_SCHEMA_PATH)
except (FileNotFoundError, json.JSONDecodeError):
    _DEFAULT_SCHEMA = None
    logger.warning(
        "Default schema not loaded from %s. "
        "Pass schema explicitly to validate_object.",
        _DEFAULT_SCHEMA_PATH,
    )


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_object(
    data: dict[str, Any],
    schema: dict[str, Any] | None = None,
) -> ValidationResult:
    """
    Validate a parsed JSON object against the tracked object schema.

    Collects all validation errors rather than stopping at the first one.
    This gives callers a complete picture of what's wrong with a given
    object, which is much more useful for debugging and quarantine reporting.

    Args:
        data: A single parsed JSON object dictionary.
        schema: The JSON Schema to validate against. Defaults to the
                schema loaded from config/tracked_object_schema.json.

    Returns:
        A ValidationResult indicating success or failure with error details.

    Raises:
        ValueError: If no schema is available (neither passed explicitly
                    nor loaded from the default path).
    """
    if schema is None:
        schema = _DEFAULT_SCHEMA
    if schema is None:
        raise ValueError(
            "No schema available. Pass a schema explicitly or ensure "
            "config/tracked_object_schema.json exists."
        )

    validator = Draft202012Validator(schema)
    errors = list(validator.iter_errors(data))

    if not errors:
        return ValidationResult(valid=True, errors=[])

    structured_errors = [
        ValidationError(
            path=_format_path(e.absolute_path),
            message=e.message,
            validator=e.validator,
            schema_path=_format_path(e.absolute_schema_path),
        )
        for e in errors
    ]

    return ValidationResult(valid=False, errors=structured_errors)


def _format_path(path_deque) -> str:
    """
    Convert a jsonschema path deque to a dot-delimited string.

    Handles both string keys and integer indices (for arrays).
    """
    parts = []
    for segment in path_deque:
        if isinstance(segment, int):
            parts.append(f"[{segment}]")
        else:
            parts.append(str(segment))
    return ".".join(parts) if parts else "(root)"


# ---------------------------------------------------------------------------
# Result types (plain dicts/named tuples for simplicity — no classes)
# ---------------------------------------------------------------------------

class ValidationError:
    """
    A single schema validation error.

    Attributes:
        path: Dot-delimited path to the offending field.
        message: Human-readable description of the error.
        validator: Which JSON Schema validator triggered (e.g., "required", "type").
        schema_path: Path within the schema that defined the violated constraint.
    """

    __slots__ = ("path", "message", "validator", "schema_path")

    def __init__(
        self,
        path: str,
        message: str,
        validator: str,
        schema_path: str,
    ):
        self.path = path
        self.message = message
        self.validator = validator
        self.schema_path = schema_path

    def to_dict(self) -> dict[str, str]:
        """Serialize to a flat dictionary for DataFrame insertion."""
        return {
            "path": self.path,
            "message": self.message,
            "validator": self.validator,
            "schema_path": self.schema_path,
        }

    def __repr__(self) -> str:
        return f"ValidationError(path={self.path!r}, message={self.message!r})"


class ValidationResult:
    """
    The result of validating a single object against the schema.

    Attributes:
        valid: True if the object conforms to the schema.
        errors: List of ValidationError instances (empty if valid).
    """

    __slots__ = ("valid", "errors")

    def __init__(self, valid: bool, errors: list[ValidationError]):
        self.valid = valid
        self.errors = errors

    def error_summary(self) -> str:
        """
        Return a single-line summary of all validation errors.

        Useful for logging and the error_message field in quarantine datasets.
        """
        if self.valid:
            return ""
        parts = [f"{e.path}: {e.message}" for e in self.errors]
        return "; ".join(parts)

    def error_count(self) -> int:
        """Return the number of validation errors."""
        return len(self.errors)
