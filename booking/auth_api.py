"""Changing your own password: You will be required to re-verify your current password; once the change is successfully submitted, your existing login session will be terminated."""

import logging

from django.contrib.auth import logout
from django.contrib.auth.hashers import check_password
from django.db import transaction

from .accounts import validate_new_password
from .errors import AppError
from .middleware import password_change_limits, success
from .models import AuditEvent, User
from .observability import emit_event


def change_password(request):
    try:
        return _change_password(request)
    except AppError as error:
        user = getattr(request, "user", None)
        emit_event(
            "auth.password_change", category="audit", level=logging.WARNING,
            actor_id=getattr(user, "pk", None), outcome="failure", error_code=error.code,
        )
        raise


def _change_password(request):
    # Defer the import of the generic request parsing function to avoid circular dependencies during route imports.
    from .api import actor, body, method

    method(request, "POST")
    signed_in = actor(request)
    password_change_limits(request, signed_in.pk)
    names = {"current_password", "new_password", "confirm_password"}
    data = body(request, names, names)
    current = data["current_password"]
    new = data["new_password"]
    confirmation = data["confirm_password"]
    # The old password allows for the 256-character limit that existed in the previous version; the 8–32 character constraint applies only to new passwords.
    if not isinstance(current, str) or not 1 <= len(current) <= 256:
        raise AppError(422, "INVALID_CURRENT_PASSWORD", "Enter your current password.")
    try:
        current.encode("utf-8")
    except UnicodeEncodeError:
        raise AppError(422, "INVALID_CURRENT_PASSWORD", "Enter a valid current password.") from None
    if not isinstance(new, str) or not isinstance(confirmation, str):
        raise AppError(422, "INVALID_PASSWORD", "Enter and confirm a new password.")
    if new != confirmation:
        raise AppError(422, "PASSWORD_CONFIRMATION_MISMATCH", "The new passwords do not match.")
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=signed_in.pk)
        if not user.is_active:
            raise AppError(401, "AUTH_REQUIRED", "Please sign in to continue.")
        if not check_password(current, user.password):
            raise AppError(403, "CURRENT_PASSWORD_INCORRECT", "Your current password is incorrect.")
        validate_new_password(new, user, current_password=current)
        user.set_password(new)
        user.must_change_password = False
        user.version += 1
        user.save(update_fields=["password", "must_change_password", "version"])
        AuditEvent.objects.create(
            actor=user, action="password.change", entity="user", entity_id=str(user.pk), metadata={}
        )
    # Django’s session authentication hash relies on the password hash; other browser sessions are invalidated upon the next request.
    # If `update_session_auth_hash` is not called, the current session will require a re-login.
    logout(request)
    return success({"password_changed": True, "reauthenticate": True})
