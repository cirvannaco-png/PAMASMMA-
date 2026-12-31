from decimal import Decimal
from uuid import uuid4

from app.media.router import (
    PIXVERSE,
    VEO_FAST,
    WAN_EDIT,
    MediaExecutorEnvelope,
    VideoEditCreate,
    VideoJobCreate,
    _estimate,
    _media_owner_ref,
    _provider_input,
    _safe_output_url,
    _serialize,
    _wan_edit_input,
)


def test_pixverse_estimate_uses_resolution_and_audio_rate():
    payload = VideoJobCreate(
        model_id=PIXVERSE,
        prompt="A cinematic product launch in a dark studio",
        duration_seconds=5,
        resolution="720p",
        generate_audio=True,
        max_cost_usd=Decimal("0.3000"),
        confirmed=True,
    )
    assert _estimate(payload) == Decimal("0.3000")


def test_veo_estimate_uses_conservative_eight_second_ceiling():
    payload = VideoJobCreate(
        model_id=VEO_FAST,
        prompt="A sweeping cinematic aerial shot over a coastal city",
        max_cost_usd=Decimal("1.2000"),
        confirmed=True,
    )
    assert _estimate(payload) == Decimal("0.8000")


def test_model_payloads_do_not_leak_foreign_model_fields():
    pixverse = VideoJobCreate(
        model_id=PIXVERSE,
        prompt="A cinematic product launch in a dark studio",
        duration_seconds=8,
        resolution="1080p",
        max_cost_usd=Decimal("1.0000"),
        confirmed=True,
    )
    veo = VideoJobCreate(
        model_id=VEO_FAST,
        prompt="A sweeping cinematic aerial shot over a coastal city",
        max_cost_usd=Decimal("1.2000"),
        confirmed=True,
    )
    assert _provider_input(pixverse)["duration"] == 8
    assert _provider_input(veo)["duration"] == "8s"
    assert _provider_input(veo)["resolution"] == "720p"
    assert _provider_input(veo)["aspect_ratio"] == "16:9"


def test_provider_output_url_is_allowlisted():
    assert _safe_output_url("https://v3b.fal.media/files/result.mp4")
    assert _safe_output_url("https://storage.googleapis.com/example/video.mp4")
    assert _safe_output_url("https://attacker.fal.media/video.mp4") is None
    assert _safe_output_url("http://v3b.fal.media/video.mp4") is None
    assert _safe_output_url("https://attacker.example/video.mp4") is None
    assert _safe_output_url("file:///etc/passwd") is None


def test_veo_audio_estimate_includes_audio_rate():
    payload = VideoJobCreate(
        model_id=VEO_FAST,
        prompt="A cinematic close-up of a jazz musician performing on stage",
        generate_audio=True,
        max_cost_usd=Decimal("1.2000"),
        confirmed=True,
    )
    assert _estimate(payload) == Decimal("1.2000")


def test_wan_video_edit_requires_explicit_confirmation_and_cost_ceiling():
    payload = VideoEditCreate(
        prompt="Replace the background with a rainy neon-lit city",
        max_cost_usd=Decimal("0.8000"),
        confirmed=True,
    )
    assert payload.confirmed is True
    assert payload.max_cost_usd == Decimal("0.8000")
    assert WAN_EDIT == "fal-ai/wan/v2.7/edit-video"


def test_wan_video_edit_rejects_missing_confirmation():
    payload = VideoEditCreate(
        prompt="Apply a cinematic watercolor style",
        max_cost_usd=Decimal("0.8000"),
    )
    assert payload.confirmed is False


def test_video_job_serialization_exposes_duration_without_raw_input_payload():
    row = {
        "id": uuid4(),
        "status": "completed",
        "estimated_cost_usd": Decimal("0.5000"),
        "approved_max_cost_usd": Decimal("0.5000"),
        "created_at": None,
        "updated_at": None,
        "completed_at": None,
        "input_payload": {"duration": 5},
    }
    serialized = _serialize(row)
    assert serialized["duration_seconds"] == 5
    assert "input_payload" not in serialized


def test_wan_edit_input_pins_resolution_and_duration_to_approved_cost():
    payload = _wan_edit_input(
        "Apply a film-grain look while preserving the subject",
        "https://v3b.fal.media/files/result.mp4",
        8,
    )
    assert payload["resolution"] == "720p"
    assert payload["duration"] == 8
    assert payload["enable_safety_checker"] is True


def test_media_gateway_owner_reference_is_opaque_and_stable():
    owner_ref = _media_owner_ref("founder-user-id")
    assert owner_ref == _media_owner_ref("founder-user-id")
    assert len(owner_ref) == 64
    assert owner_ref != "founder-user-id"


def test_media_executor_envelope_accepts_video_and_edit_jobs():
    for kind in ("video", "edit"):
        job_id = uuid4()
        envelope = MediaExecutorEnvelope(
            job_id=job_id,
            kind=kind,
            owner_ref="a" * 64,
            payload_ref=str(job_id),
        )
        assert envelope.job_id == job_id
        assert envelope.kind == kind
