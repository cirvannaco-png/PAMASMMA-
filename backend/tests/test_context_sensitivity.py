from app.intelligence.context import ContextAssembler
from app.intelligence.contracts import Sensitivity


def test_sensitive_prior_turn_keeps_followup_on_local_provider_context():
    context = ContextAssembler.assemble(
        messages=[
            {"role": "user", "content": "My password is example-secret-value"},
            {"role": "assistant", "content": "I will handle that carefully."},
            {"role": "user", "content": "Can you explain the next step?"},
        ],
        user_id="user-1",
        primary_system_id="PAMASMMA",
    )
    assert context.sensitivity == Sensitivity.SENSITIVE


def test_standard_conversation_remains_standard():
    context = ContextAssembler.assemble(
        messages=[{"role": "user", "content": "Explain how a database index works."}],
        user_id="user-1",
        primary_system_id="PAMASMMA",
    )
    assert context.sensitivity == Sensitivity.STANDARD
