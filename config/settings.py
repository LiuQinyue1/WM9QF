"""Django 配置：保留现有业务库，单独存放 Django 会话表。"""
from pathlib import Path
import os
import secrets

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    if value.lower() not in {"0", "1", "false", "true", "no", "yes"}:
        raise ImproperlyConfigured(f"{name} must be true or false.")
    return value.lower() in {"1", "true", "yes"}


DEBUG = env_bool("DJANGO_DEBUG", True)
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("Set DJANGO_SECRET_KEY before disabling DJANGO_DEBUG.")
    # 本地随机密钥只生成一次，重启不会使已有签名会话失效。不要提交此文件。
    secret_path = BASE_DIR / "data" / ".django-secret-key"
    secret_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with secret_path.open("x", encoding="ascii") as stream:
            stream.write(secrets.token_urlsafe(64))
    except FileExistsError:
        pass
    SECRET_KEY = secret_path.read_text(encoding="ascii").strip()
    if not SECRET_KEY:
        raise ImproperlyConfigured("The local Django secret key file is empty.")

ALLOWED_HOSTS = [item.strip() for item in os.environ.get(
    "DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost,[::1]"
).split(",") if item.strip()]
INSTALLED_APPS = ["django.contrib.sessions", "booking_api.apps.BookingApiConfig"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "booking_api.security.RequestSecurityMiddleware",
    "booking_api.security.CampusSessionMiddleware",
    "booking_api.security.CampusCsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

session_database = Path(os.environ.get("DJANGO_DATABASE_PATH", BASE_DIR / "data" / "django.sqlite")).expanduser().resolve()
session_database.parent.mkdir(parents=True, exist_ok=True)
DATABASES = {"default": {
    "ENGINE": "django.db.backends.sqlite3",
    "NAME": session_database,
    "OPTIONS": {"timeout": 5},
}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Europe/London"
USE_I18N = True
USE_TZ = True

SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_NAME = "campus_session"
SESSION_COOKIE_AGE = 8 * 60 * 60
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Strict"
SESSION_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", not DEBUG)
SESSION_SAVE_EVERY_REQUEST = False
CSRF_USE_SESSIONS = True
CSRF_HEADER_NAME = "HTTP_X_CSRF_TOKEN"
CSRF_FAILURE_VIEW = "booking_api.security.csrf_failure"
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
DATA_UPLOAD_MAX_MEMORY_SIZE = 64 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 30
APPEND_SLASH = False

# 会话库与业务库分离，避免初始化时误判原始表结构。
explicit_business_database = os.environ.get("CAMPUS_DATABASE_PATH")
CAMPUS_DATABASE_PATH = Path(explicit_business_database or BASE_DIR / "data" / "demo.sqlite").expanduser().resolve()
CAMPUS_DEMO = env_bool("CAMPUS_DEMO", not bool(explicit_business_database))
if CAMPUS_DATABASE_PATH == session_database:
    raise ImproperlyConfigured("CAMPUS_DATABASE_PATH and DJANGO_DATABASE_PATH must be different files.")

# 只复用已有前端；部署纯 API 时设置为空字符串即可。
web_root = os.environ.get("CAMPUS_WEB_ROOT")
CAMPUS_WEB_ROOT = (BASE_DIR / "web") if web_root is None else (Path(web_root).expanduser().resolve() if web_root else None)

# 本地演示使用进程内限流；多进程部署需共享缓存和原子计数器。
CACHES = {"default": {
    "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    "LOCATION": "campus-booking-login",
    "TIMEOUT": 300,
    "OPTIONS": {"MAX_ENTRIES": 10000},
}}
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
