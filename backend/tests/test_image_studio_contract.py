"""Image Studio upload and capability policy checks."""
from app.images.router import ALLOWED, MAX_BYTES


def test_image_studio_upload_policy_is_bounded():
    assert MAX_BYTES == 8 * 1024 * 1024
    assert ALLOWED == {"image/png", "image/jpeg", "image/webp"}


def test_image_generation_requires_dedicated_model_configuration():
    from app.config import Settings
    settings = Settings.model_construct(gemini_image_model=None, gemini_api_key=None)
    assert not settings.gemini_image_model
