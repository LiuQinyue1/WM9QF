"""既有账号通过 Django 数据库会话登录，不复制一套 auth_user 账号。"""

from __future__ import annotations

import hashlib
import secrets
import threading

from django.conf import settings
from django.core.cache import cache
from django.middleware.csrf import get_token, rotate_token
from django.utils.crypto import constant_time_compare, salted_hmac

from campus_booking.auth import hash_password, verify_password
from campus_booking.errors import AppError

SESSION_SECONDS = 8 * 60 * 60
_LOGIN_LOCK = threading.RLock()
_DUMMY_HASH = None


def _dummy_hash():
    global _DUMMY_HASH
    with _LOGIN_LOCK:
        if _DUMMY_HASH is None:
            _DUMMY_HASH = hash_password(secrets.token_urlsafe(24))
        return _DUMMY_HASH


def _fingerprint(runtime, user_id, encoded):
    # 数据库路径也参与绑定，切换业务库时不能复用另一库的登录状态。
    value = f"{runtime.db.path}|{user_id}|{encoded}"
    return salted_hmac("campus_booking.session", value, secret=settings.SECRET_KEY, algorithm="sha256").hexdigest()


def login(request, runtime, identifier, password):
    if not isinstance(identifier, str) or not identifier.strip() or len(identifier) > 254:
        raise AppError(422, "INVALID_LOGIN", "Enter your email or university ID and password.")
    if not isinstance(password, str) or len(password) > 256:
        raise AppError(422, "INVALID_LOGIN", "Enter your email or university ID and password.")
    now = float(runtime.clock())
    raw_key = str(runtime.db.path) + "|" + request.META.get("REMOTE_ADDR", "") + "|" + identifier.strip().casefold()
    attempt_key = "campus_login:" + hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    # 默认 LocMemCache 的锁与计数为单进程；多进程部署需要共享限流后端。
    with _LOGIN_LOCK:
        count, until = cache.get(attempt_key, (0, now + 300))
        if until <= now:
            count, until = 0, now + 300
        if count >= 8:
            raise AppError(429, "LOGIN_RATE_LIMIT", "Too many sign-in attempts. Please try again in five minutes.")
        cache.set(attempt_key, (count + 1, until), timeout=max(1, int(until - now)))
    credentials = runtime.service.get_credentials(identifier.strip())
    stored = credentials.get("password_hash") if credentials else _dummy_hash()
    if not verify_password(password, stored) or not credentials or not credentials.get("is_active"):
        raise AppError(401, "INVALID_CREDENTIALS", "The sign-in details are incorrect or this account is inactive.")
    user = runtime.service.get_user(credentials["user_id"])
    if not user or not user.get("is_active"):
        raise AppError(401, "INVALID_CREDENTIALS", "The sign-in details are incorrect or this account is inactive.")
    with _LOGIN_LOCK:
        cache.delete(attempt_key)
    # flush 删除旧会话而非复用客户端提供的会话编号，阻止会话固定。
    request.session.flush()
    request.session["campus_user_id"] = int(user["user_id"])
    request.session["campus_password_fingerprint"] = _fingerprint(runtime, user["user_id"], stored)
    request.session["campus_expires_at"] = now + SESSION_SECONDS
    request.session.set_expiry(SESSION_SECONDS)
    rotate_token(request)
    return {"user": user, "csrf_token": get_token(request)}


def authenticate(request, runtime):
    identifier = request.session.get("campus_user_id")
    expires_at = request.session.get("campus_expires_at", 0)
    if not isinstance(identifier, int) or isinstance(identifier, bool):
        raise AppError(401, "AUTH_REQUIRED", "Please sign in to continue.")
    if not isinstance(expires_at, (int, float)) or expires_at <= float(runtime.clock()):
        request.session.flush()
        raise AppError(401, "AUTH_REQUIRED", "Please sign in to continue.")
    user = runtime.service.get_user(identifier)
    with runtime.db.connection() as connection:
        row = connection.execute("SELECT password_hash FROM user_info WHERE user_id=?", (identifier,)).fetchone()
    fingerprint = request.session.get("campus_password_fingerprint", "")
    valid = (user and user.get("is_active") and row and isinstance(fingerprint, str)
             and constant_time_compare(fingerprint, _fingerprint(runtime, identifier, row[0])))
    if not valid:
        request.session.flush()
        raise AppError(401, "SESSION_REVOKED", "Your account is unavailable. Please sign in again.")
    return user


def logout(request):
    request.session.flush()
    return {"logged_out": True}
