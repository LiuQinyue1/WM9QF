"""Explicitly provide a frontend entry point and static files; do not rely on `DEBUG` mode or a development static server."""

from pathlib import Path

from django.http import FileResponse

from booking.middleware import failure

FRONTEND_DIR = Path(__file__).resolve().parent

# Only these specific filenames are accepted; it is not possible to read databases, secret keys, or other source code via URL.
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
    # Only this trusted HTML entry point allows the loading of same-origin scripts; the API retains its original, strictest CSP.
    if response.status_code == 200:
        response.campus_frontend_document = True
    return response


def asset(request, filename):
    content_type = ASSET_TYPES.get(filename)
    if content_type is None:
        return failure(404, "NOT_FOUND", "The requested file does not exist.")
    return _file(request, FRONTEND_DIR / "static" / filename, content_type)
