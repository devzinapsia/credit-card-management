"""Helpers that keep card numbers and credentials out of stored data."""

import json
import re

# 13 to 19 digits, optionally separated by single spaces or dashes: PAN-like.
_PAN_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_KEY_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
]


def _mask_pan_match(match):
    digits = re.sub(r"\D", "", match.group(0))
    return "**** **** **** " + digits[-4:]


def mask_pan(text):
    """Replace every card-number-like digit run by its last 4 digits."""
    if not text:
        return text
    return _PAN_RE.sub(_mask_pan_match, text)


def last_digits(value, size=4):
    """Keep only the last ``size`` digits of a card identifier.

    Returns ``(digits, truncated)`` where ``truncated`` tells whether the
    source carried more digits than allowed.
    """
    digits = re.sub(r"\D", "", str(value or ""))
    return digits[-size:], len(digits) > size


def mask_secret(text, secrets=()):
    """Remove the given secrets and well-known API key patterns from text."""
    if not text:
        return text
    text = str(text)
    for secret in secrets:
        if secret and len(secret) >= 4:
            text = text.replace(secret, "••••")
    for pattern in _KEY_PATTERNS:
        text = pattern.sub("••••", text)
    return mask_pan(text)


def sanitize_payload(payload):
    """Deep copy of a JSON-like payload with card numbers masked in strings."""
    if isinstance(payload, dict):
        return {key: sanitize_payload(value) for key, value in payload.items()}
    if isinstance(payload, list):
        return [sanitize_payload(value) for value in payload]
    if isinstance(payload, str):
        return mask_pan(payload)
    return payload


def dumps_sanitized(payload):
    return json.dumps(sanitize_payload(payload), ensure_ascii=False, indent=2, default=str)
