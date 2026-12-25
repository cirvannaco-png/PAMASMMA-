"""Explicit WhatsApp sender classification; unknown senders are always guests."""
from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass


@dataclass(frozen=True)
class WhatsAppIdentity:
    principal_id: str
    kind: str


def resolve_whatsapp_identity(
    *,
    phone_number_id: str,
    sender_wa_id: str,
    founder_wa_id: str | None,
    founder_user_id: str,
    authorized_users: dict[str, str],
    secret_key: str,
) -> WhatsAppIdentity:
    """Allowlist internal senders explicitly; all other senders are guests."""
    if founder_wa_id and hmac.compare_digest(sender_wa_id, founder_wa_id):
        return WhatsAppIdentity(principal_id=founder_user_id, kind="founder")

    authorized_user_id = authorized_users.get(sender_wa_id)
    if authorized_user_id:
        return WhatsAppIdentity(principal_id=authorized_user_id, kind="authorized")

    digest = hmac.new(
        secret_key.encode(),
        f"{phone_number_id}:{sender_wa_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
    return WhatsAppIdentity(
        principal_id=f"whatsapp-customer:{digest}",
        kind="customer",
    )
