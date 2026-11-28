"""Symmetric encryption for the AI provider credentials.

The key comes from the Odoo server configuration option
``credit_card_management_key`` when it is set (kept outside the database),
otherwise it is derived from the database secret. In the second case the
encryption protects the credential against exports, logs and casual reads
of the system parameter, not against someone with full database access
(see docs/DECISIONS.md, D-T05).
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

PREFIX = "enc:v1:"
_SALT = b"credit_card_management/api-key/v1"


def _fernet(secret):
    if not secret:
        raise ValueError("Missing encryption secret")
    digest = hashlib.sha256(_SALT + secret.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(value, secret):
    """Return the encrypted, prefixed token for ``value`` (empty stays empty)."""
    if not value:
        return ""
    return PREFIX + _fernet(secret).encrypt(value.encode()).decode()


def decrypt(token, secret):
    """Return the clear value of ``token``; empty string if it cannot be read."""
    if not token or not token.startswith(PREFIX):
        return ""
    try:
        return _fernet(secret).decrypt(token[len(PREFIX):].encode()).decode()
    except (InvalidToken, ValueError):
        return ""


def mask(value):
    """Masked representation that never reveals more than the last 4 chars."""
    if not value:
        return ""
    return "••••" + value[-4:] if len(value) > 8 else "••••"
