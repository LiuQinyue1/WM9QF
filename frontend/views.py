"""显式提供前端入口和静态文件；不依赖 DEBUG 或开发静态服务器。"""

from pathlib import Path

from django.http import FileResponse

from booking.middleware import failure

FRONTEND_DIR = Path(__file__).resolve().parent

# 只接受这些确切文件名，不能通过 URL 读取数据库、密钥或其他源码。
ASSET_TYPES = {
    "app.js": "text/javascript; charset=utf-8",
    "core.js": "text/javascript; charset=utf-8",
    "admin.js": "text/javascript; charset=utf-8",
    "bookings.js": "text/javascript; charset=utf-8",
    "styles.css": "text/css; charset=utf-8",
}


def _file(request, filename, content_type):
    if request.method not in {"GET", "HEAD"}:
        response = failure(405, "METHOD_NOT_ALLOWED", "Use GET or HEAD to open this page.")
        response["Allow"] = "GET, HEAD"
        return response
    try:
        stream = filename.open("rb")
    except FileNotFoundError:
        return failure(404, "NOT_FOUND", "The requested file does not exist.")
    return FileResponse(stream, content_type=content_type)


def index(request):
    response = _file(request, FRONTEND_DIR / "index.html", "text/html; charset=utf-8")
    # 仅这一可信 HTML 入口允许加载同源脚本；API 保留原有最严格 CSP。
    if response.status_code == 200:
        response.campus_frontend_document = True
    return response


def asset(request, filename):
    content_type = ASSET_TYPES.get(filename)
    if content_type is None:
        return failure(404, "NOT_FOUND", "The requested file does not exist.")
    return _file(request, FRONTEND_DIR / "static" / filename, content_type)
