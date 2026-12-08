"""Explicitly define all serializable fields to prevent newly added model attributes from exposing passwords or card credentials."""

from datetime import timedelta

from . import clock, policy


def epoch(value):
    return int(value.timestamp()) if value is not None else None


def user_data(user):
    return {
        "user_id": user.pk,
        "school_id": user.username,
        "user_name": user.display_name,
        "email_address": user.email,
        "role": user.role,
        "department_id": user.department_id,
        "programme_id": user.programme_id,
        "programme_code": user.programme.code if user.programme_id else None,
        "programme_name": user.programme.name if user.programme_id else None,
        "must_change_password": user.must_change_password,
        "is_admin": user.role == "ADMIN",
        "is_active": user.is_active,
        "suspended_until": epoch(user.suspended_until),
        "version": user.version,
    }


def resource_data(resource, actor):
    allowed = policy.eligible(actor, resource)
    return {
        "resource_id": resource.pk,
        "resource_code": resource.code,
        "resource_name": resource.name,
        "type_code": resource.type_code,
        "resource_status": resource.status,
        "department_id": resource.department_id,
        "department_name": resource.department.name if resource.department_id else None,
        "capacity": resource.capacity,
        "location": resource.location,
        "eligible": allowed,
        "can_book": allowed and resource.status == "ACTIVE",
        "can_manage": actor.role == "ADMIN",
        "denial_reason": "Your role or department cannot book this resource."
        if not allowed
        else "This resource is currently unavailable."
        if resource.status != "ACTIVE"
        else None,
        "version": resource.version,
    }


def course_data(course):
    programmes = list(course.programmes.all())
    return {
        "course_id": course.pk,
        "course_code": course.code,
        "course_name": course.name,
        "programme_ids": [programme.pk for programme in programmes],
        "programme_names": [programme.name for programme in programmes],
        "is_active": course.is_active,
        "version": course.version,
    }


def booking_data(booking, actor):
    # Callers must restrict query scope; the serializer performs an additional defense-in-depth validation.
    if booking.owner_id != actor.pk and actor.role != "ADMIN":
        from .errors import AppError

        raise AppError(403, "FORBIDDEN", "You cannot view another user's booking details.")
    now = clock.now()
    actions = []
    before_usage_date = policy.before_booking_date(booking, now)
    editable = booking.status == "CONFIRMED" and booking.start_at > now and not booking.is_takeover
    time_editable = editable and before_usage_date and not booking.is_special
    checkout_available_at = policy.checkout_available_at(booking)
    if booking.status in {"PENDING", "CONFIRMED"} and before_usage_date:
        actions.append("cancel")
    if editable:
        actions.append("edit")
    if booking.status in {"CONFIRMED", "CANCEL_PENDING"} and booking.checkin_at is None:
        if booking.owner_id == actor.pk and booking.start_at - timedelta(
            minutes=15
        ) <= now <= policy.checkin_deadline(booking):
            actions.append("check-in")
    if (
        booking.owner_id == actor.pk
        and booking.checkin_at
        and booking.checkout_at is None
        and booking.status in {"CHECKED_IN", "CANCEL_PENDING"}
        and now >= checkout_available_at
    ):
        actions.append("check-out")
    return {
        "booking_id": booking.pk,
        "user_id": booking.owner_id,
        "resource_id": booking.resource_id,
        "resource_name": booking.resource.name,
        "type_code": booking.resource.type_code,
        "course_id": booking.course_id,
        "start_at": epoch(booking.start_at),
        "end_at": epoch(booking.end_at),
        "booking_status": booking.status,
        "booking_reason": booking.reason,
        "is_special": booking.is_special,
        "is_takeover": booking.is_takeover,
        "takeover_of": booking.takeover_of_id,
        "checkin_at": epoch(booking.checkin_at),
        "checkout_at": epoch(booking.checkout_at),
        "checkout_available_at": epoch(checkout_available_at),
        "time_editable": time_editable,
        "reason_only_edit": editable and not before_usage_date,
        "quota_charged": booking.quota_charged,
        "cancel_reason": booking.cancel_reason,
        "evidence_text": booking.evidence_text,
        "evidence_url": booking.evidence_url,
        "evidence_id": booking.evidence_id,
        "decision_reason": booking.decision_reason,
        "decided_at": epoch(booking.decided_at),
        "version": booking.version,
        "actions": actions,
    }


def no_show_data(event):
    return {
        "no_show_id": event.pk,
        "booking_id": event.booking_id,
        "user_id": event.user_id,
        "occurred_at": epoch(event.occurred_at),
        "revoked_at": epoch(event.revoked_at),
        "revocation_reason": event.revocation_reason,
    }


def notification_data(item):
    return {
        "notification_id": item.pk,
        "kind": item.kind,
        "message": item.message,
        "created_at": epoch(item.created_at),
        "read_at": epoch(item.read_at),
        "version": item.version,
    }


def evidence_data(item):
    return {
        "evidence_id": item.pk,
        "filename": item.filename,
        "content_type": item.content_type,
        "size": item.size,
    }
