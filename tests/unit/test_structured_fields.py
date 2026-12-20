"""Structured-content rules shared by create, PATCH and chat."""

import pytest

from app.services.chat import ChatError, _validate_content_updates
from app.services.structured_fields import (
    StructuredFieldError,
    normalize_structured_fields,
)


def test_canonical_fields_are_trimmed_and_kept():
    cleaned = normalize_structured_fields(
        {
            "elevator_pitch": "  Pitch  ",
            "target_audience": "  Shops  ",
            "core_value_proposition": "  Value  ",
            "monetization_strategy": "  Subscription  ",
        }
    )
    assert cleaned == {
        "elevator_pitch": "Pitch",
        "target_audience": "Shops",
        "core_value_proposition": "Value",
        "monetization_strategy": "Subscription",
    }


def test_legacy_aliases_fold_into_canonical_keys():
    cleaned = normalize_structured_fields(
        {"value_proposition": "Value", "monetization": "Fees"}
    )
    assert cleaned == {
        "core_value_proposition": "Value",
        "monetization_strategy": "Fees",
    }


def test_alias_with_same_canonical_value_is_accepted():
    cleaned = normalize_structured_fields(
        {"value_proposition": "Value", "core_value_proposition": "  Value "}
    )
    assert cleaned == {"core_value_proposition": "Value"}


def test_alias_with_conflicting_canonical_value_is_rejected():
    with pytest.raises(StructuredFieldError) as exc:
        normalize_structured_fields(
            {"value_proposition": "One", "core_value_proposition": "Two"}
        )
    assert "core_value_proposition" in str(exc.value)


@pytest.mark.parametrize(
    "key,cap",
    [
        ("elevator_pitch", 500),
        ("target_audience", 300),
        ("core_value_proposition", 500),
        ("monetization_strategy", 300),
    ],
)
def test_field_caps_match_and_enforce_maximum(key, cap):
    assert normalize_structured_fields({key: "x" * cap})[key] == "x" * cap
    with pytest.raises(StructuredFieldError) as exc:
        normalize_structured_fields({key: "x" * (cap + 1)})
    assert f"{cap} characters" in str(exc.value)


def test_legacy_key_features_still_accepted():
    assert normalize_structured_fields({"key_features": " Fast "}) == {
        "key_features": "Fast"
    }


def test_invalid_payloads_rejected():
    with pytest.raises(StructuredFieldError, match="must be an object"):
        normalize_structured_fields("nope")
    with pytest.raises(StructuredFieldError, match="must include at least one"):
        normalize_structured_fields({})
    with pytest.raises(StructuredFieldError, match="Unknown structured field 'bogus'"):
        normalize_structured_fields({"bogus": "x"})
    with pytest.raises(StructuredFieldError, match="two, three"):
        normalize_structured_fields({"one": "x", "two": "x", "three": "x"})
    with pytest.raises(StructuredFieldError, match="non-empty string"):
        normalize_structured_fields({"elevator_pitch": "   "})
    with pytest.raises(StructuredFieldError, match="non-empty string"):
        normalize_structured_fields({"elevator_pitch": 5})


def test_chat_editor_uses_the_same_rules():
    cleaned = _validate_content_updates(
        {
            "structured_content": {
                "core_value_proposition": "Value",
                "monetization_strategy": "Fees",
            }
        }
    )
    assert cleaned["structured_content"] == {
        "core_value_proposition": "Value",
        "monetization_strategy": "Fees",
    }
    with pytest.raises(ChatError, match="target_audience must be 300"):
        _validate_content_updates(
            {"structured_content": {"target_audience": "x" * 301}}
        )
    with pytest.raises(ChatError, match="Unknown structured field"):
        _validate_content_updates({"structured_content": {"bogus": "x"}})
