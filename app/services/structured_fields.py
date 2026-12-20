"""Canonical structured-content fields for an idea.

One source of truth for the keys, aliases and length caps accepted by
create, PATCH and chat/guided refine, so a refine snapshot can always be
applied through the idea PATCH route.
"""

from typing import Any

# Canonical keys and their maximum lengths (after trimming). These match
# the REFINE output schema and the Guided Refine diff on the Flutter side.
STRUCTURED_FIELDS = {
    "elevator_pitch": 500,
    "target_audience": 300,
    "core_value_proposition": 500,
    "monetization_strategy": 300,
}

# Old field names accepted on write and folded into canonical keys.
STRUCTURED_FIELD_ALIASES = {
    "value_proposition": "core_value_proposition",
    "monetization": "monetization_strategy",
}

# Legacy PATCH-only field kept for existing callers. It is not produced
# by Guided Refine or the chat content editor, but accepting it avoids
# breaking old API clients that still send it.
LEGACY_STRUCTURED_FIELDS = {
    "key_features": 500,
}


class StructuredFieldError(ValueError):
    """Plain-language validation failure for structured content."""

    status_code = 400


def normalize_structured_fields(raw: Any) -> dict[str, str]:
    """Validate and normalise a structured-content mapping.

    Returns a new dict keyed by canonical field names with trimmed
    values, in input order. Raises ``StructuredFieldError`` when the
    input is not an object, contains unknown keys, has non-string or
    blank values, exceeds a field's cap, or names the same canonical
    field twice through an alias and canonical key with different values.
    """
    if not isinstance(raw, dict):
        raise StructuredFieldError("structured_content must be an object.")
    allowed = {**STRUCTURED_FIELDS, **LEGACY_STRUCTURED_FIELDS}
    unknown = [
        str(k) for k in raw if k not in allowed and k not in STRUCTURED_FIELD_ALIASES
    ]
    if unknown:
        if len(unknown) == 1:
            raise StructuredFieldError(f"Unknown structured field '{unknown[0]}'.")
        raise StructuredFieldError(f"Unknown structured fields: {', '.join(unknown)}.")
    cleaned: dict[str, str] = {}
    for key, val in raw.items():
        key_name = str(key)
        canonical = STRUCTURED_FIELD_ALIASES.get(key_name, key_name)
        if not isinstance(val, str) or not val.strip():
            raise StructuredFieldError(f"{canonical} must be a non-empty string.")
        value = val.strip()
        cap = allowed[canonical]
        if len(value) > cap:
            raise StructuredFieldError(
                f"{canonical} must be {cap} characters or fewer."
            )
        if canonical in cleaned and cleaned[canonical] != value:
            raise StructuredFieldError(
                f"Send either {key} or {canonical} for {canonical}, not both."
            )
        cleaned[canonical] = value
    if not cleaned:
        raise StructuredFieldError(
            "structured_content must include at least one known field."
        )
    return cleaned
