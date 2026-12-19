"""Tests for PRIME-compatible founder correction governance."""
from types import SimpleNamespace

import pytest

import app.intelligence.founder_corrections as corrections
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
    lines = rendered.splitlines()
    assert len(lines) == 10
    assert all(len(line.split("] ", 1)[1]) == 1000 for line in lines)



@pytest.mark.asyncio
async def test_pending_correction_only_applies_after_founder_approval(monkeypatch):
    monkeypatch.setattr(
        corrections,
        "get_settings",
        lambda: SimpleNamespace(is_persistent=False),
    )
    monkeypatch.setattr(
        corrections.memory_store,
        "overrides",
        [
            {
                "id": "correction-1",
                "user_id": "founder",
                "system_id": "S2",
                "directive": "Use measurable campaign targets.",
                "status": "pending",
            },
            {
                "id": "correction-2",
                "user_id": "another-user",
                "system_id": "S2",
                "directive": "Do not leak across users.",
                "status": "approved",
            },
        ],
    )

    assert await corrections.list_approved_corrections("founder", "S2") == []
    assert await corrections.approve_override("correction-1", "another-user") is False
    assert await corrections.approve_override("correction-1", "founder") is True

    approved = await corrections.list_approved_corrections("founder", "S2")
    assert len(approved) == 1
    assert approved[0]["directive"] == "Use measurable campaign targets."



@pytest.mark.asyncio
async def test_create_override_is_immediately_visible_as_pending(monkeypatch):
    monkeypatch.setattr(
        corrections,
        "get_settings",
        lambda: SimpleNamespace(is_persistent=False),
    )
    monkeypatch.setattr(corrections.memory_store, "overrides", [])

    override_id = await corrections.create_override(
        system_id="S2",
        directive="Use measurable customer acquisition targets.",
        reason="Make campaign outcomes verifiable.",
        user_id="founder",
    )

    pending = await corrections.list_overrides("founder", "pending")
    assert len(pending) == 1
    assert pending[0]["id"] == override_id
    assert pending[0]["system_id"] == "S2"
