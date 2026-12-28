"""Contract tests for founder credential and cognitive payload bounds."""
import pytest
from pydantic import ValidationError

from app.auth.router import BootstrapLoginRequest
from app.routers.cognitive import InvokeRequest


def test_bootstrap_token_accepts_supported_length():
    request = BootstrapLoginRequest(token="x" * 256)
    assert len(request.token) == 256


@pytest.mark.parametrize("token", ["", "x" * 257])
def test_bootstrap_token_rejects_empty_or_oversized_values(token):
    with pytest.raises(ValidationError):
        BootstrapLoginRequest(token=token)


def test_cognitive_request_accepts_documented_message_bounds():
    request = InvokeRequest(
        system_id="S1",
        messages=[{"role": "user", "content": "x" * 32000}],
    )
    assert len(request.messages[0].content) == 32000


def test_cognitive_request_rejects_message_over_documented_bound():
    with pytest.raises(ValidationError):
        InvokeRequest(
            system_id="S1",
            messages=[{"role": "user", "content": "x" * 32001}],
        )


def test_cognitive_request_rejects_more_than_50_messages():
    with pytest.raises(ValidationError):
        InvokeRequest(
            system_id="S1",
            messages=[{"role": "user", "content": "hello"}] * 51,
        )
