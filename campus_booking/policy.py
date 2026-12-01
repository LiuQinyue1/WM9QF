"""可注入的原型预约规则；默认值应由利益相关者确认。"""
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import datetime, timedelta, tzinfo, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from .errors import AppError

HOUR = timedelta(hours=1)
ZERO = timedelta(0)


class LondonTimezone(tzinfo):
    """无 IANA 数据时的现代英国夏令时后备实现（1996 年以后规则）。"""
    @staticmethod
    def _boundary(year, month):
        last = monthrange(year, month)[1]
        day = last - (datetime(year, month, last).weekday() + 1) % 7
        return datetime(year, month, day, 1)

    def utcoffset(self, dt):
        if dt is None:
            return ZERO
        value = dt.replace(tzinfo=None)
        start, end = self._boundary(dt.year, 3), self._boundary(dt.year, 10)
        if value < start or value >= end + HOUR:
            return ZERO
        if start <= value < start + HOUR:
            return HOUR if dt.fold else ZERO
        if end <= value < end + HOUR:
            return ZERO if dt.fold else HOUR
        return HOUR

    def dst(self, dt):
        return self.utcoffset(dt)

    def tzname(self, dt):
        return 'BST' if self.utcoffset(dt) else 'GMT'

    def fromutc(self, dt):
        if dt.tzinfo is not self:
            raise ValueError('fromutc requires this timezone')
        value = dt.replace(tzinfo=None)
        start, end = self._boundary(dt.year, 3), self._boundary(dt.year, 10)
        offset = HOUR if start <= value < end else ZERO
        return (value + offset).replace(tzinfo=self, fold=int(end <= value < end + HOUR))


def campus_timezone():
    try:
        return ZoneInfo('Europe/London')
    except ZoneInfoNotFoundError:
        return LondonTimezone()


def integer(value, name, minimum=0, maximum=9223372036854775807):
    if isinstance(value, bool) or (not isinstance(value, (int, str))):
        raise AppError(422, 'INVALID_INPUT', f'{name} must be an integer.')
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise AppError(422, 'INVALID_INPUT', f'{name} must be an integer.') from None
    if number < minimum or number > maximum or (isinstance(value, str) and str(number) != value.strip()):
        raise AppError(422, 'INVALID_INPUT', f'{name} is outside the allowed range.')
    return number


def text(value, name, maximum=500, empty=False):
    if not isinstance(value, str):
        raise AppError(422, 'INVALID_INPUT', f'{name} must be text.')
    value = value.strip()
    if (not empty and not value) or len(value) > maximum:
        raise AppError(422, 'INVALID_INPUT', f'{name} is empty or too long.')
    return value


@dataclass
class Policy:
    slot_minutes: int = 15
    checkin_early_minutes: int = 15
    checkin_grace_minutes: int = 15
    no_show_limit: int = 4
    suspension_months: int = 1
    timezone: tzinfo = field(default_factory=campus_timezone)

    def __post_init__(self):
        if self.slot_minutes < 1 or self.checkin_early_minutes < 0 or self.checkin_grace_minutes < 1 or self.no_show_limit < 1 or self.suspension_months < 1:
            raise ValueError('Policy values must be positive (early check-in may be zero).')

    def deadline(self, booking):
        return min(booking['start_at'] + self.checkin_grace_minutes * 60, booking['end_at'])

    def checkin_opens(self, booking):
        return booking['start_at'] - self.checkin_early_minutes * 60

    def add_calendar_months(self, timestamp, months=None):
        local = datetime.fromtimestamp(timestamp, self.timezone)
        total = local.year * 12 + local.month - 1 + (months if months is not None else self.suspension_months)
        year, month0 = divmod(total, 12)
        month = month0 + 1
        day = min(local.day, monthrange(year, month)[1])
        return int(local.replace(year=year, month=month, day=day).timestamp())

    def validate_interval(self, start, end, now=None, future=False, slots=False):
        start, end = integer(start, 'start_at'), integer(end, 'end_at')
        if end <= start or end > 253402300799:
            raise AppError(422, 'INVALID_INTERVAL', 'End time must be later than start time.')
        if slots and (start % (self.slot_minutes * 60) or end % (self.slot_minutes * 60)):
            raise AppError(422, 'INVALID_SLOT', f'Booking times must align to {self.slot_minutes}-minute boundaries.')
        if future and start <= now:
            raise AppError(422, 'PAST_BOOKING', 'New and rescheduled bookings must start in the future.')
        return start, end

    def settings(self):
        return dict(slot_minutes=self.slot_minutes, checkin_early_minutes=self.checkin_early_minutes,
                    checkin_grace_minutes=self.checkin_grace_minutes, no_show_limit=self.no_show_limit,
                    suspension_months=self.suspension_months, timezone='Europe/London',
                    policy_note='Prototype defaults awaiting stakeholder agreement.')
