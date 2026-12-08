"""Input, lock, and quota checks shared across services; all queries utilize ORM parameter binding."""

from datetime import datetime, time, timedelta, timezone
from functools import wraps
from urllib.parse import urlsplit

from django.db import IntegrityError, OperationalError
from django.db.models import DurationField, ExpressionWrapper, F, Sum

from . import clock, policy
from .errors import AppError
from .models import AuditEvent, Booking, Evidence, Resource, User


def database_errors(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except IntegrityError as error:
            raise AppError(
                409, "DATA_CONFLICT", "This change conflicts with an existing booking or database rule."
            ) from error
        except OperationalError as error:
            raise AppError(
                503, "DATABASE_BUSY", "The database is temporarily busy. Retry with the same request key."
            ) from error

    return wrapped


def current_time(value=None):
    return policy.utc_datetime(clock.now() if value is None else value)


def integer(value, name, minimum=1):
    if not isinstance(value, int) or isinstance(value, bool) or not minimum <= value <= 9223372036854775807:
        raise AppError(422, "INVALID_INPUT", f"{name} must be a valid integer.")
    return value


def timestamp(value, name):
    if not isinstance(value, int) or isinstance(value, bool):
        raise AppError(422, "INVALID_TIME", f"{name} must be an integer UTC Unix timestamp.")
    return policy.utc_datetime(value, name)


def text(value, name, maximum=1000, required=False):
    if not isinstance(value, str) or len(value) > maximum or "\x00" in value:
        raise AppError(422, "INVALID_INPUT", f"{name} must be text of at most {maximum} characters.")
    try:
        value.encode("utf-8")
    except UnicodeError as error:
        raise AppError(422, "INVALID_INPUT", f"{name} must contain valid Unicode text.") from error
    value = value.strip()
    if required and not value:
        raise AppError(422, "REQUIRED_FIELD", f"{name} is required.")
    return value


def fields(data, allowed, required=()):
    if not isinstance(data, dict):
        raise AppError(422, "INVALID_INPUT", "A JSON object is required.")
    if set(data) - set(allowed):
        raise AppError(422, "UNKNOWN_FIELD", "The request includes unsupported fields.")
    if set(required) - set(data):
        raise AppError(422, "REQUIRED_FIELD", "One or more required fields are missing.")


def version(record, data):
    expected = integer(data.get("version"), "version")
    if expected != record.version:
        raise AppError(409, "STALE_VERSION", "This record changed. Reload it before editing.")


def lock_actor(actor):
    user = (
        User.objects.select_for_update(of=("self",)).select_related("department").filter(pk=actor.pk).first()
    )
    if user is None or not user.is_active:
        raise AppError(401, "ACCOUNT_UNAVAILABLE", "Your account is unavailable.")
    return user


def require_admin(actor):
    if actor.role != "ADMIN" or not actor.is_active:
        raise AppError(403, "ADMIN_REQUIRED", "Only administrators can perform this action.")


def lock_resource(identifier):
    resource = (
        Resource.objects.select_for_update(of=("self",))
        .select_related("department")
        .filter(pk=integer(identifier, "resource_id"))
        .first()
    )
    if resource is None:
        raise AppError(404, "RESOURCE_NOT_FOUND", "This resource does not exist.")
    return resource


def lock_booking(actor, identifier, *, resource_id=None):
    """First, lock the responsible person; next, lock the resource by its ID; finally, lock the reservation. The responsible person cannot be modified."""
    identifier = integer(identifier, "booking_id")
    owner_id = Booking.objects.filter(pk=identifier).values_list("owner_id", flat=True).first()
    if owner_id is None:
        raise AppError(404, "BOOKING_NOT_FOUND", "This booking does not exist.")
    if actor.pk != owner_id and actor.role != "ADMIN":
        raise AppError(403, "OWNER_REQUIRED", "You may only manage your own bookings.")
    owner = User.objects.select_for_update(of=("self",)).select_related("department").get(pk=owner_id)
    current_resource = Booking.objects.values_list("resource_id", flat=True).get(pk=identifier)
    resources = {
        item: lock_resource(item) for item in sorted({current_resource, resource_id or current_resource})
    }
    booking = Booking.objects.select_for_update().get(pk=identifier)
    booking.owner = owner
    booking.resource = resources[current_resource]
    return owner, resources, booking


def save_booking(booking, changes, now):
    for name, value in changes.items():
        setattr(booking, name, value)
    booking.version += 1
    booking.updated_at = now
    booking.save(update_fields=set(changes) | {"version", "updated_at"})
    return booking


def audit(actor, action, record, now, **metadata):
    AuditEvent.objects.create(
        actor=actor,
        action=action,
        entity=record._meta.model_name,
        entity_id=str(record.pk),
        metadata=metadata,
        created_at=now,
    )


def validate_evidence(actor, data):
    evidence_text = text(data.get("evidence_text", ""), "evidence_text", 4000)
    evidence_url = text(data.get("evidence_url", ""), "evidence_url", 2048)
    if evidence_url:
        try:
            parsed = urlsplit(evidence_url)
            valid = (
                parsed.scheme in {"http", "https"}
                and parsed.hostname
                and not parsed.username
                and not parsed.password
            )
            parsed.port
        except ValueError:
            valid = False
        if not valid:
            raise AppError(
                422,
                "INVALID_EVIDENCE_URL",
                "Evidence links must use http or https without embedded credentials.",
            )
    evidence = None
    if data.get("evidence_id") is not None:
        evidence = Evidence.objects.filter(
            pk=integer(data["evidence_id"], "evidence_id"), owner=actor
        ).first()
        if evidence is None:
            raise AppError(422, "INVALID_EVIDENCE", "Choose an evidence file owned by the booking owner.")
    if not (evidence_text or evidence_url or evidence):
        raise AppError(
            422, "EVIDENCE_REQUIRED", "A special request requires evidence text, a link, or an uploaded file."
        )
    return {"evidence_text": evidence_text, "evidence_url": evidence_url, "evidence": evidence}


def course_for(data, owner):
    if data.get("course_id") is None:
        return None
    from .course_access import visible_courses

    course = visible_courses(owner).filter(
        pk=integer(data["course_id"], "course_id"), is_active=True
    ).first()
    if course is None:
        raise AppError(422, "INVALID_COURSE", "Choose an active course available to your programme.")
    return course


def check_conflicts(owner, resource, start, end, excluding=None):
    holding = Booking.objects.filter(status__in=policy.HOLDING_STATUSES, start_at__lt=end, end_at__gt=start)
    if excluding:
        holding = holding.exclude(pk=excluding)
    if holding.filter(resource=resource).exists():
        raise AppError(409, "RESOURCE_CONFLICT", "The resource is already reserved during this interval.")
    if holding.filter(owner=owner).exists():
        raise AppError(409, "PERSONAL_CONFLICT", "You already have an overlapping booking.")


def check_quota(owner, resource, start, end, *, special=False, takeover=False, excluding=None):
    if takeover:
        return
    day = datetime.combine(start.date(), time.min, tzinfo=timezone.utc)
    charged = Booking.objects.filter(
        owner=owner, quota_charged=True, start_at__gte=day, start_at__lt=day + timedelta(days=1)
    )
    if excluding:
        charged = charged.exclude(pk=excluding)
    if charged.filter(resource=resource).count() >= policy.DAILY_RESOURCE_LIMIT:
        raise AppError(
            403,
            "DAILY_RESOURCE_LIMIT",
            "You may hold at most three chargeable bookings per resource and use date.",
        )
    if owner.role == "TEACHER" and resource.type_code == "ACADEMIC_SUPPORT" and not special:
        duration = ExpressionWrapper(F("end_at") - F("start_at"), output_field=DurationField())
        used = (
            charged.filter(resource__type_code="ACADEMIC_SUPPORT").aggregate(total=Sum(duration))["total"]
            or timedelta()
        )
        if used + end - start > timedelta(hours=4):
            raise AppError(
                403,
                "SPECIAL_APPROVAL_REQUIRED",
                "More than four daily support hours requires a special request.",
            )


def validate_booking(owner, resource, start, end, now, *, special=False, takeover=False, excluding=None):
    policy.require_eligible(owner, resource)
    policy.validate_slot(start, end, now, allow_now=takeover)
    reasons = policy.special_reasons(owner, resource, start, end, now)
    if reasons and not special:
        raise AppError(403, reasons[0], "This booking requires a special request with a reason and evidence.")
    check_quota(owner, resource, start, end, special=special, takeover=takeover, excluding=excluding)
    check_conflicts(owner, resource, start, end, excluding)
