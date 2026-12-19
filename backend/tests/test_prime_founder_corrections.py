"""Tests for PRIME-compatible founder correction governance."""
from app.intelligence.founder_corrections import format_approved_corrections


def test_corrections_are_bounded_and_scoped():
    corrections = [
        {"system_id": "S2", "directive": "Prioritize measurable customer acquisition."},
        {"system_id": "S1", "directive": "Show assumptions before recommendations."},
    ]
    rendered = format_approved_corrections(corrections)
    assert "[S2] Prioritize measurable customer acquisition." in rendered
    assert "[S1] Show assumptions before recommendations." in rendered


def test_empty_or_invalid_corrections_are_not_rendered():
    assert format_approved_corrections([]) == "- none"
    assert format_approved_corrections([{"system_id": "S1", "directive": "  "}]) == "- none"


def test_correction_count_and_directive_length_are_bounded():
    corrections = [
        {"system_id": "S1", "directive": "x" * 1500}
        for _ in range(12)
    ]
    rendered = format_approved_corrections(corrections)
    assert rendered.count("\n") == 9
    assert len(rendered.split("] ", 1)[1]) == 1000
