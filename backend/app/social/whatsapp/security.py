"""Pure security and normalization helpers for Meta WhatsApp webhooks."""
from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any


MAX_WEBHOOK_BYTES = 1_048_576


def verify_meta_signature(raw_body: bytes, signature: str | None, app_secret: str) -> bool:
    """Verify X-Hub-Signature-256 against the exact raw request body."""
    if not signature or not signature.startswith("sha256="):
        return False
    supplied = signature.removeprefix("sha256=").strip()
    if len(supplied) != 64:
        return False
    expected = hmac.new(
        app_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, supplied)


def extract_inbound_messages(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract message events without trusting provider-controlled identifiers."""
    messages: list[dict[str, Any]] = []
    entries = payload.get("entry", [])
    if not isinstance(entries, list):
        return messages

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        changes = entry.get("changes", [])
        if not isinstance(changes, list):
            continue
        for change in changes:
            if not isinstance(change, dict):
                continue
            value = change.get("value", {})
            if not isinstance(value, dict):
                continue
            metadata = value.get("metadata", {})
            if not isinstance(metadata, dict):
                metadata = {}
            phone_number_id = metadata.get("phone_number_id")
            inbound = value.get("messages", [])
            if not isinstance(inbound, list):
                continue
            for message in inbound:
                if not isinstance(message, dict):
                    continue
                message_id = message.get("id")
                sender = message.get("from")
                if not isinstance(message_id, str) or not message_id.strip():
                    continue
                if not isinstance(sender, str) or not sender.strip():
                    continue
                messages.append(
                    {
                        "provider_message_id": message_id[:255],
                        "sender_wa_id": sender[:64],
                        "phone_number_id": str(phone_number_id or "")[:64],
                        "message_type": str(message.get("type") or "unknown")[:32],
                        "provider_timestamp": str(message.get("timestamp") or "")[:32],
                        "message_payload": message,
                    }
                )
    return messages


def parse_webhook_json(raw_body: bytes) -> dict[str, Any]:
    """Decode a bounded JSON object; reject arrays and malformed payloads."""
    if len(raw_body) > MAX_WEBHOOK_BYTES:
        raise ValueError("Webhook payload exceeds the 1 MiB limit.")
    try:
        payload = json.loads(raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Webhook payload must be valid JSON.") from exc
    if not isinstance(payload, dict):
        raise ValueError("Webhook payload must be a JSON object.")
    return payload
