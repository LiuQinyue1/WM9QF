"""UTC backend configuration; refuses to start if secret keys, PostgreSQL, or Redis are missing in the production environment."""

import base64
import json
import os
import secrets
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("CAMPUS_DATA_DIR", BASE_DIR / "data")).resolve()


def flag(name, default=False):
    value = os.environ.get(name, str(default)).strip().lower()
    if value not in {"1", "0", "true", "false", "yes", "no"}:
        raise ImproperlyConfigured(f"{name} must be true or false.")
    return value in {"1", "true", "yes"}


APP_PRODUCTION = flag("APP_PRODUCTION")
DEBUG = flag("DJANGO_DEBUG", False)
if APP_PRODUCTION and DEBUG:
    raise ImproperlyConfigured("Production must not enable DJANGO_DEBUG.")

# Local keys must not be included in the code package; production keys must be provided via the environment or an external secret manager.
local_keys = {}
if not APP_PRODUCTION:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    key_file = DATA_DIR / ".local_keys.json"
    if not key_file.exists():
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=DATA_DIR, delete=False) as stream:
            temporary_key = Path(stream.name)
            temporary_key.chmod(0o600)
            json.dump(
                {
                    "secret": secrets.token_urlsafe(64),
                    "field": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
                    "index": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
                },
                stream,
            )
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary_key, key_file)
        except FileExistsError:
            pass  # Another process has completed initialization; retain its complete key file.
        finally:
            temporary_key.unlink()
    try:
        local_keys = json.loads(key_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ImproperlyConfigured("Cannot read local encryption keys.") from exc

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", local_keys.get("secret", ""))
FIELD_ENCRYPTION_KEYS = [
    key.strip()
    for key in os.environ.get("FIELD_ENCRYPTION_KEYS", local_keys.get("field", "")).split(",")
    if key.strip()
]
INDEX_KEY = os.environ.get("INDEX_KEY", local_keys.get("index", ""))
if len(SECRET_KEY) < 32 or not FIELD_ENCRYPTION_KEYS or not INDEX_KEY:
    raise ImproperlyConfigured("Provide DJANGO_SECRET_KEY, FIELD_ENCRYPTION_KEYS and INDEX_KEY.")
for encoded in [*FIELD_ENCRYPTION_KEYS, INDEX_KEY]:
    try:
        raw = base64.b64decode(encoded, altchars=b"-_", validate=True)
    except ValueError as exc:
        raise ImproperlyConfigured("Encryption keys must be URL-safe base64.") from exc
    if len(raw) != 32:
        raise ImproperlyConfigured("Each encryption/index key must contain 32 random bytes.")
if INDEX_KEY in FIELD_ENCRYPTION_KEYS:
    raise ImproperlyConfigured("INDEX_KEY must differ from field encryption keys.")

ALLOWED_HOSTS = [
    value.strip()
    for value in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]").split(",")
    if value.strip()
]
if APP_PRODUCTION and "*" in ALLOWED_HOSTS:
    raise ImproperlyConfigured("Do not allow all hosts in production.")

DATABASE_URL = os.environ.get("DATABASE_URL", "")
if DATABASE_URL:
    parsed = urlparse(DATABASE_URL)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.path.strip("/"):
        raise ImproperlyConfigured("DATABASE_URL must identify a PostgreSQL database.")
    options = {
        "connect_timeout": 5,
        "options": "-c lock_timeout=5000 -c statement_timeout=15000 -c idle_in_transaction_session_timeout=15000",
    }
    sslmode = parse_qs(parsed.query).get("sslmode", [None])[0]
    if sslmode:
        options["sslmode"] = sslmode
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(parsed.path.lstrip("/")),
            "USER": unquote(parsed.username or ""),
            "PASSWORD": unquote(parsed.password or ""),
            "HOST": parsed.hostname or "localhost",
            "PORT": parsed.port or 5432,
            "CONN_MAX_AGE": 60,
            "CONN_HEALTH_CHECKS": True,
            "OPTIONS": options,
        }
    }
else:
    if APP_PRODUCTION:
        raise ImproperlyConfigured("Production requires PostgreSQL DATABASE_URL.")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": Path(os.environ.get("SQLITE_PATH", DATA_DIR / "dev.sqlite3")).resolve(),
            "OPTIONS": {"timeout": 5, "transaction_mode": "IMMEDIATE"},
        }
    }

REDIS_URL = os.environ.get("REDIS_URL", "")
if APP_PRODUCTION and not REDIS_URL:
    raise ImproperlyConfigured("Production requires REDIS_URL for shared rate limiting.")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "booking.apps.BookingConfig",
]
MIDDLEWARE = [
    "booking.request_logging.RequestLoggingMiddleware",
    "booking.middleware.TrustedProxyMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "booking.middleware.ApiMiddleware",
    "booking.middleware.SafeSessionMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "booking.middleware.SafeCsrfMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
AUTH_USER_MODEL = "booking.User"
AUTHENTICATION_BACKENDS = ["booking.auth.UniversityBackend"]
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "booking.password_validation.PasswordLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ["username", "display_name", "first_name", "last_name", "email"]},
    },
]
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "en-gb"
TIME_ZONE = "UTC"
USE_TZ = True
APPEND_SLASH = False

SESSION_COOKIE_NAME = "campus_session"
SESSION_COOKIE_AGE = 8 * 60 * 60
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Strict"
SESSION_COOKIE_SECURE = flag("DJANGO_SECURE_COOKIES", APP_PRODUCTION)
CSRF_USE_SESSIONS = True
CSRF_HEADER_NAME = "HTTP_X_CSRF_TOKEN"
CSRF_FAILURE_VIEW = "booking.middleware.csrf_failure"
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
SECURE_SSL_REDIRECT = flag("DJANGO_HTTPS_ONLY", APP_PRODUCTION)
SECURE_HSTS_SECONDS = 31536000 if APP_PRODUCTION else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
if APP_PRODUCTION and (not SESSION_COOKIE_SECURE or not SECURE_SSL_REDIRECT):
    raise ImproperlyConfigured("Production requires HTTPS-only and Secure session cookies.")
TRUST_PROXY_HEADERS = flag("TRUST_PROXY_HEADERS")
TRUSTED_PROXY_IPS = [
    item.strip() for item in os.environ.get("TRUSTED_PROXY_IPS", "127.0.0.1,::1").split(",") if item.strip()
]
# Enable only at an isolated reverse-proxy ingress; the proxy must overwrite any incoming header of the same name submitted by the client.
if TRUST_PROXY_HEADERS:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

RATE_LIMITS_ENABLED = flag("RATE_LIMITS_ENABLED", True)
if APP_PRODUCTION and not RATE_LIMITS_ENABLED:
    raise ImproperlyConfigured("Production rate limiting cannot be disabled.")
API_RATE_LIMIT, API_RATE_WINDOW = 600, 60
ANON_RATE_LIMIT = 60
LOGIN_RATE_LIMIT, LOGIN_RATE_WINDOW = 8, 300
JSON_MAX_BYTES = 64 * 1024
REQUEST_MAX_BYTES = 3 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = REQUEST_MAX_BYTES
DATA_UPLOAD_MAX_NUMBER_FIELDS = 50
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
MAINTENANCE_MODE = flag("MAINTENANCE_MODE")
from booking.observability import make_logging_config

CAMPUS_LOG_TO_FILE = flag("CAMPUS_LOG_TO_FILE", True)
CAMPUS_LOG_DIR = Path(os.environ.get("CAMPUS_LOG_DIR", DATA_DIR / "logs")).resolve()
if CAMPUS_LOG_DIR.is_relative_to(BASE_DIR / "frontend"):
    raise ImproperlyConfigured("Log files must not be stored under frontend assets.")
CAMPUS_LOG_LEVEL = os.environ.get("CAMPUS_LOG_LEVEL", "INFO").upper()
if CAMPUS_LOG_LEVEL not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
    raise ImproperlyConfigured("CAMPUS_LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL.")
try:
    CAMPUS_LOG_MAX_BYTES = int(os.environ.get("CAMPUS_LOG_MAX_BYTES", "10485760"))
    CAMPUS_LOG_BACKUP_COUNT = int(os.environ.get("CAMPUS_LOG_BACKUP_COUNT", "5"))
except ValueError as exc:
    raise ImproperlyConfigured("Log rotation limits must be integers.") from exc
if not 65536 <= CAMPUS_LOG_MAX_BYTES <= 1073741824 or not 1 <= CAMPUS_LOG_BACKUP_COUNT <= 100:
    raise ImproperlyConfigured("Log size must be 64 KiB–1 GiB; backup count must be 1–100.")
LOGGING = make_logging_config(CAMPUS_LOG_DIR, CAMPUS_LOG_LEVEL, CAMPUS_LOG_TO_FILE,
                              CAMPUS_LOG_MAX_BYTES, CAMPUS_LOG_BACKUP_COUNT,
                              "production" if APP_PRODUCTION else "local")
