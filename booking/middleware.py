"""Request boundary protections: CSRF validation, rate limiting, origin checks, and unified security error responses."""

import hashlib
import ipaddress
import logging
import threading
import time
from collections import OrderedDict
from functools import lru_cache
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.sessions.middleware import SessionMiddleware
from django.core.exceptions import DisallowedHost, RequestDataTooBig, ValidationError
from django.db import DatabaseError, IntegrityError, OperationalError
from django.db.models.deletion import ProtectedError
from django.http import JsonResponse
from django.middleware.csrf import CsrfViewMiddleware
from django.utils.deprecation import MiddlewareMixin

from .errors import AppError

LOGGER = logging.getLogger(__name__)
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
_LIMIT_LOCK = threading.Lock()
_LOCAL_LIMITS = OrderedDict()
_RATE_SCRIPT = """
local n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return {n, redis.call('TTL', KEYS[1])}
"""


def success(data, status=200):
    return JsonResponse(
        {"data": data}, status=status, json_dumps_params={"ensure_ascii": False, "allow_nan": False}
    )


def failure(status, code, message):
    response = JsonResponse({"error": {"code": code, "message": message}}, status=status)
    response.campus_error_code = code
    return response


def error_response(error):
    if isinstance(error, AppError):
        return failure(error.status, error.code, error.message)
    if isinstance(error, RequestDataTooBig):
        return failure(413, "BODY_TOO_LARGE", "The request is too large.")
    if isinstance(error, DisallowedHost):
        return failure(403, "INVALID_HOST", "This request host is not allowed.")
    if isinstance(error, ProtectedError):
        return failure(409, "REFERENCE_CONFLICT", "This record is referenced by existing history.")
    if isinstance(error, IntegrityError):
        return failure(409, "DATA_CONFLICT", "The change conflicts with an existing record or reservation.")
    if isinstance(error, (OperationalError, DatabaseError)):
        from .observability import emit_event
        emit_event("database.unavailable", level=logging.WARNING, error_code="DATABASE_BUSY", exc_info=(type(error), error, error.__traceback__))
        return failure(
            503, "DATABASE_BUSY", "The database is temporarily unavailable. Retry with the same request key."
        )
    if isinstance(error, ValidationError):
        return failure(422, "INVALID_INPUT", "One or more values do not meet the validation rules.")
    from .observability import emit_event
    emit_event("application.unhandled_error", level=logging.ERROR, error_code="INTERNAL_ERROR", exc_info=(type(error), error, error.__traceback__))
    return failure(500, "INTERNAL_ERROR", "The request could not be completed.")


@lru_cache(maxsize=4)
def _redis(url):
    import redis

    return redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1, decode_responses=True)


def limit(key, maximum, seconds):
    """Atomically update counters and expiration in Redis; local fallback is intended only for single-process demonstrations."""
    if not getattr(settings, "RATE_LIMITS_ENABLED", True):
        return
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    redis_url = getattr(settings, "REDIS_URL", "")
    if redis_url:
        try:
            count, _ = _redis(redis_url).eval(_RATE_SCRIPT, 1, "campus:rate:" + digest, seconds)
        except Exception:
            raise AppError(
                503,
                "RATE_LIMIT_UNAVAILABLE",
                "Request protection is temporarily unavailable. Try again shortly.",
            ) from None
    else:
        if getattr(settings, "APP_PRODUCTION", False):
            raise AppError(503, "RATE_LIMIT_UNAVAILABLE", "Request protection is temporarily unavailable.")
        now = time.monotonic()
        with _LIMIT_LOCK:
            count, until = _LOCAL_LIMITS.get(digest, (0, now + seconds))
            if until <= now:
                count, until = 0, now + seconds
            count += 1
            _LOCAL_LIMITS[digest] = (count, until)
            _LOCAL_LIMITS.move_to_end(digest)
            if len(_LOCAL_LIMITS) > 10000:
                for old_key, (_, expiry) in list(_LOCAL_LIMITS.items()):
                    if expiry <= now:
                        _LOCAL_LIMITS.pop(old_key, None)
                if len(_LOCAL_LIMITS) > 10000:
                    # Do not evict active counters; otherwise an attacker could rotate accounts to reset rate-limit quotas.
                    _LOCAL_LIMITS.pop(digest, None)
                    raise AppError(503, "RATE_LIMIT_UNAVAILABLE", "Request protection is temporarily busy.")
    if count > maximum:
        raise AppError(429, "RATE_LIMITED", "Too many requests. Try again after the rate-limit window.")


def clear_local_limits():
    """Testing the clearing of local counters; does not affect the production shared cache."""
    with _LIMIT_LOCK:
        _LOCAL_LIMITS.clear()


def client_ip(request):
    address = request.META.get("REMOTE_ADDR", "unknown")
    if not getattr(settings, "TRUST_PROXY_HEADERS", False):
        return address
    trusted = getattr(settings, "TRUSTED_PROXY_IPS", ["127.0.0.1", "::1"])
    try:
        networks = [ipaddress.ip_network(item) for item in trusted]
        is_trusted = lambda value: any(ipaddress.ip_address(value) in net for net in networks)
        if is_trusted(address):
            hops = [
                item.strip()
                for item in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")
                if item.strip()
            ]
            for hop in reversed(hops):
                if not is_trusted(hop):
                    return str(ipaddress.ip_address(hop))
    except ValueError:
        pass
    return address


def login_limits(request, identifier):
    window = getattr(settings, "LOGIN_RATE_WINDOW", 300)
    maximum = getattr(settings, "LOGIN_RATE_LIMIT", 8)
    limit("login:ip:" + client_ip(request), maximum * 4, window)
    # Account-level limits are independent of IP addresses, preventing unlimited attempts by switching IPs.
    limit("login:account:" + identifier.strip().casefold(), maximum, window)


def password_change_limits(request, user_id):
    """Rate-limit verification of the current password as well, preventing abuse of the password-change endpoint to bypass login limits."""
    window = getattr(settings, "LOGIN_RATE_WINDOW", 300)
    maximum = getattr(settings, "LOGIN_RATE_LIMIT", 8)
    limit("password-change:ip:" + client_ip(request), maximum * 4, window)
    limit("password-change:user:" + str(user_id), maximum, window)


def validate_origin(request):
    if request.META.get("HTTP_SEC_FETCH_SITE") == "cross-site":
        raise AppError(403, "ORIGIN_FORBIDDEN", "Cross-site requests are not allowed.")
    origin = request.META.get("HTTP_ORIGIN")
    if not origin:
        return
    try:
        given, expected = urlsplit(origin), urlsplit(request.scheme + "://" + request.get_host())
        parts = lambda value: (
            value.scheme,
            value.hostname,
            value.port or (443 if value.scheme == "https" else 80),
        )
        valid = parts(given) == parts(expected)
        valid = valid and not (
            given.path or given.query or given.fragment or given.username or given.password
        )
    except ValueError:
        valid = False
    if not valid:
        raise AppError(403, "ORIGIN_FORBIDDEN", "Cross-origin requests are not allowed.")


class TrustedProxyMiddleware(MiddlewareMixin):
    """Must run before SecurityMiddleware; untrusted entry points must not be allowed to spoof HTTPS."""

    def process_request(self, request):
        trusted = False
        if getattr(settings, "TRUST_PROXY_HEADERS", False):
            try:
                address = ipaddress.ip_address(request.META.get("REMOTE_ADDR", ""))
                trusted = any(address in ipaddress.ip_network(item) for item in settings.TRUSTED_PROXY_IPS)
            except ValueError:
                pass
        if not trusted:
            for name in ("HTTP_X_FORWARDED_PROTO", "HTTP_X_FORWARDED_FOR", "HTTP_X_FORWARDED_HOST"):
                request.META.pop(name, None)
        elif request.META.get("HTTP_X_FORWARDED_PROTO") not in {None, "http", "https"}:
            request.META.pop("HTTP_X_FORWARDED_PROTO", None)


class ApiMiddleware(MiddlewareMixin):
    def process_request(self, request):
        try:
            request.get_host()
            for segment in request.path.split("/"):
                if (
                    segment.isascii()
                    and segment.isdecimal()
                    and (len(segment) > 19 or not 1 <= int(segment) <= 9223372036854775807)
                ):
                    raise AppError(422, "INVALID_ID", "The record identifier is outside the supported range.")
            if request.method in UNSAFE:
                validate_origin(request)
            size = int(request.META.get("CONTENT_LENGTH") or 0)
            maximum = 3 * 1024 * 1024 if request.path == "/api/evidence" else 64 * 1024
            if size < 0:
                raise AppError(400, "INVALID_BODY", "Invalid request length.")
            if size > maximum:
                raise AppError(413, "BODY_TOO_LARGE", "The request is too large.")
        except (TypeError, ValueError):
            return failure(400, "INVALID_BODY", "Invalid request length.")
        except Exception as error:
            return error_response(error)

    def process_view(self, request, callback, callback_args, callback_kwargs):
        if not request.path.startswith("/api/"):
            return None
        try:
            user = request.user
            if user.is_authenticated:
                maximum = getattr(settings, "API_RATE_LIMIT", 600)
                key = "api:user:" + str(user.pk)
            else:
                maximum = getattr(settings, "ANON_RATE_LIMIT", 60)
                key = "api:ip:" + client_ip(request)
            limit(key, maximum, getattr(settings, "API_RATE_WINDOW", 60))
            if user.is_authenticated and getattr(user, "must_change_password", False):
                allowed = {
                    "/api/auth/csrf", "/api/auth/me", "/api/auth/logout", "/api/auth/change-password",
                    "/api/health", "/api/public-config",
                }
                if request.path not in allowed:
                    raise AppError(
                        403, "PASSWORD_CHANGE_REQUIRED", "Change your temporary password before using the system."
                    )
        except Exception as error:
            return error_response(error)

    def process_exception(self, request, exception):
        return error_response(exception)

    def process_response(self, request, response):
        response["Cache-Control"] = "no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["X-Frame-Options"] = "DENY"
        response["Referrer-Policy"] = "same-origin"
        response["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response["Content-Security-Policy"] = (
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        )
        if getattr(response, "campus_frontend_document", False):
            # The static frontend does not require inline JavaScript/CSS and must not access third-party services.
            response["Content-Security-Policy"] = (
                "default-src 'none'; script-src 'self'; style-src 'self'; "
                "connect-src 'self'; img-src 'self' data:; font-src 'self'; "
                "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
            )
        if response.status_code == 429:
            response["Retry-After"] = str(
                getattr(settings, "LOGIN_RATE_WINDOW", 300)
                if request.path in {"/api/auth/login", "/api/auth/change-password"}
                else getattr(settings, "API_RATE_WINDOW", 60)
            )
        return response


class SafeSessionMiddleware(SessionMiddleware):
    def process_request(self, request):
        try:
            return super().process_request(request)
        except Exception as error:
            return error_response(error)

    def process_response(self, request, response):
        try:
            return super().process_response(request, response)
        except Exception as error:
            return error_response(error)


class SafeCsrfMiddleware(CsrfViewMiddleware):
    def process_request(self, request):
        try:
            return super().process_request(request)
        except Exception as error:
            return error_response(error)

    def process_view(self, request, callback, callback_args, callback_kwargs):
        try:
            if (
                request.path.startswith("/api/")
                and request.method in UNSAFE
                and request.path != "/api/auth/login"
                and not request.user.is_authenticated
            ):
                return failure(401, "AUTH_REQUIRED", "Please sign in to continue.")
            return super().process_view(request, callback, callback_args, callback_kwargs)
        except Exception as error:
            return error_response(error)


def csrf_failure(request, reason=""):
    return failure(
        403, "CSRF_FAILED", "The security token is missing or expired. Fetch a new token and try again."
    )


def not_found(request, exception=None):
    return failure(404, "NOT_FOUND", "This endpoint does not exist.")


def server_error(request):
    return failure(500, "INTERNAL_ERROR", "The request could not be completed.")
