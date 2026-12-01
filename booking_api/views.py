"""Django HTTP 适配层：解析请求、认证与序列化，业务规则交给服务。"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, unquote

from django.conf import settings
from django.http import HttpResponse
from django.middleware.csrf import get_token
from django.views.decorators.csrf import csrf_exempt

from campus_booking.auth import hash_password
from campus_booking.demo import demo_accounts
from campus_booking.errors import AppError

from . import authentication
from .runtime import get_runtime
from .security import MAX_BODY_BYTES, MUTATING, success

COLLECTIONS = {
    "resources": ("resources", "create_resource", "update_resource", "delete_resource"),
    "bookings": ("bookings", "create_booking", "update_booking", "delete_booking"),
    "users": ("users", "create_user", "update_user", "delete_user"),
    "course-sessions": ("course_sessions", "create_course_session", "update_course_session", "delete_course_session"),
}
MIME_TYPES = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
    ".ico": "image/x-icon", ".woff2": "font/woff2", ".json": "application/json; charset=utf-8",
}


def body(request, required=False):
    try:
        size = int(request.META.get("CONTENT_LENGTH") or 0)
    except (ValueError, TypeError):
        raise AppError(400, "INVALID_BODY", "Invalid request length.") from None
    if size < 0:
        raise AppError(400, "INVALID_BODY", "Invalid request length.")
    if size > MAX_BODY_BYTES:
        raise AppError(413, "BODY_TOO_LARGE", "The request is too large.")
    content_type = request.META.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
    if (size or required) and content_type != "application/json":
        raise AppError(415, "JSON_REQUIRED", "Send the request as application/json.")
    if not size:
        if required:
            raise AppError(400, "INVALID_JSON", "A JSON object is required.")
        return {}
    try:
        raw = request.body
        if len(raw) != size:
            raise ValueError
        result = json.loads(raw.decode("utf-8"))
        # 同时拒绝 NaN、Infinity 和孤立代理码点，防止进入 SQLite/响应编码器。
        json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, UnicodeError, RecursionError):
        raise AppError(400, "INVALID_JSON", "The request must contain valid JSON.") from None
    if not isinstance(result, dict):
        raise AppError(422, "INVALID_BODY", "The request must contain a JSON object.")
    if "password_hash" in result:
        raise AppError(422, "HASH_NOT_ACCEPTED", "Submit a password, not a password hash.")
    return result


def params(request):
    try:
        parsed = parse_qs(request.META.get("QUERY_STRING", ""), keep_blank_values=True, max_num_fields=30)
    except ValueError:
        raise AppError(422, "INVALID_QUERY", "The query contains too many fields.") from None
    if any(len(values) != 1 for values in parsed.values()):
        raise AppError(422, "INVALID_QUERY", "Provide each query parameter only once.")
    return {key: values[0] for key, values in parsed.items()}


def require_method(request, *methods):
    if request.method not in methods:
        raise AppError(405, "METHOD_NOT_ALLOWED", "This request method is not supported.")


def actor(request, runtime):
    # CSRF 中间件已验证过写请求，GET 则在此验证；权限始终来自当前数据库。
    cached = getattr(request, "campus_actor", None)
    return cached if cached is not None else authentication.authenticate(request, runtime)


def health(request):
    require_method(request, "GET", "HEAD")
    return success({"status": "ok", "demo_mode": get_runtime().demo_mode})


def public_config(request):
    require_method(request, "GET", "HEAD")
    runtime = get_runtime()
    config = {"demo_mode": runtime.demo_mode}
    if runtime.demo_mode:
        config["demo_accounts"] = demo_accounts()
    return success(config, public_credentials=runtime.demo_mode)


@csrf_exempt
def login(request):
    # 兼容现有前端首次登录：尚无 CSRF token，由全局同源校验和 JSON-only 保护。
    require_method(request, "POST")
    data = body(request, required=True)
    return success(authentication.login(request, get_runtime(), data.get("identifier"), data.get("password")))


def me(request):
    require_method(request, "GET", "HEAD")
    user = actor(request, get_runtime())
    return success({"user": user, "csrf_token": get_token(request)})


def logout(request):
    require_method(request, "POST")
    actor(request, get_runtime())
    body(request)
    return success(authentication.logout(request))


def read_service(request, operation):
    runtime = get_runtime()
    user = actor(request, runtime)
    require_method(request, "GET", "HEAD")
    query = params(request)
    result = runtime.service.catalog(user) if operation == "catalog" else getattr(runtime.service, operation)(user, query)
    return success(result)


def collection(request, collection, identifier=None, action=None):
    runtime = get_runtime()
    user = actor(request, runtime)
    query = params(request)
    data = body(request) if request.method in MUTATING else {}
    if identifier is not None and (len(identifier) > 19 or int(identifier) > 9223372036854775807):
        raise AppError(422, "INVALID_ID", "The record identifier is invalid.")
    item_id = int(identifier) if identifier else None
    if action:
        if collection != "bookings" or item_id is None:
            raise AppError(405, "METHOD_NOT_ALLOWED", "This request method is not supported.")
        require_method(request, "POST")
        return success(runtime.service.booking_action(user, item_id, action))
    list_name, create_name, update_name, delete_name = COLLECTIONS[collection]
    if collection == "users" and request.method in {"POST", "PATCH"}:
        if not user.get("is_admin"):
            raise AppError(403, "ADMIN_REQUIRED", "Only administrators can manage users.")
        if request.method == "POST" and "password" not in data:
            raise AppError(422, "PASSWORD_REQUIRED", "A password is required for the new user.")
        if "password" in data:
            password = data.pop("password")
            if not (password == "" and request.method == "PATCH"):
                data["password_hash"] = hash_password(password)
    if item_id is None and request.method in {"GET", "HEAD"}:
        return success(getattr(runtime.service, list_name)(user, query))
    if item_id is None and request.method == "POST":
        return success(getattr(runtime.service, create_name)(user, data), status=201)
    if item_id is not None and request.method == "PATCH":
        # 密码指纹每次认证重新比对，更新密码后所有旧会话立即无法再访问。
        return success(getattr(runtime.service, update_name)(user, item_id, data))
    if item_id is not None and request.method == "DELETE":
        result = getattr(runtime.service, delete_name)(user, item_id)
        return success(result if result is not None else {"deleted": True})
    raise AppError(405, "METHOD_NOT_ALLOWED", "This request method is not supported.")


def api_not_found(request, path=""):
    actor(request, get_runtime())
    raise AppError(404, "NOT_FOUND", "This endpoint does not exist.")


def existing_web(request, path=""):
    """仅提供已有前端文件；后端替换包可以不含 web 目录。"""
    require_method(request, "GET", "HEAD")
    configured = getattr(settings, "CAMPUS_WEB_ROOT", None)
    decoded = unquote(path)
    if not configured or "\x00" in decoded or "\\" in decoded or ".." in decoded.split("/"):
        raise AppError(404, "NOT_FOUND", "This page does not exist.")
    root = Path(configured).resolve()
    target = (root / (decoded or "index.html")).resolve()
    if not target.is_relative_to(root) or target.suffix.lower() not in MIME_TYPES or not target.is_file():
        raise AppError(404, "NOT_FOUND", "This page does not exist.")
    return HttpResponse(target.read_bytes(), content_type=MIME_TYPES[target.suffix.lower()])
