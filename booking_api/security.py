"""Django 请求边界：同源校验、JSON 错误格式和浏览器安全响应头。"""

from __future__ import annotations

import logging
import re
import sqlite3
from urllib.parse import urlsplit

from django.contrib.sessions.middleware import SessionMiddleware
from django.core.exceptions import DisallowedHost, RequestDataTooBig
from django.db import DatabaseError as DjangoDatabaseError
from django.http import JsonResponse
from django.middleware.csrf import CsrfViewMiddleware

from campus_booking.errors import AppError

LOGGER = logging.getLogger(__name__)
MUTATING = frozenset({"POST", "PATCH", "PUT", "DELETE"})
MAX_BODY_BYTES = 64 * 1024


def remove_private(value):
    """禁止响应意外夹带内部密码字段，演示账号接口为明确的例外。"""
    if isinstance(value, dict):
        return {key: remove_private(item) for key, item in value.items()
                if key not in {"password_hash", "password", "session_token", "password_fingerprint"}}
    if isinstance(value, (list, tuple)):
        return [remove_private(item) for item in value]
    return value


def success(data, status=200, *, public_credentials=False):
    return JsonResponse({"data": data if public_credentials else remove_private(data)}, status=status,
                        json_dumps_params={"ensure_ascii": False, "allow_nan": False})


def failure(status, code, message):
    return JsonResponse({"error": {"code": code, "message": message}}, status=status)


def exception_response(exc):
    if isinstance(exc, AppError):
        return failure(exc.status, exc.code, exc.message)
    if isinstance(exc, RequestDataTooBig):
        return failure(413, "BODY_TOO_LARGE", "The request is too large.")
    if isinstance(exc, DisallowedHost):
        return failure(403, "INVALID_HOST", "This request host is not allowed.")
    if isinstance(exc, sqlite3.IntegrityError):
        raw = str(exc)
        code = raw if re.fullmatch(r"[A-Z_]{3,80}", raw) else "DATA_CONFLICT"
        return failure(409, code, "This change conflicts with an existing record or a database rule.")
    if isinstance(exc, (sqlite3.OperationalError, DjangoDatabaseError)):
        LOGGER.warning("Database operation failed; client received a generic response.")
        return failure(503, "DATABASE_BUSY", "The database is temporarily unavailable. Please try again.")
    LOGGER.error("Unhandled request error", exc_info=(type(exc), exc, exc.__traceback__))
    return failure(500, "INTERNAL_ERROR", "The request could not be completed. Please try again.")


def validate_origin(request):
    """登录也执行来源校验；JSON-only 登录不能被跨域 HTML 表单提交。"""
    if request.META.get("HTTP_SEC_FETCH_SITE") == "cross-site":
        raise AppError(403, "ORIGIN_FORBIDDEN", "Cross-site requests are not allowed.")
    origin = request.META.get("HTTP_ORIGIN")
    if not origin:
        return  # 无 Origin 的本地脚本仍需通过 JSON 和已认证写请求的 CSRF 校验。
    try:
        given = urlsplit(origin)
        expected = urlsplit(request.scheme + "://" + request.get_host())
        given_port = given.port or (443 if given.scheme == "https" else 80)
        expected_port = expected.port or (443 if expected.scheme == "https" else 80)
        valid = (given.scheme, given.hostname, given_port) == (expected.scheme, expected.hostname, expected_port)
        valid = valid and not (given.path or given.query or given.fragment or given.username or given.password)
    except ValueError:
        valid = False
    if not valid:
        raise AppError(403, "ORIGIN_FORBIDDEN", "Cross-origin requests are not allowed.")


class RequestSecurityMiddleware:
    """统一响应头，确保 Django 视图异常仍符合已有前端错误契约。"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            request.get_host()  # 使用 Django ALLOWED_HOSTS，避免 Host 头绕过。
            if request.method in MUTATING:
                validate_origin(request)
            response = self.get_response(request)
        except Exception as exc:
            response = exception_response(exc)
        response["Cache-Control"] = "no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["X-Frame-Options"] = "DENY"
        response["Referrer-Policy"] = "same-origin"
        response["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        if request.method == "HEAD" and not response.streaming:
            response["Content-Length"] = str(len(response.content))
            response.content = b""
        return response

    def process_exception(self, request, exception):
        return exception_response(exception)


class CampusCsrfViewMiddleware(CsrfViewMiddleware):
    """已登录写请求使用 Django CSRF；未登录 API 保留 401 的接口约定。"""

    def process_request(self, request):
        try:
            return super().process_request(request)
        except Exception as exc:
            return exception_response(exc)

    def process_view(self, request, callback, callback_args, callback_kwargs):
        if (request.path.startswith("/api/") and request.method in MUTATING
                and not getattr(callback, "csrf_exempt", False)):
            from .authentication import authenticate
            from .runtime import get_runtime
            try:
                request.campus_actor = authenticate(request, get_runtime())
            except Exception as exc:
                return exception_response(exc)
        try:
            return super().process_view(request, callback, callback_args, callback_kwargs)
        except Exception as exc:
            return exception_response(exc)


class CampusSessionMiddleware(SessionMiddleware):
    """会话读写错误保持 JSON 格式，不经过 Django 的调试 HTML 页面。"""

    def process_request(self, request):
        try:
            return super().process_request(request)
        except Exception as exc:
            return exception_response(exc)

    def process_response(self, request, response):
        try:
            return super().process_response(request, response)
        except Exception as exc:
            return exception_response(exc)


def csrf_failure(request, reason=""):
    # Django 的详细 reason 可能包含 Origin 等内部上下文，不发送给客户端。
    return failure(403, "CSRF_FAILED", "Your security token is missing or expired. Refresh and try again.")


def not_found(request, exception=None):
    return failure(404, "NOT_FOUND", "This endpoint does not exist.")


def server_error(request):
    return failure(500, "INTERNAL_ERROR", "The request could not be completed. Please try again.")
