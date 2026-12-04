"""认证与已提交业务审计的日志桥接；数据库事务仍是业务事实来源。"""

import logging
from functools import wraps

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.db import transaction
from django.db.models.signals import post_save

from .observability import capture_context, emit_event


AUDIT_ACTIONS = frozenset({
    "resource.create", "resource.update", "resource.delete",
    "user.create", "user.update", "user.delete", "user.import",
    "course.create", "course.update", "course.delete", "evidence.create", "password.change",
    "SUSPENSION_EXPIRED", "BOOKING_SUSPENDED", "APPROVAL_EXPIRED", "NO_SHOW_RECORDED",
    "BOOKING_REQUESTED", "BOOKING_CREATED", "BOOKING_UPDATED", "BOOKING_CANCEL",
    "BOOKING_CHECK_IN", "BOOKING_CHECK_OUT", "BOOKING_DECISION", "NO_SHOW_REVOKED",
    "SHORT_TAKEOVER_EXPIRED",
})
TARGET_TYPES = frozenset({"user", "resource", "course", "evidence", "booking", "noshow"})


def committed_audit(sender, instance, created, raw=False, using="default", **kwargs):
    """冻结最小必要字段；回滚时回调由 Django 丢弃，不写虚假的成功日志。"""
    if not created or raw:
        return
    action = instance.action if instance.action in AUDIT_ACTIONS else "unrecognized"
    target_type = instance.entity if instance.entity in TARGET_TYPES else "unrecognized"
    identifier = instance.entity_id
    target_id = (
        int(identifier) if isinstance(identifier, str) and identifier.isascii()
        and identifier.isdecimal() and 0 < len(identifier) <= 19
        and 0 < int(identifier) <= 9223372036854775807 else None
    )
    attributes = {
        "audit_id": instance.pk,
        "actor_id": instance.actor_id,
        "action": action,
        "target_type": target_type,
        "target_id": target_id,
        "outcome": "success",
    }
    context = capture_context()

    def publish():
        # metadata 可能含原因或其他个人信息，绝不复制到文件日志。
        emit_event("audit.committed", category="audit", context=context, **attributes)

    transaction.on_commit(publish, using=using, robust=True)


def authenticated(sender, request, user, **kwargs):
    emit_event("auth.login", category="audit", actor_id=user.pk, outcome="success")


def authentication_failed(sender, credentials, request=None, **kwargs):
    # credentials 即使已被 Django 清理，也不得读取或序列化。
    emit_event(
        "auth.login", category="audit", level=logging.WARNING,
        actor_id=None, outcome="failure", error_code="INVALID_CREDENTIALS",
    )


def signed_out(sender, request, user, **kwargs):
    identifier = getattr(user, "pk", None)
    if identifier is not None:
        emit_event("auth.logout", category="audit", actor_id=identifier, outcome="success")


def register_receivers():
    from .models import AuditEvent

    # dispatch_uid 防止自动重载或测试重新初始化时重复写同一事件。
    post_save.connect(committed_audit, sender=AuditEvent, dispatch_uid="campus.audit.log", weak=False)
    user_logged_in.connect(authenticated, dispatch_uid="campus.login.log", weak=False)
    user_login_failed.connect(authentication_failed, dispatch_uid="campus.login.failure.log", weak=False)
    user_logged_out.connect(signed_out, dispatch_uid="campus.logout.log", weak=False)


def logged_command(name):
    """记录命令生命周期，不记录参数、文件路径、凭证或异常消息。"""
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            emit_event("command.started", command=name, outcome="started")
            try:
                result = function(*args, **kwargs)
            except KeyboardInterrupt:
                emit_event("command.cancelled", command=name, outcome="cancelled")
                raise
            except Exception:
                emit_event(
                    "command.failed", command=name, outcome="failure",
                    error_code="COMMAND_FAILED", level=logging.ERROR, exc_info=True,
                )
                raise
            else:
                emit_event("command.completed", command=name, outcome="success")
                return result
        return wrapped
    return decorate
