"""Customer WhatsApp isolation and privilege boundary tests."""
from datetime import UTC, datetime

from app.social.whatsapp.customer import WhatsAppCustomerSystem
from app.social.whatsapp.identity import resolve_whatsapp_identity
from app.social.whatsapp.worker import _inside_customer_service_window


def test_customer_identity_is_opaque_and_tenant_scoped() -> None:
    def resolve(number_id: str, sender: str):
        return resolve_whatsapp_identity(
            phone_number_id=number_id,
            sender_wa_id=sender,
            founder_wa_id="254700000099",
            founder_user_id="founder-user",
            authorized_users={"254700000098": "authorized-user"},
            secret_key="test-secret",
        )

    first = resolve("business-number-a", "254700000001").principal_id
    same = resolve("business-number-a", "254700000001").principal_id
    other_customer = resolve("business-number-a", "254700000002").principal_id
    other_business = resolve("business-number-b", "254700000001").principal_id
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


def test_customer_service_window_accepts_recent_timestamp() -> None:
    recent = str(int(datetime.now(UTC).timestamp()) - 60)
    assert _inside_customer_service_window(recent)


def test_customer_service_window_rejects_timestamp_older_than_24_hours() -> None:
    old = str(int(datetime.now(UTC).timestamp()) - 25 * 60 * 60)
    assert not _inside_customer_service_window(old)


def test_only_explicitly_allowlisted_senders_get_internal_identity() -> None:
    founder = resolve_whatsapp_identity(
        phone_number_id="business-number-a",
        sender_wa_id="254700000099",
        founder_wa_id="254700000099",
        founder_user_id="founder-user",
        authorized_users={"254700000098": "authorized-user"},
        secret_key="test-secret",
    )
    authorized = resolve_whatsapp_identity(
        phone_number_id="business-number-a",
        sender_wa_id="254700000098",
        founder_wa_id="254700000099",
        founder_user_id="founder-user",
        authorized_users={"254700000098": "authorized-user"},
        secret_key="test-secret",
    )
    guest = resolve_whatsapp_identity(
        phone_number_id="business-number-a",
        sender_wa_id="254700000097",
        founder_wa_id="254700000099",
        founder_user_id="founder-user",
        authorized_users={"254700000098": "authorized-user"},
        secret_key="test-secret",
    )
    assert (founder.principal_id, founder.kind) == ("founder-user", "founder")
    assert (authorized.principal_id, authorized.kind) == ("authorized-user", "authorized")
    assert guest.kind == "customer"
    assert guest.principal_id.startswith("whatsapp-customer:")


def test_customer_persona_uses_only_explicit_approved_business_context() -> None:
    system = WhatsAppCustomerSystem(
        memory_scope_id="customer-scope-1",
        approved_business_context="Business hours: Monday-Friday, 9:00-17:00 EAT.",
    )
    assert "Business hours: Monday-Friday, 9:00-17:00 EAT." in system.directive
    assert "only source of business-specific facts" in system.directive
    assert "no account privileges" in system.directive.lower()


def test_customer_business_context_is_bounded() -> None:
    system = WhatsAppCustomerSystem(
        memory_scope_id="customer-scope-1",
        approved_business_context="x" * 15000,
    )
    assert len(system.approved_business_context) == 12000
