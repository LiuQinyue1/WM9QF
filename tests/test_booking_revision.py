"""UTC date, attendance, rescheduling and same-day availability regression tests."""

from datetime import timedelta, timezone
from unittest.mock import patch

from django.test import TestCase

from booking import policy, services
from booking.errors import AppError
from booking.serializers import booking_data
from tests.helpers import NOW, Fixtures, epoch


class BookingRevisionTests(Fixtures, TestCase):
    def action(self, booking, action, now, actor=None, **extra):
        booking.refresh_from_db()
        return services.booking_action(
            actor or self.student,
            booking.pk,
            action,
            {"version": booking.version, **extra},
            now=now,
        )

    def assert_error(self, code, function, *args, **kwargs):
        with self.assertRaises(AppError) as caught:
            function(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def test_same_day_next_quarter_hour_remains_available(self):
        now = NOW.replace(hour=14, minute=12)
        start = NOW.replace(hour=14, minute=15)
        booking = services.create_booking(self.student, self.payload(start=start), now=now)
        self.assertEqual((booking.start_at, booking.status), (start, "CONFIRMED"))

    def test_elapsed_slot_rejected_and_next_quarter_accepted_one_second_later(self):
        now = NOW.replace(hour=14, minute=15, second=1)
        self.assert_error(
            "PAST_BOOKING", services.create_booking, self.student,
            self.payload(start=now.replace(second=0)), now=now,
        )
        self.assert_error(
            "INVALID_SLOT", services.create_booking, self.student,
            self.payload(start=now.replace(minute=16, second=0)), now=now,
        )
        booking = services.create_booking(
            self.student, self.payload(start=now.replace(minute=30, second=0)), now=now,
        )
        self.assertEqual(booking.start_at.minute, 30)

    def test_cancel_allowed_one_second_before_usage_date_for_pending_and_confirmed(self):
        tomorrow = NOW + timedelta(days=1)
        now = tomorrow.replace(hour=0) - timedelta(seconds=1)
        for status, resource in (("PENDING", self.room), ("CONFIRMED", self.room2)):
            with self.subTest(status=status):
                booking = self.raw(resource=resource, start=tomorrow.replace(hour=10), status=status)
                cancelled = self.action(booking, "cancel", now)
                self.assertEqual(cancelled.status, "CANCELLED")
                self.assertFalse(cancelled.quota_charged)
                self.assertLess(booking.start_at - now, timedelta(hours=24))

    def test_same_day_midnight_cancel_rejected_for_owner_and_admin_all_pending_states(self):
        midnight = NOW.replace(hour=0)
        for index, (status, actor) in enumerate((
            ("PENDING", self.student), ("CONFIRMED", self.student),
            ("PENDING", self.admin), ("CONFIRMED", self.admin),
        )):
            with self.subTest(status=status, actor=actor.username):
                booking = self.raw(start=NOW.replace(hour=10 + index), status=status)
                self.assert_error(
                    "CANCELLATION_DEADLINE_PASSED", self.action, booking, "cancel", midnight, actor=actor,
                )
                booking.refresh_from_db()
                self.assertEqual((booking.status, booking.version), (status, 1))
                self.assertTrue(booking.quota_charged)

    def test_utc_date_controls_deadline_even_when_caller_datetime_has_another_offset(self):
        booking = self.raw()
        # Local 01:00 on the usage date is still the previous UTC date at +02:00.
        before = NOW.replace(hour=1, tzinfo=timezone(timedelta(hours=2)))
        self.assertTrue(policy.before_booking_date(booking, before))
        self.assertFalse(policy.before_booking_date(booking, before + timedelta(hours=1)))
        self.assertEqual(self.action(booking, "cancel", before).status, "CANCELLED")

    def test_same_day_reschedule_shortening_resource_and_course_changes_are_blocked(self):
        booking = self.raw()
        original = (booking.start_at, booking.end_at, booking.resource_id, booking.reason, booking.version)
        attempts = (
            {"start_at": epoch(booking.start_at + timedelta(days=1)),
             "end_at": epoch(booking.end_at + timedelta(days=1))},
            {"end_at": epoch(booking.end_at - timedelta(minutes=15))},
            {"resource_id": self.room2.pk},
            {"resource_id": booking.resource_id},
            {"course_id": None},
        )
        for actor in (self.student, self.admin):
            for change in attempts:
                with self.subTest(actor=actor.username, change=change):
                    self.assert_error(
                        "SAME_DAY_CHANGE_FORBIDDEN", services.update_booking, actor, booking.pk,
                        {"version": booking.version, "booking_reason": "Must not save", **change}, now=NOW,
                    )
                    booking.refresh_from_db()
                    self.assertEqual(
                        (booking.start_at, booking.end_at, booking.resource_id, booking.reason, booking.version),
                        original,
                    )

    def test_same_day_reason_only_edit_is_supported_before_start(self):
        booking = self.raw()
        result = services.update_booking(
            self.student, booking.pk, {"version": booking.version, "booking_reason": "Updated purpose"}, now=NOW,
        )
        self.assertEqual(result.reason, "Updated purpose")
        self.assertEqual((result.start_at, result.end_at), (booking.start_at, booking.end_at))

    def test_future_day_reschedule_remains_supported(self):
        booking = self.raw(start=NOW.replace(hour=10) + timedelta(days=1))
        start, end = booking.start_at + timedelta(hours=1), booking.end_at + timedelta(hours=1)
        result = services.update_booking(
            self.student, booking.pk,
            {"version": booking.version, "start_at": epoch(start), "end_at": epoch(end),
             "resource_id": self.room2.pk}, now=NOW,
        )
        self.assertEqual((result.start_at, result.end_at, result.resource_id), (start, end, self.room2.pk))

    def test_server_clock_blocks_midnight_change_and_payload_cannot_override_clock(self):
        booking = self.raw()
        data = {"version": booking.version, "start_at": epoch(booking.start_at + timedelta(days=1))}
        with patch("booking.clock.now", return_value=NOW.replace(hour=0)):
            self.assert_error("SAME_DAY_CHANGE_FORBIDDEN", services.update_booking, self.student, booking.pk, data)
            self.assert_error(
                "CANCELLATION_DEADLINE_PASSED", services.booking_action,
                self.student, booking.pk, "cancel", {"version": booking.version},
            )
            with self.assertRaises(AppError) as caught:
                services.booking_action(
                    self.student, booking.pk, "cancel",
                    {"version": booking.version, "now": epoch(NOW - timedelta(days=1))},
                )
            self.assertEqual(caught.exception.status, 422)

    def test_checkout_rejected_one_second_before_threshold_and_accepted_at_threshold(self):
        booking = self.raw()
        self.action(booking, "check-in", NOW.replace(hour=9, minute=45), card_id="CARD-student")
        threshold = NOW.replace(hour=10, minute=30)
        self.assert_error("CHECKOUT_WINDOW_CLOSED", self.action, booking, "check-out", threshold - timedelta(seconds=1))
        booking.refresh_from_db()
        self.assertEqual(booking.status, "CHECKED_IN")
        self.assertIsNone(booking.checkout_at)
        result = self.action(booking, "check-out", threshold)
        self.assertEqual((result.status, result.checkout_at), ("COMPLETED", threshold))

    def test_short_booking_checkout_cannot_be_before_start(self):
        for duration, resource in ((15, self.room), (30, self.room2)):
            with self.subTest(duration=duration):
                start = NOW.replace(hour=10)
                booking = self.raw(resource=resource, start=start, end=start + timedelta(minutes=duration))
                self.action(booking, "check-in", start - timedelta(minutes=15), card_id="CARD-student")
                self.assertEqual(policy.checkout_available_at(booking), start)
                self.assert_error("CHECKOUT_WINDOW_CLOSED", self.action, booking, "check-out", start - timedelta(seconds=1))
                self.assertEqual(self.action(booking, "check-out", start).status, "COMPLETED")

    def test_checkout_requires_attendance_and_ownership_but_has_no_late_cutoff(self):
        booking = self.raw()
        self.assert_error("CANNOT_CHECK_OUT", self.action, booking, "check-out", NOW)
        self.action(booking, "check-in", booking.start_at, card_id="CARD-student")
        late = booking.end_at + timedelta(hours=1)
        self.assert_error("OWNER_REQUIRED", self.action, booking, "check-out", late, actor=self.admin)
        result = self.action(booking, "check-out", late)
        self.assertEqual((result.status, result.checkout_at), ("COMPLETED", late))

    def test_checkin_still_accepts_both_fifteen_minute_boundaries(self):
        for start, offset, resource in (
            (NOW.replace(hour=10), -15, self.room), (NOW.replace(hour=12), 15, self.room2),
        ):
            with self.subTest(offset=offset):
                booking = self.raw(start=start, resource=resource)
                result = self.action(booking, "check-in", start + timedelta(minutes=offset), card_id="CARD-student")
                self.assertEqual(result.status, "CHECKED_IN")

    def test_serializer_exposes_reason_only_edit_on_usage_date_without_cancel(self):
        booking = self.raw()
        with patch("booking.clock.now", return_value=NOW):
            data = booking_data(booking, self.student)
        self.assertIn("edit", data["actions"])
        self.assertNotIn("cancel", data["actions"])
        self.assertFalse(data["time_editable"])
        self.assertTrue(data["reason_only_edit"])
        self.assertEqual(data["checkout_available_at"], epoch(booking.end_at - timedelta(minutes=30)))

    def test_serializer_allows_future_cancel_and_time_edit_but_hides_same_day_pending_cancel(self):
        future = self.raw(start=NOW.replace(hour=10) + timedelta(days=1))
        pending = self.raw(status="PENDING")
        with patch("booking.clock.now", return_value=NOW):
            data = booking_data(future, self.student)
            pending_data = booking_data(pending, self.admin)
        self.assertTrue(data["time_editable"])
        self.assertFalse(data["reason_only_edit"])
        self.assertIn("cancel", data["actions"])
        self.assertNotIn("cancel", pending_data["actions"])

    def test_serializer_checkout_action_matches_exact_server_threshold(self):
        booking = self.raw(status="CHECKED_IN", checkin_at=NOW.replace(hour=10))
        threshold = NOW.replace(hour=10, minute=30)
        with patch("booking.clock.now", return_value=threshold - timedelta(seconds=1)):
            self.assertNotIn("check-out", booking_data(booking, self.student)["actions"])
        with patch("booking.clock.now", return_value=threshold):
            self.assertIn("check-out", booking_data(booking, self.student)["actions"])
            self.assertNotIn("check-out", booking_data(booking, self.admin)["actions"])
