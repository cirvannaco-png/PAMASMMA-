from app.intelligence.context_compression import (
    compress_provider_context,
    estimate_tokens,
)


def test_latest_user_request_is_preserved():
    prompt, messages, stats = compress_provider_context(
        "system instructions",
        [
            {"role": "user", "content": "Earlier question " * 100},
            {"role": "assistant", "content": "Earlier answer " * 100},
            {"role": "user", "content": "Keep this exact current request."},
        ],
        max_input_tokens=512,
    )
    assert prompt == "system instructions"
    assert messages[-1]["content"] == "Keep this exact current request."
    assert stats.messages_after <= stats.messages_before


def test_duplicate_history_is_removed_without_mutating_input():
    source = [
        {"role": "user", "content": "same   request"},
        {"role": "user", "content": "same request"},
        {"role": "assistant", "content": "answer"},
        {"role": "user", "content": "new request"},
    ]
    original = [dict(item) for item in source]
    _, messages, _ = compress_provider_context("system", source, 2048)
    assert source == original
    assert len(messages) == 3
    assert messages[-1]["content"] == "new request"


def test_compression_reduces_estimated_tokens_for_long_history():
    history = [
        {"role": "user", "content": ("A long repeated history paragraph. " * 150)},
        {"role": "assistant", "content": ("A long repeated response paragraph. " * 150)},
        {"role": "user", "content": "What is the latest decision?"},
    ]
    _, compact, stats = compress_provider_context("system", history, 700)
    assert stats.estimated_tokens_saved > 0
    assert estimate_tokens(" ".join(item["content"] for item in compact)) < estimate_tokens(
        " ".join(item["content"] for item in history)
    )
    assert compact[-1]["content"] == "What is the latest decision?"


def test_empty_history_is_supported():
    prompt, messages, stats = compress_provider_context("system prompt", [], 1000)
    assert prompt == "system prompt"
    assert messages == []
    assert stats.messages_before == stats.messages_after == 0
