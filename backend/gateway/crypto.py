"""
Shared symmetric-encryption helper (Fernet / AES-256).

Used both by the PII gateway (token mapping storage) and for encrypting data-source
credentials at rest. Lives separately from `gateway.pii` so callers that only need
encryption don't pull in the heavy Presidio / spaCy NLP engine.
"""
import base64
import hashlib
import json
import logging
from functools import lru_cache
from typing import Any, Dict

from cryptography.fernet import Fernet

from config import settings

logger = logging.getLogger(__name__)

# Marker used to wrap an encrypted JSON blob so it can still be stored in a JSONB
# column without a schema change: {"_enc": "<fernet-ciphertext>"}.
ENC_FIELD = "_enc"


@lru_cache
def get_fernet() -> Fernet:
    """Build a Fernet instance from the configured AES key.

    Accepts either a valid 32-byte url-safe base64 Fernet key or any arbitrary
    string (which is hashed to a valid key). Falls back to a generated ephemeral
    key only outside production.
    """
    enc_key = settings.aes_encryption_key
    if not enc_key:
        if settings.is_production:
            raise RuntimeError("AES_ENCRYPTION_KEY must be set in production.")
        logger.warning("AES_ENCRYPTION_KEY not set; generating an ephemeral key (dev only).")
        return Fernet(Fernet.generate_key())

    try:
        return Fernet(enc_key.encode())
    except Exception:
        # User supplied a non-Fernet string; derive a deterministic valid key.
        derived = base64.urlsafe_b64encode(hashlib.sha256(enc_key.encode()).digest())
        return Fernet(derived)


def encrypt_str(value: str) -> str:
    return get_fernet().encrypt(value.encode()).decode()


def decrypt_str(token_value: str) -> str:
    return get_fernet().decrypt(token_value.encode()).decode()


def encrypt_json(data: Dict[str, Any]) -> Dict[str, str]:
    """Encrypt a dict into a JSONB-storable envelope: {"_enc": "<ciphertext>"}."""
    return {ENC_FIELD: encrypt_str(json.dumps(data))}


def decrypt_json(stored: Any) -> Dict[str, Any]:
    """Reverse of `encrypt_json`. Transparently passes through legacy plaintext
    dicts that were stored before encryption was introduced."""
    if isinstance(stored, dict) and ENC_FIELD in stored:
        return json.loads(decrypt_str(stored[ENC_FIELD]))
    return stored or {}
