"""Store request receipts within a transaction: return the original result for duplicate submissions, and reject the request if the payload has changed."""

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
    # The payload may contain a new password; by using HMAC, you avoid leaving behind raw hashes that would allow for offline brute-force password cracking.
    request_digest = keyed_digest(encoded, "idempotency-request")
    replayed = False
    # User locks serialize both quota checks and requests sharing the same request key for a given user; conflicts across different users are handled by resource locks or database constraints.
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
    # A successful response is generated only after exiting the outermost transaction; an exception will roll back both the business data and the acknowledgment.
    response = success(result, status)
    if replayed:
        response["Idempotency-Replayed"] = "true"
    return response
