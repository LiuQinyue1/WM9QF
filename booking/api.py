"""JSON API: Validates requests, checks permissions, and invokes business services; it does not generate front-end pages."""

import base64
import binascii
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import PurePath

from django.contrib.auth import authenticate
from django.contrib.auth import login as sign_in
from django.contrib.auth import logout as sign_out
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import connection
from django.db.models import Count, Q
from django.db.models.functions import ExtractHour, TruncDate
from django.http import HttpResponse
from django.middleware.csrf import get_token

from . import clock, idempotency, policy, services
from .accounts import validate_account
from .course_access import programme_data, visible_courses, visible_programmes
from .errors import AppError
from .middleware import login_limits, success
from .models import (
    AuditEvent,
    Booking,
    Course,
    Department,
    Evidence,
    NoShow,
    Notification,
    Programme,
    Resource,
    User,
)
from .serializers import (
    booking_data,
    course_data,
    epoch,
    evidence_data,
    no_show_data,
    notification_data,
    resource_data,
    user_data,
)

BOOKING_FIELDS = {
    "resource_id",
    "start_at",
    "end_at",
    "booking_reason",
    "course_id",
    "is_special",
    "evidence_text",
    "evidence_url",
    "evidence_id",
    "takeover_of",
}
ROLE_CODES = {"STUDENT", "TEACHER", "OTHER", "ADMIN"}
TYPE_CODES = {
    "STUDY_ROOM",
    "COMPUTER_LAB",
    "SPECIALIST_EQUIPMENT",
    "ACADEMIC_SUPPORT",
    "GROUP_WORK",
    "CLASSROOM",
}


def method(request, *allowed):
    if request.method not in allowed:
        raise AppError(405, "METHOD_NOT_ALLOWED", "This request method is not supported.")


def actor(request, admin=False):
    if not request.user.is_authenticated or not request.user.is_active:
        raise AppError(401, "AUTH_REQUIRED", "Please sign in to continue.")
    if admin and request.user.role != "ADMIN":
        raise AppError(403, "ADMIN_REQUIRED", "Only administrators may perform this operation.")
    if admin:
        request.campus_admin_required = True
    return request.user


def body(request, allowed=None, required=()):
    if request.content_type != "application/json":
        raise AppError(415, "JSON_REQUIRED", "Send the request as application/json.")
    raw = request.body
    maximum = 3 * 1024 * 1024 if request.path == "/api/evidence" else 64 * 1024
    if len(raw) > maximum:
        raise AppError(413, "BODY_TOO_LARGE", "The request is too large.")
    try:
        data = json.loads(raw.decode("utf-8"))
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, UnicodeError, RecursionError):
        raise AppError(400, "INVALID_JSON", "The request must contain valid JSON.") from None
    if not isinstance(data, dict):
        raise AppError(422, "INVALID_BODY", "The request must contain a JSON object.")
    if allowed is not None and set(data) - set(allowed):
        raise AppError(422, "UNKNOWN_FIELD", "The request contains unsupported fields.")
    if set(required) - set(data):
        raise AppError(422, "MISSING_FIELD", "A required field is missing.")
    return data


def text(value, label, maximum=200, required=True):
    if not isinstance(value, str) or "\x00" in value or len(value) > maximum:
        raise AppError(422, "INVALID_INPUT", f"Provide a valid {label}.")
    value = value.strip()
    if required and not value:
        raise AppError(422, "INVALID_INPUT", f"{label} is required.")
    return value


def integer(value, label, minimum=1, maximum=9223372036854775807):
    if type(value) is not int or not minimum <= value <= maximum:
        raise AppError(422, "INVALID_INPUT", f"Provide a valid integer {label}.")
    return value


def query(request, allowed=()):
    if any(len(values) != 1 for _, values in request.GET.lists()) or set(request.GET) - set(allowed):
        raise AppError(422, "INVALID_QUERY", "Provide each supported query parameter once.")
    return request.GET


def query_int(value, label, default, minimum=0, maximum=9223372036854775807):
    if value is None:
        return default
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal() or len(value) > 19:
        raise AppError(422, "INVALID_QUERY", f"Provide a valid {label}.")
    return integer(int(value), label, minimum, maximum)


def timestamp(value, label):
    number = integer(value, label, 0, 253402300799)
    try:
        return datetime.fromtimestamp(number, timezone.utc)
    except (ValueError, OverflowError, OSError):
        raise AppError(422, "INVALID_TIME", "The timestamp is outside the supported range.") from None


def page(request, queryset, serializer, allowed=()):
    params = query(request, set(allowed) | {"limit", "offset"})
    size = query_int(params.get("limit"), "limit", 50, 1, 100)
    offset = query_int(params.get("offset"), "offset", 0, 0, 100000)
    rows = list(queryset[offset : offset + size + 1])
    return success(
        {
            "items": [serializer(row) for row in rows[:size]],
            "next_offset": offset + size if len(rows) > size else None,
        }
    )


def required(queryset, identifier):
    item = queryset.filter(pk=identifier).first()
    if item is None:
        raise AppError(404, "NOT_FOUND", "The requested record does not exist.")
    return item


def version(item, data):
    expected = integer(data.get("version"), "version")
    if item.version != expected:
        raise AppError(409, "STALE_VERSION", "This record changed. Reload it before submitting your update.")


def audit(user, action, item, metadata=None):
    AuditEvent.objects.create(
        actor=user,
        action=action,
        entity=item._meta.model_name,
        entity_id=str(item.pk),
        metadata=metadata or {},
    )


def visible_resources(user):
    resources = Resource.objects.select_related("department")
    if user.role == "STUDENT":
        resources = resources.exclude(type_code="CLASSROOM")
    return resources


def own_bookings(user):
    bookings = Booking.objects.select_related("resource", "resource__department")
    return bookings if user.role == "ADMIN" else bookings.filter(owner=user)


def refresh(user, resource_id=None):
    services.refresh_owner(user.pk)
    if type(resource_id) is int and 1 <= resource_id <= 9223372036854775807:
        services.refresh_resource(resource_id)


def health(request):
    method(request, "GET", "HEAD")
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return success({"status": "ok", "timezone": "UTC"})


def public_config(request):
    method(request, "GET")
    return success(
        {
            "timezone": "UTC",
            "slot_minutes": 15,
            "maximum_booking_hours": 2,
            "booking_window_days": 7,
            "csrf_endpoint": "/api/auth/csrf",
        }
    )


def csrf(request):
    method(request, "GET")
    return success({"csrf_token": get_token(request)})


def login(request):
    method(request, "POST")
    data = body(request, {"identifier", "password"}, {"identifier", "password"})
    identifier = text(data["identifier"], "identifier", 254)
    password = data["password"]
    if not isinstance(password, str) or not 1 <= len(password) <= 256:
        raise AppError(422, "INVALID_LOGIN", "Enter your university username or email and password.")
    login_limits(request, identifier)
    user = authenticate(request, username=identifier, password=password)
    if user is None:
        raise AppError(
            401, "INVALID_CREDENTIALS", "The sign-in details are incorrect or the account is inactive."
        )
    # Each successful login revokes the current session, even if the same account is used to log in again.
    request.session.flush()
    sign_in(request, user)
    request.session.set_expiry(8 * 60 * 60)
    return success({"user": user_data(user), "csrf_token": get_token(request)})


def me(request):
    method(request, "GET")
    user = actor(request)
    refresh(user)
    user.refresh_from_db()
    return success({"user": user_data(user), "csrf_token": get_token(request)})


def logout(request):
    method(request, "POST")
    actor(request)
    sign_out(request)
    return success({"logged_out": True})


def catalog(request):
    method(request, "GET")
    user = actor(request)
    return success(
        {
            "departments": list(Department.objects.order_by("code").values("id", "code", "name")),
            "programmes": [programme_data(item) for item in visible_programmes(user)],
            "roles": sorted(ROLE_CODES),
            "resource_types": sorted(TYPE_CODES),
            "settings": {
                "timezone": "UTC",
                "slot_minutes": 15,
                "maximum_duration_minutes": 120,
                "daily_resource_limit": 3,
                "opens": "09:00",
                "closes": "21:00",
            },
        }
    )


def resources(request, identifier=None):
    user = actor(request)
    if request.method == "GET":
        collection = visible_resources(user)
        if identifier is not None:
            return success(resource_data(required(collection, identifier), user))
        params = query(request, {"q", "type_code", "department_id", "status", "limit", "offset"})
        if params.get("q"):
            term = text(params["q"], "search text", 100)
            collection = collection.filter(Q(code__icontains=term) | Q(name__icontains=term))
        if params.get("type_code"):
            collection = collection.filter(type_code=params["type_code"])
        if params.get("department_id"):
            collection = collection.filter(
                department_id=query_int(params["department_id"], "department_id", None, 1)
            )
        if params.get("status"):
            collection = collection.filter(status=params["status"])
        return page(request, collection.order_by("id"), lambda row: resource_data(row, user), params.keys())
    actor(request, admin=True)
    method(request, "POST" if identifier is None else "PATCH", "DELETE" if identifier is not None else "POST")
    fields = {
        "resource_code",
        "resource_name",
        "type_code",
        "resource_status",
        "department_id",
        "capacity",
        "location",
        "version",
    }
    data = body(request, {"version"} if request.method == "DELETE" else fields)

    def mutate():
        admin = actor(request, admin=True)
        item = required(Resource.objects.select_for_update(), identifier) if identifier else Resource()
        if identifier:
            version(item, data)
        if request.method == "DELETE":
            audit(admin, "resource.delete", item)
            item.delete()
            return {"deleted": True}, 200
        if identifier and any(key in data for key in ("type_code", "resource_status", "department_id")):
            if Booking.objects.filter(resource=item, status__in=policy.HOLDING_STATUSES).exists():
                raise AppError(
                    409,
                    "RESOURCE_IN_USE",
                    "Cancel active reservations before changing this resource's access or status.",
                )
        mapping = {"resource_code": "code", "resource_name": "name", "location": "location"}
        for field, target in mapping.items():
            if field in data:
                setattr(item, target, text(data[field], field, 200, required=field != "location"))
        if "type_code" in data:
            if not isinstance(data["type_code"], str) or data["type_code"] not in TYPE_CODES:
                raise AppError(422, "INVALID_RESOURCE_TYPE", "Choose a supported resource type.")
            item.type_code = data["type_code"]
        if "resource_status" in data:
            if not isinstance(data["resource_status"], str) or data["resource_status"] not in {
                "ACTIVE",
                "MAINTENANCE",
                "RETIRED",
            }:
                raise AppError(422, "INVALID_RESOURCE_STATUS", "Choose a supported resource status.")
            item.status = data["resource_status"]
        if "department_id" in data:
            item.department = (
                None
                if data["department_id"] is None
                else required(Department.objects.all(), integer(data["department_id"], "department_id"))
            )
        if "capacity" in data:
            item.capacity = integer(data["capacity"], "capacity", 1, 1000)
        if not item.code or not item.name or item.type_code not in TYPE_CODES:
            raise AppError(422, "MISSING_FIELD", "Resource code, name and type are required.")
        if item.type_code == "SPECIALIST_EQUIPMENT" and item.department_id is None:
            raise AppError(
                422, "DEPARTMENT_REQUIRED", "Specialist equipment must have an allowed department."
            )
        if identifier:
            item.version += 1
        item.full_clean()
        item.save()
        audit(admin, "resource.update" if identifier else "resource.create", item)
        return resource_data(item, admin), 200 if identifier else 201

    return idempotency.execute(request, "resource." + request.method, data, mutate)


def bookings(request, identifier=None, action=None):
    user = actor(request)
    if request.method == "GET" and identifier is None and action is None:
        refresh(user)
        params = query(request, {"history", "scope", "status", "limit", "offset"})
        collection = own_bookings(user)
        if params.get("scope", "mine") == "all":
            actor(request, admin=True)
        else:
            if params.get("scope", "mine") != "mine":
                raise AppError(422, "INVALID_QUERY", "Scope must be mine or all.")
            collection = collection.filter(owner=user)
        if "history" in params:
            if params["history"] not in {"0", "1"}:
                raise AppError(422, "INVALID_QUERY", "History must be 0 or 1.")
            collection = (
                collection.exclude(status__in=policy.HOLDING_STATUSES)
                if params["history"] == "1"
                else collection.filter(status__in=policy.HOLDING_STATUSES)
            )
        if params.get("status"):
            collection = collection.filter(status=params["status"])
        return page(
            request,
            collection.order_by("-start_at", "-id"),
            lambda item: booking_data(item, user),
            params.keys(),
        )
    if request.method == "GET" and identifier is not None and action is None:
        item = required(own_bookings(user), identifier)
        refresh(item.owner, item.resource_id)
        return success(booking_data(required(own_bookings(user), identifier), user))
    if action:
        method(request, "POST")
        data = body(request, {"version", "card_id"} if action == "check-in" else {"version"}, {"version"})
    elif identifier is None:
        method(request, "POST")
        data = body(request, BOOKING_FIELDS, {"resource_id", "start_at", "end_at", "booking_reason"})
    else:
        method(request, "PATCH", "DELETE")
        data = body(
            request,
            {"version"}
            if request.method == "DELETE"
            else {"resource_id", "start_at", "end_at", "booking_reason", "version"},
            {"version"},
        )
    if identifier:
        existing = required(own_bookings(user), identifier)
        if existing.owner_id != user.pk:
            actor(request, admin=True)
        refresh(existing.owner, existing.resource_id)
        new_resource_id = data.get("resource_id")
        if (
            type(new_resource_id) is int
            and 1 <= new_resource_id <= 9223372036854775807
            and new_resource_id != existing.resource_id
        ):
            services.refresh_resource(new_resource_id)
    else:
        refresh(user, data.get("resource_id"))

    def mutate():
        current = actor(request)
        if action or request.method == "DELETE":
            item = services.booking_action(current, identifier, action or "cancel", data)
        elif identifier:
            item = services.update_booking(current, identifier, data)
        else:
            item = services.create_booking(current, data)
        return booking_data(item, current), 201 if identifier is None else 200

    return idempotency.execute(request, "booking." + (action or request.method), data, mutate)


def approvals(request):
    method(request, "GET")
    user = actor(request, admin=True)
    collection = (
        Booking.objects.filter(status__in={"PENDING", "CANCEL_PENDING"})
        .select_related("resource")
        .order_by("created_at", "id")
    )
    return page(request, collection, lambda item: booking_data(item, user))


def decision(request, identifier):
    method(request, "POST")
    actor(request, admin=True)
    data = body(request, {"version", "decision", "reason"}, {"version", "decision", "reason"})
    item = required(Booking.objects.select_related("owner"), identifier)
    refresh(item.owner, item.resource_id)
    return idempotency.execute(
        request,
        "booking.decision",
        data,
        lambda: (
            booking_data(services.decide_booking(actor(request, admin=True), identifier, data), request.user),
            200,
        ),
    )


def no_shows(request, identifier=None):
    user = actor(request, admin=identifier is not None)
    if identifier is None:
        method(request, "GET")
        collection = NoShow.objects.all() if user.role == "ADMIN" else NoShow.objects.filter(user=user)
        return page(request, collection.order_by("-occurred_at", "-id"), no_show_data)
    method(request, "POST")
    data = body(request, {"reason"}, {"reason"})
    return idempotency.execute(
        request,
        "no-show.revoke",
        data,
        lambda: (no_show_data(services.revoke_no_show(actor(request, admin=True), identifier, data)), 200),
    )


def notifications(request, identifier=None):
    user = actor(request)
    if identifier is None:
        method(request, "GET")
        return page(
            request, Notification.objects.filter(owner=user).order_by("-created_at", "-id"), notification_data
        )
    method(request, "POST")
    data = body(request, {"version"}, {"version"})

    def mutate():
        item = required(Notification.objects.select_for_update().filter(owner=request.user), identifier)
        version(item, data)
        if item.read_at is None:
            item.read_at = clock.now()
            item.version += 1
            item.save(update_fields=["read_at", "version"])
        return notification_data(item), 200

    return idempotency.execute(request, "notification.read", data, mutate)


def evidence(request, identifier=None):
    user = actor(request)
    if identifier is not None:
        method(request, "GET")
        collection = Evidence.objects.all() if user.role == "ADMIN" else Evidence.objects.filter(owner=user)
        item = required(collection, identifier)
        response = HttpResponse(bytes(item.content), content_type="application/octet-stream")
        # Use a fixed download filename to prevent response header injection via user-provided filenames; the original filename is displayed only within the JSON.
        response["Content-Disposition"] = (
            f'attachment; filename="evidence-{item.pk}{PurePath(item.filename).suffix.lower()}"'
        )
        return response
    method(request, "POST")
    data = body(request, {"filename", "content_base64"}, {"filename", "content_base64"})
    filename = text(data["filename"], "filename", 150)
    if any(char in filename for char in '/\\\r\n"') or any(ord(char) < 32 for char in filename):
        raise AppError(422, "INVALID_FILENAME", "Provide a plain filename without path components.")
    if not isinstance(data["content_base64"], str):
        raise AppError(422, "INVALID_FILE", "Provide a base64-encoded attachment.")
    try:
        content = base64.b64decode(data["content_base64"], validate=True)
    except (binascii.Error, ValueError):
        raise AppError(422, "INVALID_FILE", "The attachment encoding is invalid.") from None
    if not 1 <= len(content) <= 2 * 1024 * 1024:
        raise AppError(422, "INVALID_FILE_SIZE", "Attachments must be between 1 byte and 2 MiB.")
    signatures = [
        (b"%PDF-", {".pdf"}, "application/pdf"),
        (b"\x89PNG\r\n\x1a\n", {".png"}, "image/png"),
        (b"\xff\xd8\xff", {".jpg", ".jpeg"}, "image/jpeg"),
    ]
    mime = next(
        (
            kind
            for prefix, suffixes, kind in signatures
            if content.startswith(prefix) and PurePath(filename).suffix.lower() in suffixes
        ),
        None,
    )
    if mime is None:
        raise AppError(422, "UNSUPPORTED_FILE", "Only matching PDF, PNG and JPEG attachments are accepted.")

    def mutate():
        item = Evidence.objects.create(
            owner=request.user, filename=filename, content_type=mime, content=content, size=len(content)
        )
        audit(request.user, "evidence.create", item, {"size": item.size})
        return evidence_data(item), 201

    return idempotency.execute(request, "evidence.create", data, mutate)


def users(request, identifier=None):
    actor(request, admin=True)
    if request.method == "GET":
        collection = User.objects.select_related("programme", "department").order_by("id")
        if identifier is not None:
            return success(user_data(required(collection, identifier)))
        params = query(request, {"q", "limit", "offset"})
        if params.get("q"):
            # Name and email are encrypted fields; the school ID supports indexed queries, but fuzzy searches cannot be performed on encrypted data.
            collection = collection.filter(username__istartswith=text(params["q"], "school identifier", 150))
        return page(request, collection, user_data, params.keys())
    method(request, "POST" if identifier is None else "PATCH", "DELETE" if identifier is not None else "POST")
    fields = {
        "school_id",
        "user_name",
        "email_address",
        "password",
        "role",
        "department_id",
        "programme_id",
        "is_active",
        "card_id",
        "version",
    }
    data = body(request, {"version"} if request.method == "DELETE" else fields)

    def mutate():
        admin = actor(request, admin=True)
        user = required(User.objects.select_for_update(), identifier) if identifier else User()
        if identifier:
            version(user, data)
            if "school_id" in data and data["school_id"] != user.username:
                raise AppError(422, "IMMUTABLE_IDENTIFIER", "The school identifier cannot be changed.")
        deleting = request.method == "DELETE"
        if "is_active" in data and type(data["is_active"]) is not bool:
            raise AppError(422, "INVALID_INPUT", "is_active must be a boolean.")
        loses_admin = (
            deleting or not data.get("is_active", user.is_active) or data.get("role", user.role) != "ADMIN"
        )
        if identifier and user.pk == admin.pk and (deleting or data.get("is_active") is False):
            raise AppError(409, "SELF_ACCOUNT_PROTECTED", "You cannot delete or deactivate your own account.")
        if identifier and user.role == "ADMIN" and user.is_active and loses_admin:
            admins = list(
                User.objects.select_for_update()
                .filter(role="ADMIN", is_active=True)
                .order_by("pk")
                .values_list("pk", flat=True)
            )
            if len(admins) <= 1:
                raise AppError(409, "LAST_ADMIN_REQUIRED", "At least one active administrator must remain.")
        if deleting:
            audit(admin, "user.delete", user)
            user.delete()
            return {"deleted": True}, 200
        if "school_id" in data:
            school_id = text(data["school_id"], "school identifier", 150)
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,149}", school_id):
                raise AppError(
                    422,
                    "INVALID_IDENTIFIER",
                    "Use letters, digits, dots, underscores or hyphens for the school identifier.",
                )
            user.username = school_id.casefold()
        if "user_name" in data:
            user.display_name = text(data["user_name"], "user name", 150)
        if "email_address" in data:
            user.email = text(data["email_address"], "email address", 254).casefold()
            try:
                validate_email(user.email)
            except ValidationError:
                raise AppError(422, "INVALID_EMAIL", "Provide a valid email address.") from None
        if "role" in data:
            if not isinstance(data["role"], str) or data["role"] not in ROLE_CODES:
                raise AppError(422, "INVALID_ROLE", "Choose a supported role.")
            user.role = data["role"]
        if "department_id" in data:
            user.department = (
                None
                if data["department_id"] is None
                else required(Department.objects.all(), integer(data["department_id"], "department_id"))
            )
        if "programme_id" in data:
            user.programme = (
                None
                if data["programme_id"] is None
                else required(Programme.objects.select_related("department"), integer(data["programme_id"], "programme_id"))
            )
        if "is_active" in data:
            user.is_active = data["is_active"]
        if not identifier and not {"school_id", "user_name", "email_address", "password", "role"} <= set(
            data
        ):
            raise AppError(422, "MISSING_FIELD", "School ID, name, email, role and password are required.")
        if user.role in {"STUDENT", "TEACHER"} and user.department_id is None:
            raise AppError(422, "DEPARTMENT_REQUIRED", "Students and teachers must belong to a department.")
        if identifier == admin.pk and "password" in data:
            raise AppError(422, "USE_PASSWORD_CHANGE", "Change your own password from My account using your current password.")
        if "password" in data and not isinstance(data["password"], str):
            raise AppError(422, "INVALID_PASSWORD", "Use a password between 8 and 32 characters.")
        if "card_id" in data and data["card_id"] is None:
            raise AppError(422, "INVALID_CARD", "Provide a card identifier as text.")
        user.is_staff = user.role == "ADMIN"
        # Role changes made via the API also clear any obsolete superuser flags.
        if user.role != "ADMIN":
            user.is_superuser = False
        if identifier:
            user.version += 1
        validate_account(
            user,
            password=data.get("password") if "password" in data else None,
            card_id=data.get("card_id") if "card_id" in data else None,
            require_programme=not identifier or bool({"department_id", "programme_id", "role"} & data.keys()),
            force_password_change="password" in data,
        )
        user.save()
        audit(admin, "user.update" if identifier else "user.create", user)
        return user_data(user), 200 if identifier else 201

    return idempotency.execute(request, "user." + request.method, data, mutate)


def courses(request, identifier=None):
    user = actor(request)
    if request.method == "GET":
        collection = visible_courses(user)
        if identifier:
            return success(course_data(required(collection, identifier)))
        return page(request, collection, course_data)
    actor(request, admin=True)
    method(request, "POST" if identifier is None else "PATCH", "DELETE" if identifier is not None else "POST")
    data = body(
        request,
        {"version"} if request.method == "DELETE" else {"course_code", "course_name", "is_active", "programme_ids", "version"},
    )

    def mutate():
        admin = actor(request, admin=True)
        item = required(Course.objects.select_for_update(), identifier) if identifier else Course()
        if identifier:
            version(item, data)
        if request.method == "DELETE":
            audit(admin, "course.delete", item)
            item.delete()
            return {"deleted": True}, 200
        if "course_code" in data:
            item.code = text(data["course_code"], "course code", 30)
        if "course_name" in data:
            item.name = text(data["course_name"], "course name", 160)
        if "is_active" in data:
            if type(data["is_active"]) is not bool:
                raise AppError(422, "INVALID_INPUT", "is_active must be a boolean.")
            item.is_active = data["is_active"]
        memberships = None
        if "programme_ids" in data:
            values = data["programme_ids"]
            if not isinstance(values, list) or len(values) > 100:
                raise AppError(422, "INVALID_PROGRAMMES", "Provide a list of up to 100 programme IDs.")
            ids = [integer(value, "programme_id") for value in values]
            if len(set(ids)) != len(ids):
                raise AppError(422, "INVALID_PROGRAMMES", "Programme IDs must not repeat.")
            memberships = list(Programme.objects.filter(pk__in=ids, is_active=True))
            if len(memberships) != len(ids):
                raise AppError(422, "INVALID_PROGRAMMES", "Choose existing active programmes.")
        if item.is_active and not (memberships if memberships is not None else identifier and item.programmes.exists()):
            raise AppError(422, "PROGRAMME_REQUIRED", "Link an active course to at least one programme.")
        if not item.code or not item.name:
            raise AppError(422, "MISSING_FIELD", "Course code and name are required.")
        if identifier:
            item.version += 1
        item.full_clean()
        item.save()
        if memberships is not None:
            item.programmes.set(memberships)
        audit(admin, "course.update" if identifier else "course.create", item)
        return course_data(item), 200 if identifier else 201

    return idempotency.execute(request, "course." + request.method, data, mutate)


def removed_course_sessions(request, identifier=None):
    actor(request)
    raise AppError(
        410,
        "ENDPOINT_REMOVED",
        "Teaching timetable allocations are no longer used. Use the courses catalogue.",
    )


def calendar(request):
    method(request, "GET")
    user = actor(request)
    params = query(request, {"resource_id", "start_at", "end_at"})
    resource_id = query_int(params.get("resource_id"), "resource_id", None, 1)
    resource = required(visible_resources(user), resource_id)
    start = timestamp(query_int(params.get("start_at"), "start_at", None), "start_at")
    end = timestamp(query_int(params.get("end_at"), "end_at", None), "end_at")
    if end <= start or end - start > timedelta(days=31):
        raise AppError(422, "INVALID_PERIOD", "Choose a calendar period between 1 second and 31 days.")
    refresh(user, resource.pk)
    records = (
        Booking.objects.filter(
            resource=resource, status__in=policy.HOLDING_STATUSES, start_at__lt=end, end_at__gt=start
        )
        .select_related("resource")
        .order_by("start_at", "id")
    )
    events = []
    for record in records:
        private = record.owner_id == user.pk or user.role == "ADMIN"
        item = {
            "start_at": epoch(record.start_at),
            "end_at": epoch(record.end_at),
            "status": record.status,
            "owned": record.owner_id == user.pk,
            "colour": "occupied"
            if record.checkin_at
            else "unavailable"
            if record.status in {"PENDING", "CANCEL_PENDING"}
            else "reserved",
            "title": "Reserved",
            "booking_id": record.pk if private else None,
        }
        if private:
            item["booking"] = booking_data(record, user)
        events.append(item)
    occupied_now = Booking.objects.filter(
        resource=resource,
        checkin_at__isnull=False,
        checkout_at__isnull=True,
        status__in={"CHECKED_IN", "CANCEL_PENDING"},
    ).exists()
    offers = [
        offer
        for offer in services.takeover_offers(user, resource)
        if offer["start_at"] < epoch(end) and offer["end_at"] > epoch(start)
    ]
    return success(
        {
            "resource": resource_data(resource, user),
            "events": events,
            "occupied_now": occupied_now,
            "takeover_offers": offers,
            "timezone": "UTC",
            "start_at": epoch(start),
            "end_at": epoch(end),
        }
    )


def analytics(request):
    method(request, "GET")
    actor(request, admin=True)
    params = query(request, {"start_at", "end_at"})
    now = clock.now()
    start = timestamp(
        query_int(params.get("start_at"), "start_at", int((now - timedelta(days=30)).timestamp())), "start_at"
    )
    end = timestamp(query_int(params.get("end_at"), "end_at", int(now.timestamp())), "end_at")
    if end <= start or end - start > timedelta(days=366):
        raise AppError(422, "INVALID_PERIOD", "Choose a reporting period of at most 366 days.")
    period = Booking.objects.filter(start_at__gte=start, start_at__lt=end)
    counts = {row["status"]: row["count"] for row in period.values("status").annotate(count=Count("id"))}
    demand = period.exclude(status__in={"CANCELLED", "REJECTED"})
    by_resource = {
        row["resource_id"]: row["count"] for row in demand.values("resource_id").annotate(count=Count("id"))
    }
    resources = [
        {
            "resource_id": item.pk,
            "resource_name": item.name,
            "type_code": item.type_code,
            "booking_count": by_resource.get(item.pk, 0),
        }
        for item in Resource.objects.order_by("id")
    ]
    by_hour = list(
        demand.annotate(hour=ExtractHour("start_at"))
        .values("hour")
        .annotate(booking_count=Count("id"))
        .order_by("hour")
    )
    by_day = [
        {"date": row["day"].isoformat(), "booking_count": row["booking_count"]}
        for row in demand.annotate(day=TruncDate("start_at"))
        .values("day")
        .annotate(booking_count=Count("id"))
        .order_by("day")
    ]
    no_show_count = NoShow.objects.filter(
        occurred_at__gte=start, occurred_at__lt=end, revoked_at__isnull=True
    ).count()
    return success(
        {
            "period": {"start_at": epoch(start), "end_at": epoch(end), "timezone": "UTC"},
            "summary": {
                "total_users": User.objects.count(),
                "total_resources": len(resources),
                "total_bookings": sum(counts.values()),
                "cancelled": counts.get("CANCELLED", 0),
                "completed": counts.get("COMPLETED", 0),
                "no_shows": no_show_count,
            },
            "by_resource": resources,
            "by_hour": by_hour,
            "by_day": by_day,
            "metrics": {
                "booking_count": "Count of accepted/pending/completed reservations starting in the period; not a utilisation percentage."
            },
        }
    )


def audits(request):
    method(request, "GET")
    actor(request, admin=True)
    return page(
        request,
        AuditEvent.objects.order_by("-created_at", "-id"),
        lambda item: {
            "audit_id": item.pk,
            "actor_id": item.actor_id,
            "action": item.action,
            "entity": item.entity,
            "entity_id": item.entity_id,
            "metadata": item.metadata,
            "created_at": epoch(item.created_at),
        },
    )


def missing(request, path=""):
    raise AppError(404, "NOT_FOUND", "This endpoint does not exist.")
