"""Symmetric encryption helpers for org integration credentials at rest."""

import base64
import hashlib
import json
import logging

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)


def _derive_fernet(secret: str) -> Fernet:
    """Derive a valid 32-byte urlsafe base64 Fernet key from any configured secret."""
    if secret:
        try:
            return Fernet(secret.encode("utf-8"))
        except Exception:
            digest = hashlib.sha256(secret.encode("utf-8")).digest()
            return Fernet(base64.urlsafe_b64encode(digest))
    logger.warning("CREDENTIAL_ENCRYPTION_KEY unset; using ephemeral dev key")
    return Fernet(Fernet.generate_key())


class CredentialCipher:
    """Encrypts and decrypts credential dictionaries without leaking plaintext to DB."""

    def __init__(self, secret: str) -> None:
        self._fernet = _derive_fernet(secret)

    def encrypt_dict(self, data: dict[str, str]) -> dict[str, str]:
        if not data:
            return {}
        payload = json.dumps(data, sort_keys=True).encode("utf-8")
        token = self._fernet.encrypt(payload).decode("utf-8")
        return {"__encrypted__": token}

    def decrypt_dict(self, stored: dict[str, str]) -> dict[str, str]:
        if not stored:
            return {}
        token = stored.get("__encrypted__")
        if not token:
            return dict(stored)
        try:
            raw = self._fernet.decrypt(token.encode("utf-8"))
            decoded = json.loads(raw.decode("utf-8"))
            if isinstance(decoded, dict):
                return {str(k): str(v) for k, v in decoded.items()}
        except InvalidToken:
            logger.error("Failed to decrypt stored integration credentials")
        return {}
