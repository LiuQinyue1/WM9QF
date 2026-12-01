"""原有密码格式适配器；Django 会话认证位于 booking_api/authentication.py。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from .errors import AppError

try:
    from argon2 import PasswordHasher as Argon2Hasher
    from argon2.exceptions import InvalidHashError, VerificationError
except ImportError:  # 可选依赖缺失时仍然可以安全地运行本地原型。
    Argon2Hasher = None

_ARGON2 = Argon2Hasher(time_cost=3, memory_cost=65536, parallelism=2) if Argon2Hasher else None
PASSWORD_BACKEND = "Argon2id" if _ARGON2 else "scrypt"


def _password_bytes(password: str) -> bytes:
    if not isinstance(password, str) or not 10 <= len(password) <= 256:
        raise AppError(422, "INVALID_PASSWORD", "Use a password between 10 and 256 characters.")
    return password.encode("utf-8")


def hash_password(password: str) -> str:
    """仅使用成熟库提供的 Argon2id 或标准库 scrypt，不自行设计加密。"""
    raw = _password_bytes(password)
    if _ARGON2:
        return _ARGON2.hash(password)
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(raw, salt=salt, n=32768, r=8, p=1, dklen=32, maxmem=64 * 1024 * 1024)
    return "$scrypt$32768$8$1$" + base64.b64encode(salt).decode("ascii") + "$" + base64.b64encode(digest).decode("ascii")


def verify_password(password: str, encoded: str) -> bool:
    if not isinstance(password, str) or not isinstance(encoded, str) or len(password) > 256:
        return False
    if encoded.startswith("$argon2"):
        if not _ARGON2:
            return False
        try:
            return bool(_ARGON2.verify(encoded, password))
        except (VerificationError, InvalidHashError, ValueError):
            return False
    try:
        prefix, algorithm, n, r, p, salt_text, digest_text = encoded.split("$")
        if prefix or algorithm != "scrypt" or (int(n), int(r), int(p)) != (32768, 8, 1):
            return False
        salt = base64.b64decode(salt_text, validate=True)
        expected = base64.b64decode(digest_text, validate=True)
        if len(salt) != 16 or len(expected) != 32:
            return False
        digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=32768, r=8, p=1,
                                dklen=32, maxmem=64 * 1024 * 1024)
        return hmac.compare_digest(digest, expected)
    except (ValueError, TypeError):
        return False
