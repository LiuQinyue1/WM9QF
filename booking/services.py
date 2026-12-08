"""Booking state transitions and penalty workflows; changes are confirmed only after successful transaction commits."""

import hmac
import math
from datetime import timedelta

from django.db import connection, transaction
from django.db.models import F, Q

from . import policy
from .crypto import blind_index
from .errors import AppError
from .models import Booking, NoShow, Notification, Resource, User
from .service_helpers import (
    audit,
    course_for,
    current_time,
    database_errors,
    fields,
    integer,
    lock_actor,
    lock_booking,
    lock_resource,
    require_admin,
    save_booking,
    text,
    timestamp,
    validate_booking,
    validate_evidence,
    version,
)

CREATE_FIELDS = {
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
COUNTERS = ("no_shows", "expired_pending", "restored_users", "skipped")


def _counts():
    return dict.fromkeys(COUNTERS, 0)


def _restore_expired(owner, now):
    if not owner.suspended_until or owner.suspended_until > now:
        return False
    ended = owner.suspended_until
    owner.penalty_reset_at = ended
    owner.suspended_until = None
    owner.suspension_started_at = None
    owner.version += 1
    owner.save(update_fields={"penalty_reset_at", "suspended_until", "suspension_started_at", "version"})
    Notification.objects.get_or_create(
        event_key=f"restored:{owner.pk}:{int(ended.timestamp())}",
        defaults={
            "owner": owner,
            "kind": "RESTORED",
            "message": "Your ordinary booking privileges have been restored.",
            "created_at": now,
        },
    )
    audit(None, "SUSPENSION_EXPIRED", owner, now)
    return True


def _recompute_penalty(owner, now):
    """When recalculated based on the timing of the events, the cancellation or revocation of penalties—even in cases where review was delayed—does not depend on the chronological order in which the matters were processed."""
    events = NoShow.objects.filter(user=owner, revoked_at__isnull=True, occurred_at__lte=now)
    if owner.penalty_reset_at:
        events = events.filter(occurred_at__gte=owner.penalty_reset_at)
    reset, previous, started, until = owner.penalty_reset_at, None, None, None
    for occurred_at in (
        events.order_by("occurred_at", "id").values_list("occurred_at", flat=True).iterator(chunk_size=256)
    ):
        if reset and occurred_at < reset:
            continue
        if previous is not None and occurred_at - previous <= timedelta(days=30):
            started, until = occurred_at, policy.suspension_end(occurred_at)
            if until > now:
                break
            reset, previous, started, until = until, None, None, None
        else:
            previous = occurred_at
    changed = owner.suspension_started_at != started or owner.suspended_until != until
    if not changed and owner.penalty_reset_at == reset:
        return False
    owner.suspension_started_at, owner.suspended_until, owner.penalty_reset_at = started, until, reset
    owner.version += 1
    owner.save(update_fields={"suspension_started_at", "suspended_until", "penalty_reset_at", "version"})
    if not until or not changed:
        return False
    # Locks held by the same entity prevent new appointments from bypassing suspension checks; cancellations do not re-occupy any resources.
    cancelled = (
        Booking.objects.filter(owner=owner)
        .filter(
            Q(status="PENDING")
            | Q(
                status__in=("CONFIRMED", "CANCEL_PENDING"),
                is_special=False,
                start_at__gt=started,
                checkin_at__isnull=True,
            )
        )
        .update(
            status="CANCELLED",
            cancel_reason="SUSPENSION",
            quota_charged=False,
            version=F("version") + 1,
            updated_at=now,
        )
    )
    audit(
        None,
        "BOOKING_SUSPENDED",
        owner,
        now,
        cancelled=cancelled,
        until=int(owner.suspended_until.timestamp()),
    )
    return True


def _settle_locked(owner, booking, now):
    """The caller holds the assignee, resource, and reservation lock; cancellations pending review on the same day do not enter this branch."""
    if booking.status == "PENDING" and booking.start_at <= now:
        save_booking(
            booking, {"status": "CANCELLED", "cancel_reason": "APPROVAL_EXPIRED", "quota_charged": False}, now
        )
        audit(None, "APPROVAL_EXPIRED", booking, now)
        return "expired_pending"
    if (
        booking.status != "CONFIRMED"
        or booking.checkin_at is not None
        or now <= policy.checkin_deadline(booking)
    ):
        return None
    if booking.is_takeover and booking.end_at - booking.start_at < timedelta(minutes=15):
        save_booking(booking, {"status": "CANCELLED", "cancel_reason": "SHORT_TAKEOVER_EXPIRED"}, now)
        audit(None, "SHORT_TAKEOVER_EXPIRED", booking, now)
        return None
    save_booking(booking, {"status": "CANCELLED", "cancel_reason": "NO_SHOW"}, now)
    occurred_at = policy.checkin_deadline(booking) + timedelta(microseconds=1)
    event, created = NoShow.objects.get_or_create(
        booking=booking, defaults={"user": owner, "occurred_at": occurred_at}
    )
    if created:
        suspended = _recompute_penalty(owner, now)
        message = (
            (f"A second no-show has suspended ordinary bookings until {owner.suspended_until.isoformat()}.")
            if suspended
            else "A missed check-in has been recorded. A second no-show within 30 days suspends ordinary bookings."
        )
        Notification.objects.get_or_create(
            event_key=f"no-show:{booking.pk}",
            defaults={
                "owner": owner,
                "kind": "SUSPENSION" if suspended else "WARNING",
                "message": message,
                "created_at": now,
            },
        )
        audit(None, "NO_SHOW_RECORDED", event, now, booking_id=booking.pk)
    _restore_expired(owner, now)
    return "no_shows" if created else None


def _due(now):
    return Q(status="PENDING", start_at__lte=now) | (
        Q(status="CONFIRMED", checkin_at__isnull=True)
        & (Q(start_at__lt=now - timedelta(minutes=15)) | Q(end_at__lt=now))
    )


def _settle_one(identifier, now, skip_locked=False):
    counters = _counts()
    owner_id = Booking.objects.filter(pk=identifier).values_list("owner_id", flat=True).first()
    if owner_id is None:
        return counters
    locks = (
        {"skip_locked": True} if skip_locked and connection.features.has_select_for_update_skip_locked else {}
    )
    with transaction.atomic():
        owner = User.objects.select_for_update(**locks).filter(pk=owner_id).first()
        if owner is None:
            counters["skipped"] += 1
            return counters
        counters["restored_users"] += int(_restore_expired(owner, now))
        resource_id = Booking.objects.filter(pk=identifier).values_list("resource_id", flat=True).first()
        resource = Resource.objects.select_for_update(**locks).filter(pk=resource_id).first()
        if resource is None:
            counters["skipped"] += 1
            return counters
        booking = Booking.objects.select_for_update(**locks).filter(pk=identifier).first()
        if booking is None:
            counters["skipped"] += 1
            return counters
        key = _settle_locked(owner, booking, now)
        if key:
            counters[key] += 1
    return counters


def _refresh_bookings(query, now, limit=100, skip_locked=False):
    counts = _counts()
    ids = list(query.filter(_due(now)).order_by("start_at", "id").values_list("id", flat=True)[:limit])
    for identifier in ids:
        for key, value in _settle_one(identifier, now, skip_locked).items():
            counts[key] += value
    return counts


@database_errors
def refresh_owner(user_id, *, now=None):
    """The API is invoked prior to the idempotent transaction, ensuring that the rejection of a new request does not undo an already settled absence."""
    now = current_time(now)
    counts = _refresh_bookings(Booking.objects.filter(owner_id=user_id), now)
    with transaction.atomic():
        owner = User.objects.select_for_update().filter(pk=user_id, suspended_until__lte=now).first()
        if owner:
            counts["restored_users"] += int(_restore_expired(owner, now))
    return counts


@database_errors
def refresh_resource(resource_id, *, now=None):
    return _refresh_bookings(Booking.objects.filter(resource_id=resource_id), current_time(now))


@database_errors
def takeover_offers(actor, resource, *, now=None):
    """The calendar provides only the remaining intervals; these are re-validated within a transaction at the time of creation, without revealing the original assignee."""
    now = current_time(now)
    owner = User.objects.select_related("department").filter(pk=actor.pk, is_active=True).first()
    if owner is None or resource.status != "ACTIVE" or not policy.eligible(owner, resource):
        return []
    start = policy.utc_datetime(math.ceil(now.timestamp() / 900) * 900)
    sources = list(
        Booking.objects.filter(
            resource=resource,
            status="CANCELLED",
            cancel_reason__in={"NO_SHOW", "CANCEL_APPROVED"},
            start_at__lte=now,
            end_at__gte=start + timedelta(minutes=15),
        )
        .exclude(owner=owner)
        .order_by("end_at", "id")
        .values("id", "end_at")[:100]
    )
    if not sources:
        return []
    holding = Booking.objects.filter(status__in=policy.HOLDING_STATUSES)
    if holding.filter(resource=resource, checkin_at__isnull=False, checkout_at__isnull=True).exists():
        return []
    intervals = list(
        holding.filter(
            Q(owner=owner) | Q(resource=resource), start_at__lt=sources[-1]["end_at"], end_at__gt=start
        ).values_list("start_at", "end_at")
    )
    offers, seen = [], set()
    for source in sources:
        end = source["end_at"]
        if end in seen or any(left < end and right > start for left, right in intervals):
            continue
        seen.add(end)
        offers.append(
            {
                "takeover_of": source["id"],
                "start_at": int(start.timestamp()),
                "end_at": int(end.timestamp()),
                "requires_special": bool(policy.special_reasons(owner, resource, start, end, now)),
            }
        )
    return offers


@database_errors
def sweep_due(*, now=None, batch_size=100):
    now = current_time(now)
    batch_size = integer(batch_size, "batch_size")
    if batch_size > 1000:
        raise AppError(422, "INVALID_BATCH_SIZE", "A sweep batch may contain at most 1000 records.")
    counts = _refresh_bookings(Booking.objects.all(), now, batch_size, skip_locked=True)
    ids = list(User.objects.filter(suspended_until__lte=now).values_list("id", flat=True)[:batch_size])
    for identifier in ids:
        with transaction.atomic():
            options = {"skip_locked": True} if connection.features.has_select_for_update_skip_locked else {}
            owner = User.objects.select_for_update(**options).filter(pk=identifier).first()
            if owner:
                counts["restored_users"] += int(_restore_expired(owner, now))
    return counts


def _preflight(actor, booking_id=None, resource_id=None, now=None):
    owner_id = actor.pk
    if booking_id is not None:
        record = (
            Booking.objects.filter(pk=integer(booking_id, "booking_id"))
            .values("owner_id", "resource_id")
            .first()
        )
        if record:
            if actor.pk != record["owner_id"] and actor.role != "ADMIN":
                raise AppError(403, "OWNER_REQUIRED", "You may only manage your own bookings.")
            owner_id, resource_id = record["owner_id"], record["resource_id"]
    refresh_owner(owner_id, now=now)
    if resource_id is not None:
        refresh_resource(integer(resource_id, "resource_id"), now=now)


@database_errors
def create_booking(actor, data, *, now=None):
    fields(data, CREATE_FIELDS, {"resource_id", "start_at", "end_at", "booking_reason"})
    now = current_time(now)
    resource_id = integer(data["resource_id"], "resource_id")
    start, end = timestamp(data["start_at"], "start_at"), timestamp(data["end_at"], "end_at")
    reason = text(data["booking_reason"], "booking_reason", required=True)
    special = data.get("is_special", False)
    if not isinstance(special, bool):
        raise AppError(422, "INVALID_INPUT", "is_special must be a boolean.")
    _preflight(actor, resource_id=resource_id, now=now)
    with transaction.atomic():
        owner = lock_actor(actor)
        _restore_expired(owner, now)
        resource = lock_resource(resource_id)
        source = None
        if data.get("takeover_of") is not None:
            source = Booking.objects.filter(pk=integer(data["takeover_of"], "takeover_of")).first()
            if source is not None and source.owner_id == owner.pk:
                raise AppError(
                    403,
                    "OWN_TAKEOVER_FORBIDDEN",
                    "You cannot use your own released booking to bypass daily limits.",
                )
            if (
                source is None
                or source.resource_id != resource.pk
                or source.status != "CANCELLED"
                or source.cancel_reason not in {"NO_SHOW", "CANCEL_APPROVED"}
                or end != source.end_at
                or start < source.start_at
                or start < now
                or source.end_at <= now
            ):
                raise AppError(
                    409, "INVALID_TAKEOVER", "This released booking has no matching remaining interval."
                )
        validate_booking(owner, resource, start, end, now, special=special, takeover=source is not None)
        evidence = validate_evidence(owner, data) if special else {}
        if not special and any(data.get(field) for field in ("evidence_text", "evidence_url", "evidence_id")):
            raise AppError(422, "SPECIAL_REQUEST_REQUIRED", "Evidence belongs to a special approval request.")
        booking = Booking.objects.create(
            owner=owner,
            resource=resource,
            course=course_for(data, owner),
            start_at=start,
            end_at=end,
            reason=reason,
            status="PENDING" if special else "CONFIRMED",
            is_special=special,
            is_takeover=source is not None,
            takeover_of=source,
            quota_charged=source is None,
            created_at=now,
            updated_at=now,
            **evidence,
        )
        audit(owner, "BOOKING_REQUESTED" if special else "BOOKING_CREATED", booking, now)
        return booking


@database_errors
def update_booking(actor, booking_id, data, *, now=None):
    fields(data, {"version", "resource_id", "start_at", "end_at", "booking_reason", "course_id"}, {"version"})
    now = current_time(now)
    new_resource = integer(data["resource_id"], "resource_id") if "resource_id" in data else None
    _preflight(actor, booking_id, now=now)
    if new_resource:
        refresh_resource(new_resource, now=now)
    with transaction.atomic():
        actor = lock_actor(actor)
        owner, resources, booking = lock_booking(actor, booking_id, resource_id=new_resource)
        version(booking, data)
        if booking.status != "CONFIRMED" or booking.start_at <= now or booking.is_takeover:
            raise AppError(
                409,
                "BOOKING_NOT_EDITABLE",
                "Only a future confirmed ordinary reservation can be rescheduled.",
            )
        if not policy.before_booking_date(booking, now) and set(data) - {"version", "booking_reason"}:
            raise AppError(
                409,
                "SAME_DAY_CHANGE_FORBIDDEN",
                "On the booking's UTC usage date, only its reason can be changed before it starts.",
            )
        if booking.is_special and set(data) - {"version", "booking_reason", "course_id"}:
            raise AppError(
                409,
                "REAPPROVAL_REQUIRED",
                "Cancel and submit a new special request to change its resource or time.",
            )
        resource = resources[new_resource or booking.resource_id]
        start = timestamp(data["start_at"], "start_at") if "start_at" in data else booking.start_at
        end = timestamp(data["end_at"], "end_at") if "end_at" in data else booking.end_at
        validate_booking(owner, resource, start, end, now, special=booking.is_special, excluding=booking.pk)
        changes = {"resource": resource, "start_at": start, "end_at": end}
        if "booking_reason" in data:
            changes["reason"] = text(data["booking_reason"], "booking_reason", required=True)
        if "course_id" in data:
            changes["course"] = course_for(data, owner)
        save_booking(booking, changes, now)
        audit(actor, "BOOKING_UPDATED", booking, now, version=booking.version)
        return booking


@database_errors
def booking_action(actor, booking_id, action, data, *, now=None):
    fields(data, {"version", "card_id"} if action == "check-in" else {"version"}, {"version"})
    now = current_time(now)
    _preflight(actor, booking_id, now=now)
    with transaction.atomic():
        actor = lock_actor(actor)
        owner, _, booking = lock_booking(actor, booking_id)
        version(booking, data)
        if action == "cancel":
            if booking.status not in {"PENDING", "CONFIRMED"}:
                raise AppError(409, "CANNOT_CANCEL", "This booking cannot be cancelled in its current state.")
            if not policy.before_booking_date(booking, now):
                raise AppError(
                    409,
                    "CANCELLATION_DEADLINE_PASSED",
                    "Cancel before the booking's UTC usage date. Same-day cancellation is not available.",
                )
            changes = {"status": "CANCELLED", "cancel_reason": "USER_CANCELLED", "quota_charged": False}
            save_booking(booking, changes, now)
        elif action == "check-in":
            if actor.pk != owner.pk:
                raise AppError(403, "OWNER_REQUIRED", "Only the responsible booking owner can check in.")
            if booking.status not in {"CONFIRMED", "CANCEL_PENDING"} or booking.checkin_at is not None:
                raise AppError(409, "CANNOT_CHECK_IN", "This booking is not waiting for check-in.")
            policy.require_eligible(owner, booking.resource)
            if not booking.start_at - timedelta(minutes=15) <= now <= policy.checkin_deadline(booking):
                raise AppError(
                    409, "CHECKIN_WINDOW_CLOSED", "Check in within fifteen minutes before or after the start."
                )
            supplied = text(data.get("card_id", ""), "card_id", 200, required=True)
            if not owner.card_digest or not hmac.compare_digest(
                owner.card_digest, blind_index(supplied, "card")
            ):
                raise AppError(403, "CARD_MISMATCH", "Use the responsible booking owner's registered card.")
            occupied = (
                Booking.objects.filter(
                    resource=booking.resource,
                    checkin_at__isnull=False,
                    checkout_at__isnull=True,
                    status__in={"CHECKED_IN", "CANCEL_PENDING"},
                )
                .exclude(pk=booking.pk)
                .exists()
            )
            current_hold = (
                Booking.objects.filter(
                    resource=booking.resource,
                    status__in=policy.HOLDING_STATUSES,
                    start_at__lte=now,
                    end_at__gt=now,
                )
                .exclude(pk=booking.pk)
                .exists()
            )
            if occupied or current_hold:
                raise AppError(
                    409,
                    "RESOURCE_IN_USE",
                    "This resource is currently in use or reserved by another booking.",
                )
            changes = {"checkin_at": now}
            if booking.status != "CANCEL_PENDING":
                changes["status"] = "CHECKED_IN"
            save_booking(booking, changes, now)
        elif action == "check-out":
            if actor.pk != owner.pk:
                raise AppError(403, "OWNER_REQUIRED", "Only the responsible booking owner can check out.")
            if (
                booking.checkin_at is None
                or booking.checkout_at is not None
                or booking.status not in {"CHECKED_IN", "CANCEL_PENDING"}
            ):
                raise AppError(409, "CANNOT_CHECK_OUT", "Check in before checking out.")
            if now < policy.checkout_available_at(booking):
                raise AppError(
                    409,
                    "CHECKOUT_WINDOW_CLOSED",
                    "Check out from thirty minutes before the end, but not before the booking starts.",
                )
            save_booking(booking, {"checkout_at": now, "status": "COMPLETED"}, now)
        else:
            raise AppError(404, "UNKNOWN_ACTION", "This booking action does not exist.")
        audit(actor, "BOOKING_" + action.replace("-", "_").upper(), booking, now, version=booking.version)
        return booking


@database_errors
def decide_booking(admin, booking_id, data, *, now=None):
    fields(data, {"version", "decision", "reason"}, {"version", "decision", "reason"})
    now = current_time(now)
    reason = text(data["reason"], "reason", required=True)
    if not isinstance(data["decision"], str) or data["decision"] not in {"APPROVE", "REJECT"}:
        raise AppError(422, "INVALID_DECISION", "Use APPROVE or REJECT.")
    require_admin(admin)
    _preflight(admin, booking_id, now=now)
    with transaction.atomic():
        admin = lock_actor(admin)
        require_admin(admin)
        owner, _, booking = lock_booking(admin, booking_id)
        version(booking, data)
        changes = {"decision_reason": reason, "decided_by": admin, "decided_at": now}
        if booking.status == "PENDING":
            if data["decision"] == "APPROVE":
                validate_booking(
                    owner,
                    booking.resource,
                    booking.start_at,
                    booking.end_at,
                    now,
                    special=True,
                    takeover=booking.is_takeover,
                    excluding=booking.pk,
                )
                changes["status"] = "CONFIRMED"
            else:
                changes.update(status="REJECTED", quota_charged=False, cancel_reason="APPROVAL_REJECTED")
        elif booking.status == "CANCEL_PENDING":
            if data["decision"] == "APPROVE":
                changes.update(status="CANCELLED", quota_charged=False, cancel_reason="CANCEL_APPROVED")
                if booking.checkin_at is not None:
                    changes["checkout_at"] = now
            else:
                changes["status"] = "CHECKED_IN" if booking.checkin_at is not None else "CONFIRMED"
        else:
            raise AppError(
                409, "NOT_AWAITING_APPROVAL", "This booking is not awaiting an administrative decision."
            )
        save_booking(booking, changes, now)
        if booking.status == "CONFIRMED":
            _settle_locked(owner, booking, now)
        audit(admin, "BOOKING_DECISION", booking, now, decision=data["decision"], status=booking.status)
        return booking


@database_errors
def revoke_no_show(admin, event_id, data, *, now=None):
    fields(data, {"reason"}, {"reason"})
    now = current_time(now)
    reason = text(data["reason"], "reason", required=True)
    require_admin(admin)
    with transaction.atomic():
        admin = lock_actor(admin)
        require_admin(admin)
        owner_id = (
            NoShow.objects.filter(pk=integer(event_id, "event_id")).values_list("user_id", flat=True).first()
        )
        if owner_id is None:
            raise AppError(404, "NO_SHOW_NOT_FOUND", "This no-show event does not exist.")
        owner = User.objects.select_for_update().get(pk=owner_id)
        event = NoShow.objects.select_for_update().get(pk=event_id)
        if event.revoked_at is not None:
            raise AppError(409, "ALREADY_REVOKED", "This no-show event was already revoked.")
        event.revoked_at, event.revoked_by, event.revocation_reason = now, admin, reason
        event.save(update_fields={"revoked_at", "revoked_by", "revocation_reason"})
        _restore_expired(owner, now)
        _recompute_penalty(owner, now)
        Notification.objects.get_or_create(
            event_key=f"no-show-revoked:{event.pk}",
            defaults={
                "owner": owner,
                "kind": "PENALTY_REVOKED",
                "message": "An administrator revoked an incorrect no-show. Cancelled bookings must be reserved again.",
                "created_at": now,
            },
        )
        audit(admin, "NO_SHOW_REVOKED", event, now)
        return event
