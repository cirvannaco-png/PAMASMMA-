"""Customer WhatsApp isolation and privilege boundary tests."""
from app.social.whatsapp.customer import WhatsAppCustomerSystem
from app.social.whatsapp.worker import _customer_principal, _inside_customer_service_window


def test_customer_identity_is_opaque_and_tenant_scoped() -> None:
    first = _customer_principal("business-number-a", "254700000001")
    same = _customer_principal("business-number-a", "254700000001")
    other_customer = _customer_principal("business-number-a", "254700000002")
    other_business = _customer_principal("business-number-b", "254700000001")
    assert first == same
    assert first != other_customer
    assert first != other_business
    assert "254700000001" not in first
    assert "business-number-a" not in first


def test_customer_persona_has_no_privileged_actions_or_founder_context() -> None:
    directive = WhatsAppCustomerSystem("test-scope").directive.lower()
    assert "no action tools" in directive
    assert "no mcp access" in directive
    assert "no access to founder memories" in directive
    assert "no account privileges" in directive
    assert "never reveal private" in directive


def test_customer_service_window_rejects_invalid_timestamp() -> None:
    assert not _inside_customer_service_window("not-a-timestamp")
    assert not _inside_customer_service_window("")
