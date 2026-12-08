"""Output the new environment configuration. Please save it to a secure, controlled location; do not commit the actual values."""

import base64
import secrets

print("DJANGO_SECRET_KEY=" + secrets.token_urlsafe(64))
print("FIELD_ENCRYPTION_KEYS=" + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())
print("INDEX_KEY=" + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())
print("POSTGRES_PASSWORD=" + secrets.token_urlsafe(32))
print("REDIS_PASSWORD=" + secrets.token_urlsafe(32))
print("DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1")
