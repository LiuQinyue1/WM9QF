"""HTTP 请求关联与时延日志；从不采集正文、查询串、Cookie 或真实路径值。"""

import logging
import time
import uuid

from django.utils.deprecation import MiddlewareMixin

from .observability import capture_context, emit_event, request_context


class RequestLoggingMiddleware(MiddlewareMixin):
    # ASGI 由 Django 将整个边界适配到同一同步上下文，Token 不跨 Context 重置。
    async_capable = False

    def process_request(self, request):
        request.campus_request_id = uuid.uuid4().hex
        request._campus_log_started = time.perf_counter()
        method = request.method if request.method in {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"} else "OTHER"
        request._campus_log_token = request_context.set({"request_id": request.campus_request_id, "method": method, "route": "unmatched"})

    def process_view(self, request, callback, callback_args, callback_kwargs):
        fields = capture_context()
        match = getattr(request, "resolver_match", None)
        # 记录匹配模板；包括兜底 <path:path>，不含真实路径中的身份信息。
        fields["route"] = getattr(match, "route", None) or "/"
        user = getattr(request, "user", None)
        try:
            if user is not None and user.is_authenticated:
                fields["actor_id"] = user.pk
        except Exception:
            # 日志不抢先改变延迟认证/数据库故障的响应；由原中间件处理。
            pass
        request_context.set(fields)

    def process_response(self, request, response):
        token = getattr(request, "_campus_log_token", None)
        if token is None:
            return response
        try:
            response["X-Request-ID"] = request.campus_request_id
            # Django 可能在本边界返回后记录状态；只保留安全快照供其关联。
            request.campus_log_context = capture_context()
            status = response.status_code
            fields = {"status_code": status, "duration_ms": (time.perf_counter() - request._campus_log_started) * 1000,
                      "outcome": "failure" if status >= 400 else "success"}
            error_code = getattr(response, "campus_error_code", None)
            if error_code:
                fields["error_code"] = error_code
            emit_event("http.request", category="access", level=logging.ERROR if status >= 500 else logging.WARNING if status >= 400 else logging.INFO, **fields)
            if status in {401, 403, 429}:
                emit_event("security.request_denied", category="security", level=logging.WARNING, **fields)
        finally:
            request_context.reset(token)
            del request._campus_log_token
        return response
