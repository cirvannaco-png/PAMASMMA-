"""Cloud-routing sensitivity must include the full retained conversation."""
from app.intelligence.context import ContextAssembler
from app.intelligence.contracts import Sensitivity


def test_sensitive_earlier_message_marks_latest_harmless_prompt_sensitive():
    context = ContextAssembler.assemble(
        [
            {"role": "user", "content": "My private API key is secret-token-value."},
            {"role": "assistant", "content": "I will handle it carefully."},
            {"role": "user", "content": "Can you explain the weather widget?"},
        ],
        user_id="test-user",
        primary_system_id="JARVIS",
    )

    assert context.query == "Can you explain the weather widget?"
    assert context.sensitivity == Sensitivity.SENSITIVE


def test_standard_conversation_remains_standard():
    context = ContextAssembler.assemble(
        [
            {"role": "user", "content": "Help me plan a product launch."},
            {"role": "assistant", "content": "Let's define the milestones."},
            {"role": "user", "content": "What should happen first?"},
        ],
        user_id="test-user",
        primary_system_id="JARVIS",
    )

    assert context.sensitivity == Sensitivity.STANDARD

def test_generic_oauth_and_api_key_discussion_is_not_sensitive():
    context = ContextAssembler.assemble(
        [
            {"role": "user", "content": "How do OAuth tokens and API keys work?"},
            {"role": "assistant", "content": "They authenticate authorized applications."},
            {"role": "user", "content": "Explain the integration flow."},
        ],
        user_id="test-user",
        primary_system_id="JARVIS",
    )

    assert context.sensitivity == Sensitivity.STANDARD
