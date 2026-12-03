"""事务内保存请求回执：重复提交返回原结果，载荷变化则拒绝。"""

import hashlib
import json
import re

from django.db import transaction

from .crypto import keyed_digest
from .errors import AppError
from .middleware import success
from .models import IdempotencyRecord, User

KEY_PATTERN = re.compile(r"[!-~]{8,128}\Z", re.ASCII)


def execute(request, operation, data, callback):
    key = request.headers.get("Idempotency-Key", "")
    if not KEY_PATTERN.fullmatch(key):
        raise AppError(
            422, "IDEMPOTENCY_KEY_REQUIRED", "Provide an Idempotency-Key containing 8–128 ASCII characters."
        )
    encoded = json.dumps(
        {"operation": operation, "path": request.path, "data": data},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    key_digest = hashlib.sha256(key.encode("ascii")).hexdigest()
    # 载荷可能含新密码；使用 HMAC，不能留下可离线穷举密码的快速裸哈希。
    request_digest = keyed_digest(encoded, "idempotency-request")
    replayed = False
    # 用户锁同时串行化同一用户的额度检查与相同请求键；跨用户冲突由资源锁／数据库约束负责。
    with transaction.atomic():
        actor = User.objects.select_for_update().get(pk=request.user.pk)
        if not actor.is_active:
            raise AppError(401, "ACCOUNT_INACTIVE", "This account is inactive.")
        if getattr(request, "campus_admin_required", False) and actor.role != "ADMIN":
            raise AppError(403, "ADMIN_REQUIRED", "Only administrators may perform this operation.")
        request.user = actor
        receipt = IdempotencyRecord.objects.filter(owner=actor, key_digest=key_digest).first()
        if receipt:
            if receipt.request_digest != request_digest:
                raise AppError(
                    409, "IDEMPOTENCY_CONFLICT", "This request key was already used with different data."
                )
            result, status = json.loads(receipt.response), receipt.status_code
            replayed = True
        else:
            result, status = callback()
            IdempotencyRecord.objects.create(
                owner=actor,
                key_digest=key_digest,
                request_digest=request_digest,
                response=json.dumps(result, ensure_ascii=False, allow_nan=False),
                status_code=status,
            )
    # 离开最外层事务后才生成成功响应；异常会同时回滚业务数据与回执。
    response = success(result, status)
    if replayed:
        response["Idempotency-Replayed"] = "true"
    return response
