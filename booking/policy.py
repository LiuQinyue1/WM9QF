"""Centralized UTC booking rules; approval workflows do not bypass mandatory resource-access restrictions."""

import calendar
from datetime import datetime, time, timedelta, timezone

from .errors import AppError

HOLDING_STATUSES = ("PENDING", "CONFIRMED", "CHECKED_IN", "CANCEL_PENDING")
SLOT_MINUTES = 15
MAX_BOOKING_HOURS = 2
DAILY_RESOURCE_LIMIT = 3
NORMAL_WINDOW_DAYS = 7


def utc_datetime(value, field="time"):
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise AppError(422, "INVALID_TIME", f"{field} must use UTC with a timezone.")
        return value.astimezone(timezone.utc)
    if not isinstance(value, int) or isinstance(value, bool):
        raise AppError(422, "INVALID_TIME", f"{field} must be an integer UTC Unix timestamp.")
    try:
        return datetime.fromtimestamp(value, timezone.utc)
    except (ValueError, OverflowError, OSError) as error:
        raise AppError(422, "INVALID_TIME", f"{field} is outside the supported range.") from error


def eligible(user, resource):
    if not user.is_active:
        return False
    role, kind = user.role, resource.type_code
    if kind == "SPECIALIST_EQUIPMENT":
        return (
            role in {"STUDENT", "TEACHER"}
            and resource.department_id is not None
            and user.department_id == resource.department_id
        )
    if role == "STUDENT":
        return kind in {"STUDY_ROOM", "GROUP_WORK", "COMPUTER_LAB"}
    if role == "TEACHER":
        if kind == "COMPUTER_LAB":
            return user.department_id is not None and user.department.code in {"CS", "ENG", "MATH"}
        return kind in {"CLASSROOM", "ACADEMIC_SUPPORT"}
    return False


def require_eligible(user, resource):
    if not eligible(user, resource):
        raise AppError(403, "RESOURCE_ACCESS_DENIED", "Your role or department cannot book this resource.")
    if resource.status != "ACTIVE":
        raise AppError(409, "RESOURCE_UNAVAILABLE", "This resource is currently unavailable.")


def validate_slot(start, end, now, *, allow_now=False):
    start, end, now = (utc_datetime(value) for value in (start, end, now))
    if start < now or (start == now and not allow_now):
        raise AppError(422, "PAST_BOOKING", "The booking must start in the future.")
    if any(value.second or value.microsecond or value.minute % SLOT_MINUTES for value in (start, end)):
        raise AppError(422, "INVALID_SLOT", "Start and end times must use 15-minute boundaries.")
    if start.date() != end.date() or start.time() < time(9) or end.time() > time(21):
        raise AppError(
            422, "OUTSIDE_OPENING_HOURS", "Bookings must remain within 09:00–21:00 UTC on one day."
        )
    if not timedelta(minutes=SLOT_MINUTES) <= end - start <= timedelta(hours=MAX_BOOKING_HOURS):
        raise AppError(422, "INVALID_DURATION", "A booking must last between 15 minutes and two hours.")
    if start.date() > now.date() + timedelta(days=90):
        raise AppError(422, "WINDOW_TOO_FAR", "Bookings cannot be more than 90 days ahead.")


def special_reasons(user, resource, start, end, now):
    start, now = utc_datetime(start), utc_datetime(now)
    reasons = []
    if start.date() >= now.date() + timedelta(days=NORMAL_WINDOW_DAYS):
        reasons.append("OUTSIDE_BOOKING_WINDOW")
    if user.suspended_until and user.suspended_until > now:
        reasons.append("BOOKING_SUSPENDED")
    return reasons


def suspension_end(now):
    now = utc_datetime(now)
    year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
    day = min(now.day, calendar.monthrange(year, month)[1])
    return datetime(year, month, day, tzinfo=timezone.utc)


def checkin_deadline(booking):
    return min(booking.start_at + timedelta(minutes=15), booking.end_at)


def before_booking_date(booking, now):
    """Cancellation and rescheduling close at midnight UTC on the usage date."""
    return utc_datetime(now).date() < utc_datetime(booking.start_at).date()


def checkout_available_at(booking):
    """Allow checkout up to thirty minutes early, but never before the start."""
    return max(booking.start_at, booking.end_at - timedelta(minutes=30))
