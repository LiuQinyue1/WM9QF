"""输出新的环境配置。请保存到受控位置，勿提交真实值。"""

import base64
import secrets

print("DJANGO_SECRET_KEY=" + secrets.token_urlsafe(64))
print("FIELD_ENCRYPTION_KEYS=" + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())
print("INDEX_KEY=" + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())
print("POSTGRES_PASSWORD=" + secrets.token_urlsafe(32))
print("REDIS_PASSWORD=" + secrets.token_urlsafe(32))
print("DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1")
