"""Use a mature AES-GCM implementation for authenticated field encryption; keep indexing keys separate from encryption keys."""

import base64
import hashlib
import hmac
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

PREFIX = b"cb2:"
AAD = b"campusbooking:v2:encrypted-field"


class DataEncryptionError(Exception):
    """In the event of corrupted data or an incorrect key, the read operation must be aborted; it must not fall back to plaintext."""


def _key(value):
    try:
        key = base64.b64decode(value, altchars=b"-_", validate=True)
    except (ValueError, TypeError) as error:
        raise ImproperlyConfigured("Encryption keys must be URL-safe base64 values.") from error
    if len(key) != 32:
        raise ImproperlyConfigured("Encryption keys must contain exactly 32 bytes.")
    return key


def encrypt(value):
    if not isinstance(value, bytes):
        raise TypeError("encrypt requires bytes")
    keys = settings.FIELD_ENCRYPTION_KEYS
    if not keys:
        raise ImproperlyConfigured("At least one field encryption key is required.")
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(_key(keys[0])).encrypt(nonce, value, AAD)
    return PREFIX + base64.urlsafe_b64encode(nonce + ciphertext)


def decrypt(value):
    value = bytes(value)
    if not value.startswith(PREFIX):
        raise DataEncryptionError("Encrypted data could not be read.")
    try:
        payload = base64.b64decode(value[len(PREFIX) :], altchars=b"-_", validate=True)
    except (ValueError, TypeError) as error:
        raise DataEncryptionError("Encrypted data could not be read.") from error
    if len(payload) < 28:
        raise DataEncryptionError("Encrypted data could not be read.")
    # The first key is used for encryption (writing), while the remaining keys are used solely for decrypting (reading) historical ciphertext during the key rotation period.
    for key in settings.FIELD_ENCRYPTION_KEYS:
        try:
            return AESGCM(_key(key)).decrypt(payload[:12], payload[12:], AAD)
        except InvalidTag:
            continue
    raise DataEncryptionError("Encrypted data could not be read.")


def keyed_digest(value, namespace):
    """Authentication Summary: The request payload must not have its casing altered or its whitespace removed."""
    if not isinstance(value, str) or not isinstance(namespace, str):
        raise TypeError("Index input and namespace must be strings")
    raw = namespace.encode("utf-8") + b"\0" + value.encode("utf-8")
    return hmac.new(_key(settings.INDEX_KEY), raw, hashlib.sha256).hexdigest()


def blind_index(value, namespace):
    """Used exclusively for email addresses and card-swipe identifiers that are explicitly case-insensitive."""
    if not isinstance(value, str):
        raise TypeError("Index input must be a string")
    return keyed_digest(value.strip().casefold(), namespace)
