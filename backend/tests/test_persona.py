from pydantic import ValidationError
import pytest

from app.persona.router import PersonaProfile


def test_persona_defaults_are_safe_and_editable() -> None:
    profile = PersonaProfile()
    assert profile.communication_style == "balanced"
    assert profile.response_detail == "balanced"
    assert profile.brands == []


def test_persona_accepts_multiple_distinct_brand_voices() -> None:
    profile = PersonaProfile.model_validate({
        "preferred_name": "Ari",
        "brands": [
            {"name": "Studio One", "voice": "Confident and precise"},
            {"name": "Community Project", "voice": "Warm and accessible"},
        ],
    })
    assert len(profile.brands) == 2
    assert profile.brands[0].voice != profile.brands[1].voice


def test_persona_rejects_unknown_fields_and_oversized_names() -> None:
    with pytest.raises(ValidationError):
        PersonaProfile.model_validate({"unexpected": True})
    with pytest.raises(ValidationError):
        PersonaProfile.model_validate({"preferred_name": "x" * 101})


def test_persona_limits_brand_count() -> None:
    with pytest.raises(ValidationError):
        PersonaProfile.model_validate({
            "brands": [{"name": f"Brand {i}"} for i in range(11)]
        })
