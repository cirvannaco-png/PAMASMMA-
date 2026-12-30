from decimal import Decimal

from app.media.router import (
    MODEL_PIXVERSE,
    MODEL_VEO_FAST,
    VideoJobCreate,
    _estimate,
    _provider_input,
    _safe_output_url,
)


def test_pixverse_estimate_uses_resolution_and_audio_rate():
    payload = VideoJobCreate(
        model_id=MODEL_PIXVERSE,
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
        model_id=MODEL_VEO_FAST,
        prompt="A sweeping cinematic aerial shot over a coastal city",
        max_cost_usd=Decimal("1.2000"),
        confirmed=True,
    )
    assert _estimate(payload) == Decimal("0.8000")


def test_model_payloads_do_not_leak_foreign_model_fields():
    pixverse = VideoJobCreate(
        model_id=MODEL_PIXVERSE,
        prompt="A cinematic product launch in a dark studio",
        duration_seconds=8,
        resolution="1080p",
        max_cost_usd=Decimal("1.0000"),
        confirmed=True,
    )
    veo = VideoJobCreate(
        model_id=MODEL_VEO_FAST,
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
        model_id=MODEL_VEO_FAST,
        prompt="A cinematic close-up of a jazz musician performing on stage",
        generate_audio=True,
        max_cost_usd=Decimal("1.2000"),
        confirmed=True,
    )
    assert _estimate(payload) == Decimal("1.2000")
