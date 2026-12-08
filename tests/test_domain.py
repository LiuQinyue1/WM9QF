"""Appointment lifecycle and priority rules; services interact directly with the actual ORM and transactions."""

from datetime import datetime, timedelta, timezone

from django.db import IntegrityError, transaction
from django.test import TestCase

from booking import services
from booking.errors import AppError
from booking.models import Booking, NoShow, Notification
from tests.helpers import NOW, Fixtures, epoch


class DomainTests(Fixtures, TestCase):
    def create(self, actor=None, data=None, now=NOW, **extra):
        return services.create_booking(actor or self.student, data or self.payload(**extra), now=now)

    def error(self, status, function, *args, **kwargs):
        with self.assertRaises(AppError) as caught:
            function(*args, **kwargs)
        self.assertEqual(caught.exception.status, status)
        return caught.exception

    def action(self, booking, action, actor=None, now=NOW, **extra):
        booking.refresh_from_db()
        return services.booking_action(
            actor or self.student, booking.id, action, {"version": booking.version, **extra}, now=now
        )

    def decide(self, booking, decision, now=NOW):
        booking.refresh_from_db()
        return services.decide_booking(
            self.admin,
            booking.id,
            {"version": booking.version, "decision": decision, "reason": "Reviewed evidence"},
            now=now,
        )

    def test_all_student_departments_can_book_public_resource_types(self):
        for day, actor in enumerate((self.student, self.second, self.third), start=1):
            for index, resource in enumerate((self.room, self.group, self.computer)):
                start = NOW + timedelta(days=day, hours=index + 1)
                with self.subTest(actor=actor.username, resource=resource.type_code):
                    self.assertEqual(
                        self.create(actor, self.payload(resource, start=start)).status, "CONFIRMED"
                    )

    def test_specialist_matches_specific_department_even_with_special_request(self):
        self.assertEqual(self.create(data=self.payload(self.chemical)).status, "CONFIRMED")
        for special in (False, True):
            self.error(
                403,
                self.create,
                self.second,
                self.payload(self.chemical, is_special=special, evidence_text="Please allow it"),
            )
        self.assertEqual(self.create(self.second, self.payload(self.physical)).status, "CONFIRMED")

    def test_teacher_classroom_and_support_only(self):
        self.assertEqual(self.create(self.teacher, self.payload(self.classroom)).status, "CONFIRMED")
        for resource in (self.classroom, self.support):
            for special in (False, True):
                self.error(
                    403,
                    self.create,
                    self.student,
                    self.payload(resource, is_special=special, evidence_text="Evidence"),
                )
        self.error(403, self.create, self.teacher, self.payload(self.room))
        self.error(403, self.create, self.other, self.payload(self.computer))

    def test_reason_required_and_privileged_input_rejected(self):
        for reason in ("", "  ", None):
            self.error(422, self.create, data=self.payload(booking_reason=reason))
        self.error(422, self.create, data=self.payload(user_id=self.second.id))
        self.error(422, self.create, data=self.payload(status="CHECKED_IN"))
        self.assertEqual(Booking.objects.count(), 0)

    def test_invalid_time_inputs_do_not_write(self):
        for start in (True, 1.5, "2030-01-15T10:00:00Z", None):
            data = self.payload()
            data["start_at"] = start
            self.error(422, self.create, data=data)
        self.assertEqual(Booking.objects.count(), 0)

    def test_grid_hours_duration_and_day_boundaries(self):
        for start, end in (
            (NOW.replace(hour=8, minute=45), NOW.replace(hour=9)),
            (NOW.replace(hour=20), NOW.replace(hour=21, minute=15)),
            (NOW.replace(hour=9, minute=5), NOW.replace(hour=10, minute=5)),
            (NOW.replace(hour=9), NOW.replace(hour=11, minute=15)),
            (NOW.replace(hour=10), NOW.replace(hour=10)),
            (NOW.replace(hour=10), NOW.replace(hour=9)),
        ):
            with self.subTest(start=start, end=end):
                self.error(422, self.create, data=self.payload(start=start, end=end))
        first = self.create(data=self.payload(start=NOW.replace(hour=9), end=NOW.replace(hour=11)))
        last = self.create(data=self.payload(start=NOW.replace(hour=20, minute=45), end=NOW.replace(hour=21)))
        self.assertEqual((first.status, last.status), ("CONFIRMED", "CONFIRMED"))

    def test_seven_day_window_and_special_evidence(self):
        allowed = NOW.replace(hour=10) + timedelta(days=6)
        self.create(data=self.payload(start=allowed))
        outside = allowed + timedelta(days=1)
        self.error(403, self.create, data=self.payload(start=outside))
        self.error(422, self.create, data=self.payload(start=outside, is_special=True))
        pending = self.create(
            data=self.payload(start=outside, is_special=True, evidence_text="Scheduled conference")
        )
        self.assertEqual(pending.status, "PENDING")

    def test_three_bookings_per_owner_resource_day_is_hard_limit(self):
        for hour in (9, 10, 11):
            self.create(data=self.payload(start=NOW.replace(hour=hour)))
        self.error(403, self.create, data=self.payload(start=NOW.replace(hour=12)))
        self.error(
            403,
            self.create,
            data=self.payload(start=NOW.replace(hour=12), is_special=True, evidence_text="Evidence"),
        )
        self.assertEqual(
            self.create(data=self.payload(self.room2, start=NOW.replace(hour=12))).status, "CONFIRMED"
        )
        self.assertEqual(
            self.create(data=self.payload(start=NOW.replace(hour=10) + timedelta(days=1))).status, "CONFIRMED"
        )

    def test_teacher_support_four_hour_limit_can_enter_review(self):
        self.create(self.teacher, self.payload(self.support, NOW.replace(hour=9), NOW.replace(hour=11)))
        self.create(self.teacher, self.payload(self.support2, NOW.replace(hour=11), NOW.replace(hour=13)))
        data = self.payload(self.support, start=NOW.replace(hour=13))
        self.error(403, self.create, self.teacher, data)
        pending = self.create(
            self.teacher, {**data, "is_special": True, "evidence_text": "Extra teaching duty"}
        )
        self.assertEqual(pending.status, "PENDING")

    def test_same_user_different_resources_cannot_overlap_but_adjacent_allowed(self):
        self.create()
        self.error(409, self.create, data=self.payload(self.room2))
        self.assertEqual(
            self.create(data=self.payload(self.room2, start=NOW.replace(hour=11))).status, "CONFIRMED"
        )

    def test_resource_conflict_and_database_last_defense(self):
        self.create()
        self.error(409, self.create, self.second, self.payload())
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.raw(owner=self.second)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.raw(resource=self.room2)

    def test_unavailable_resource_rejected_without_write(self):
        self.room.status = "MAINTENANCE"
        self.room.save(update_fields=["status"])
        self.error(409, self.create)
        self.assertFalse(Booking.objects.exists())

    def test_unknown_resource_is_clear_not_found(self):
        self.error(404, self.create, data=self.payload(resource_id=999999))

    def test_pending_holds_slot_and_rejection_releases(self):
        start = NOW.replace(hour=10) + timedelta(days=7)
        pending = self.create(data=self.payload(start=start, is_special=True, evidence_text="Evidence"))
        self.error(
            409,
            self.create,
            self.second,
            self.payload(start=start, is_special=True, evidence_text="Other evidence"),
        )
        rejected = self.decide(pending, "REJECT")
        self.assertEqual(rejected.status, "REJECTED")
        self.assertFalse(rejected.quota_charged)
        self.assertEqual(
            self.create(
                self.second, self.payload(start=start, is_special=True, evidence_text="Other evidence")
            ).status,
            "PENDING",
        )

    def test_pending_approval_rechecks_permissions_and_resource_status(self):
        start = NOW.replace(hour=10) + timedelta(days=7)
        pending = self.create(
            data=self.payload(self.chemical, start=start, is_special=True, evidence_text="Evidence")
        )
        self.student.department = self.phys
        self.student.save(update_fields=["department"])
        self.error(403, self.decide, pending, "APPROVE")
        pending.refresh_from_db()
        self.assertEqual(pending.status, "PENDING")

    def test_approval_is_admin_only_and_stale_version_rejected(self):
        start = NOW.replace(hour=10) + timedelta(days=7)
        pending = self.create(data=self.payload(start=start, is_special=True, evidence_text="Evidence"))
        data = {"version": pending.version, "decision": "APPROVE", "reason": "Reviewed"}
        self.error(403, services.decide_booking, self.teacher, pending.id, data, now=NOW)
        self.assertEqual(self.decide(pending, "APPROVE").status, "CONFIRMED")
        self.error(409, services.decide_booking, self.admin, pending.id, data, now=NOW)

    def test_pending_expiry_releases_without_absence(self):
        start = NOW.replace(hour=10) + timedelta(days=7)
        booking = self.create(data=self.payload(start=start, is_special=True, evidence_text="Evidence"))
        services.sweep_due(now=start)
        booking.refresh_from_db()
        self.assertIn(booking.status, ("CANCELLED", "REJECTED"))
        self.assertFalse(booking.quota_charged)
        self.assertFalse(NoShow.objects.exists())

    def test_previous_day_cancel_releases_quota(self):
        booking = self.create(data=self.payload(start=NOW.replace(hour=10) + timedelta(days=1)))
        cancelled = self.action(booking, "cancel")
        self.assertEqual(cancelled.status, "CANCELLED")
        self.assertFalse(cancelled.quota_charged)

    def test_same_day_cancel_is_rejected_without_creating_a_pending_request(self):
        booking = self.create()
        self.error(409, self.action, booking, "cancel")
        booking.refresh_from_db()
        self.assertEqual(booking.status, "CONFIRMED")
        services.sweep_due(now=NOW.replace(hour=10, minute=16))
        self.assertEqual(NoShow.objects.filter(booking=booking).count(), 1)

    def test_legacy_cancel_request_still_defers_no_show_and_can_be_approved(self):
        pending = self.raw(status="CANCEL_PENDING")
        services.sweep_due(now=NOW.replace(hour=10, minute=16))
        self.assertFalse(NoShow.objects.exists())
        pending.refresh_from_db()
        self.assertEqual(pending.status, "CANCEL_PENDING")
        approved = self.decide(pending, "APPROVE", now=NOW.replace(hour=10, minute=20))
        self.assertEqual(approved.status, "CANCELLED")
        self.assertFalse(approved.quota_charged)

    def test_legacy_cancel_rejection_uses_recorded_valid_checkin(self):
        booking = self.raw(status="CANCEL_PENDING")
        self.action(booking, "check-in", now=NOW.replace(hour=9, minute=45), card_id="CARD-student")
        booking.refresh_from_db()
        self.assertEqual(booking.status, "CANCEL_PENDING")
        restored = self.decide(booking, "REJECT", now=NOW.replace(hour=10, minute=20))
        self.assertEqual(restored.status, "CHECKED_IN")
        self.assertFalse(NoShow.objects.exists())

    def test_legacy_cancel_rejection_without_attendance_records_one_absence(self):
        booking = self.raw(status="CANCEL_PENDING")
        result = self.decide(booking, "REJECT", now=NOW.replace(hour=10, minute=20))
        self.assertEqual(result.status, "CANCELLED")
        self.assertEqual(NoShow.objects.filter(booking=booking).count(), 1)

    def test_checkin_inclusive_boundaries_and_owner_card(self):
        booking = self.create()
        self.error(
            409,
            self.action,
            booking,
            "check-in",
            now=NOW.replace(hour=9, minute=44, second=59),
            card_id="CARD-student",
        )
        self.error(
            403, self.action, booking, "check-in", now=NOW.replace(hour=9, minute=45), card_id="CARD-second"
        )
        self.error(
            403,
            self.action,
            booking,
            "check-in",
            actor=self.second,
            now=NOW.replace(hour=9, minute=45),
            card_id="CARD-second",
        )
        checked = self.action(booking, "check-in", now=NOW.replace(hour=9, minute=45), card_id="CARD-student")
        self.assertEqual(checked.checkin_at, NOW.replace(hour=9, minute=45))
        other = self.create(self.second, self.payload(self.room2))
        checked_last = self.action(
            other, "check-in", actor=self.second, now=NOW.replace(hour=10, minute=15), card_id="CARD-second"
        )
        self.assertEqual(checked_last.status, "CHECKED_IN")

    def test_no_show_settles_only_after_boundary_and_is_idempotent(self):
        booking = self.create()
        services.sweep_due(now=NOW.replace(hour=10, minute=15))
        self.assertFalse(NoShow.objects.exists())
        for _ in range(2):
            services.sweep_due(now=NOW.replace(hour=10, minute=15, second=1))
        booking.refresh_from_db()
        self.assertEqual((booking.status, booking.cancel_reason), ("CANCELLED", "NO_SHOW"))
        self.assertTrue(booking.quota_charged)
        self.assertEqual(NoShow.objects.count(), 1)
        self.assertEqual(Notification.objects.filter(owner=self.student, kind="WARNING").count(), 1)
        self.student.refresh_from_db()
        self.assertIsNone(self.student.suspended_until)

    def test_checkout_releases_and_records_server_time(self):
        booking = self.create()
        self.action(booking, "check-in", now=NOW.replace(hour=10), card_id="CARD-student")
        completed = self.action(booking, "check-out", now=NOW.replace(hour=10, minute=30))
        self.assertEqual(completed.status, "COMPLETED")
        self.assertEqual(completed.checkout_at, NOW.replace(hour=10, minute=30))
        self.assertEqual(
            self.create(
                self.second,
                self.payload(start=NOW.replace(hour=10, minute=30)),
                now=NOW.replace(hour=10, minute=29),
            ).status,
            "CONFIRMED",
        )

    def test_overrun_checkin_blocks_following_owner_until_checkout(self):
        first = self.create()
        next_booking = self.create(self.second, self.payload(start=NOW.replace(hour=11)))
        self.action(first, "check-in", now=NOW.replace(hour=10), card_id="CARD-student")
        self.error(
            409,
            self.action,
            next_booking,
            "check-in",
            actor=self.second,
            now=NOW.replace(hour=11),
            card_id="CARD-second",
        )
        self.action(first, "check-out", now=NOW.replace(hour=11, minute=1))
        self.assertEqual(
            self.action(
                next_booking,
                "check-in",
                actor=self.second,
                now=NOW.replace(hour=11, minute=2),
                card_id="CARD-second",
            ).status,
            "CHECKED_IN",
        )

    def test_takeover_reuses_remaining_slot_without_quota(self):
        source = self.create()
        now = NOW.replace(hour=10, minute=16)
        services.sweep_due(now=now)
        payload = self.payload(
            start=NOW.replace(hour=10, minute=30), end=NOW.replace(hour=11), takeover_of=source.id
        )
        replacement = self.create(self.second, payload, now=now)
        self.assertTrue(replacement.is_takeover)
        self.assertFalse(replacement.quota_charged)
        checked = self.action(
            replacement,
            "check-in",
            actor=self.second,
            now=NOW.replace(hour=10, minute=30),
            card_id="CARD-second",
        )
        self.assertEqual(checked.status, "CHECKED_IN")

    def test_non_grid_takeover_is_rejected_per_higher_priority_rule(self):
        source = self.create()
        services.sweep_due(now=NOW.replace(hour=10, minute=16))
        self.error(
            422,
            self.create,
            self.second,
            self.payload(
                start=NOW.replace(hour=10, minute=46), end=NOW.replace(hour=11), takeover_of=source.id
            ),
            now=NOW.replace(hour=10, minute=45),
        )

    def test_no_show_does_not_refund_daily_booking_quota(self):
        for hour in (9, 10, 11):
            self.raw(
                start=NOW.replace(hour=hour), status="CANCELLED", cancel_reason="NO_SHOW", quota_charged=True
            )
        self.error(403, self.create, data=self.payload(start=NOW.replace(hour=13)), now=NOW.replace(hour=12))

    def test_second_absence_suspends_and_cancels_future_ordinary_not_approved_special(self):
        old = self.raw(
            start=NOW.replace(hour=10) - timedelta(days=1), status="CANCELLED", cancel_reason="NO_SHOW"
        )
        NoShow.objects.create(
            booking=old, user=self.student, occurred_at=old.start_at + timedelta(minutes=15)
        )
        current = self.create()
        future = self.create(data=self.payload(start=NOW.replace(hour=10) + timedelta(days=1)))
        special = self.raw(start=NOW.replace(hour=12) + timedelta(days=1), is_special=True)
        pending = self.raw(
            start=NOW.replace(hour=14) + timedelta(days=1),
            status="PENDING",
            is_special=True,
            evidence_text="Evidence",
        )
        services.sweep_due(now=NOW.replace(hour=10, minute=16))
        self.student.refresh_from_db()
        self.assertEqual(self.student.suspended_until, datetime(2030, 2, 15, tzinfo=timezone.utc))
        for booking in (future, pending):
            booking.refresh_from_db()
            self.assertEqual(booking.status, "CANCELLED")
            self.assertFalse(booking.quota_charged)
        special.refresh_from_db()
        self.assertEqual(special.status, "CONFIRMED")
        self.assertEqual(NoShow.objects.filter(booking=current).count(), 1)

    def test_events_outside_exact_rolling_window_do_not_count(self):
        occurred = NOW.replace(hour=10, minute=15) - timedelta(days=30, seconds=1)
        old = self.raw(start=occurred - timedelta(minutes=15), status="CANCELLED", cancel_reason="NO_SHOW")
        NoShow.objects.create(booking=old, user=self.student, occurred_at=occurred)
        self.create()
        services.sweep_due(now=NOW.replace(hour=10, minute=15, second=1))
        self.student.refresh_from_db()
        self.assertIsNone(self.student.suspended_until)

    def test_suspension_expiry_at_midnight_resets_old_counts(self):
        until = datetime(2030, 2, 15, tzinfo=timezone.utc)
        self.student.suspended_until = until
        self.student.save(update_fields=["suspended_until"])
        self.error(
            403,
            self.create,
            data=self.payload(start=until.replace(hour=10)),
            now=until - timedelta(seconds=1),
        )
        services.sweep_due(now=until)
        self.student.refresh_from_db()
        self.assertIsNone(self.student.suspended_until)
        self.assertEqual(self.student.penalty_reset_at, until)
        self.assertEqual(
            self.create(data=self.payload(start=until.replace(hour=10)), now=until).status, "CONFIRMED"
        )

    def test_suspended_user_can_request_special_but_not_ordinary(self):
        self.student.suspended_until = datetime(2030, 2, 15, tzinfo=timezone.utc)
        self.student.save(update_fields=["suspended_until"])
        self.error(403, self.create)
        pending = self.create(data=self.payload(is_special=True, evidence_text="Essential assessed work"))
        self.assertEqual(pending.status, "PENDING")
        self.assertEqual(self.decide(pending, "APPROVE").status, "CONFIRMED")

    def test_revoke_penalty_excludes_event_and_does_not_restore_cancelled_bookings(self):
        event_bookings = []
        for day in (1, 2):
            booking = self.raw(
                start=NOW.replace(hour=10) - timedelta(days=day), status="CANCELLED", cancel_reason="NO_SHOW"
            )
            event_bookings.append(
                NoShow.objects.create(
                    booking=booking, user=self.student, occurred_at=booking.start_at + timedelta(minutes=15)
                )
            )
        self.student.suspended_until = datetime(2030, 2, 15, tzinfo=timezone.utc)
        self.student.suspension_started_at = event_bookings[0].occurred_at
        self.student.save(update_fields=["suspended_until", "suspension_started_at"])
        cancelled = self.raw(
            start=NOW.replace(hour=12) + timedelta(days=1),
            status="CANCELLED",
            cancel_reason="SUSPENSION",
            quota_charged=False,
        )
        self.error(
            403,
            services.revoke_no_show,
            self.teacher,
            event_bookings[0].id,
            {"reason": "Reader error"},
            now=NOW,
        )
        result = services.revoke_no_show(
            self.admin, event_bookings[0].id, {"reason": "Verified reader error"}, now=NOW
        )
        self.assertIsNotNone(result.revoked_at)
        self.student.refresh_from_db()
        self.assertIsNone(self.student.suspended_until)
        cancelled.refresh_from_db()
        self.assertEqual(cancelled.status, "CANCELLED")

    def test_edit_requires_latest_version_and_does_not_overwrite(self):
        booking = self.create()
        original_version = booking.version
        updated = services.update_booking(
            self.student,
            booking.id,
            {"version": original_version, "booking_reason": "Corrected purpose"},
            now=NOW,
        )
        self.assertGreater(updated.version, original_version)
        self.error(
            409,
            services.update_booking,
            self.student,
            booking.id,
            {"version": original_version, "booking_reason": "Stale overwrite"},
            now=NOW,
        )
        booking.refresh_from_db()
        self.assertEqual(booking.reason, "Corrected purpose")

    def test_failed_conflicting_edit_rolls_back_all_fields(self):
        first = self.create(data=self.payload(start=NOW.replace(hour=10) + timedelta(days=1)))
        second = self.create(self.second, self.payload(start=NOW.replace(hour=11) + timedelta(days=1)))
        before = (first.start_at, first.end_at, first.reason, first.version)
        self.error(
            409,
            services.update_booking,
            self.student,
            first.id,
            {
                "version": first.version,
                "start_at": epoch(second.start_at),
                "end_at": epoch(second.end_at),
                "booking_reason": "Must not persist",
            },
            now=NOW,
        )
        first.refresh_from_db()
        self.assertEqual((first.start_at, first.end_at, first.reason, first.version), before)

    def test_revoking_unrelated_event_does_not_recount_suspension_at_current_date(self):
        trigger = datetime(2030, 1, 20, 10, 15, tzinfo=timezone.utc)
        events = []
        for occurred in (
            datetime(2030, 1, 1, 10, 15, tzinfo=timezone.utc),
            trigger,
            datetime(2029, 12, 1, 10, 15, tzinfo=timezone.utc),
        ):
            booking = self.raw(
                start=occurred - timedelta(minutes=15), status="CANCELLED", cancel_reason="NO_SHOW"
            )
            events.append(NoShow.objects.create(booking=booking, user=self.student, occurred_at=occurred))
        self.student.suspension_started_at = trigger
        self.student.suspended_until = datetime(2030, 2, 20, tzinfo=timezone.utc)
        self.student.save(update_fields=["suspension_started_at", "suspended_until"])
        services.revoke_no_show(
            self.admin,
            events[2].id,
            {"reason": "Unrelated older reader error"},
            now=datetime(2030, 2, 5, tzinfo=timezone.utc),
        )
        self.student.refresh_from_db()
        self.assertEqual(self.student.suspended_until, datetime(2030, 2, 20, tzinfo=timezone.utc))

    def test_pending_counts_toward_quota_until_rejected(self):
        for hour in (9, 10):
            self.create(data=self.payload(start=NOW.replace(hour=hour)))
        pending = self.create(
            data=self.payload(start=NOW.replace(hour=11), is_special=True, evidence_text="Extra review")
        )
        self.error(403, self.create, data=self.payload(start=NOW.replace(hour=12)))
        self.decide(pending, "REJECT")
        self.assertEqual(self.create(data=self.payload(start=NOW.replace(hour=12))).status, "CONFIRMED")

    def test_exact_rolling_thirty_day_boundary_counts_for_teacher(self):
        trigger = NOW.replace(hour=10, minute=15) + timedelta(microseconds=1)
        previous = trigger - timedelta(days=30)
        old = self.raw(
            owner=self.teacher,
            resource=self.support,
            start=previous - timedelta(minutes=15),
            status="CANCELLED",
            cancel_reason="NO_SHOW",
        )
        NoShow.objects.create(booking=old, user=self.teacher, occurred_at=previous)
        self.create(self.teacher, self.payload(self.support))
        for _ in range(2):
            services.sweep_due(now=NOW.replace(hour=10, minute=16))
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.suspended_until, datetime(2030, 2, 15, tzinfo=timezone.utc))
        self.assertEqual(Notification.objects.filter(owner=self.teacher, kind="SUSPENSION").count(), 1)

    def test_takeover_with_full_quota_has_own_inclusive_checkin_deadline(self):
        for hour in (9, 12, 13):
            self.raw(owner=self.second, start=NOW.replace(hour=hour), status="COMPLETED")
        source = self.create()
        services.sweep_due(now=NOW.replace(hour=10, minute=16))
        replacement = self.create(
            self.second,
            self.payload(
                start=NOW.replace(hour=10, minute=45),
                end=NOW.replace(hour=11),
                takeover_of=source.id,
            ),
            now=NOW.replace(hour=10, minute=45),
        )
        self.assertFalse(replacement.quota_charged)
        services.sweep_due(now=NOW.replace(hour=11))
        self.assertFalse(NoShow.objects.filter(booking=replacement).exists())
        checked = self.action(
            replacement, "check-in", actor=self.second, now=NOW.replace(hour=11), card_id="CARD-second"
        )
        self.assertEqual(checked.checkin_at, NOW.replace(hour=11))

    def test_takeover_without_checkin_records_its_own_absence(self):
        source = self.create()
        services.sweep_due(now=NOW.replace(hour=10, minute=16))
        replacement = self.create(
            self.second,
            self.payload(
                start=NOW.replace(hour=10, minute=30),
                end=NOW.replace(hour=11),
                takeover_of=source.id,
            ),
            now=NOW.replace(hour=10, minute=30),
        )
        services.sweep_due(now=NOW.replace(hour=10, minute=45, second=1))
        event = NoShow.objects.get(booking=replacement)
        self.assertEqual(event.user_id, self.second.id)
        replacement.refresh_from_db()
        self.assertFalse(replacement.quota_charged)

    def test_source_owner_cannot_use_takeover_to_bypass_own_penalty_or_quota(self):
        source = self.create()
        services.sweep_due(now=NOW.replace(hour=10, minute=16))
        self.error(
            403,
            self.create,
            self.student,
            self.payload(
                start=NOW.replace(hour=10, minute=30),
                end=NOW.replace(hour=11),
                takeover_of=source.id,
            ),
            now=NOW.replace(hour=10, minute=30),
        )
        self.assertEqual(Booking.objects.count(), 1)

    def test_revoked_first_warning_is_excluded_from_next_penalty(self):
        old = self.raw(
            start=NOW.replace(hour=10) - timedelta(days=1), status="CANCELLED", cancel_reason="NO_SHOW"
        )
        event = NoShow.objects.create(
            booking=old, user=self.student, occurred_at=old.start_at + timedelta(minutes=15)
        )
        services.revoke_no_show(self.admin, event.id, {"reason": "Verified card reader fault"}, now=NOW)
        self.create()
        services.sweep_due(now=NOW.replace(hour=10, minute=16))
        self.student.refresh_from_db()
        self.assertIsNone(self.student.suspended_until)
        self.assertEqual(Notification.objects.filter(owner=self.student, kind="WARNING").count(), 1)

    def test_reverse_resource_refresh_uses_chronological_second_absence(self):
        first = self.raw(start=NOW.replace(hour=10))
        second = self.raw(resource=self.room2, start=NOW.replace(hour=10) + timedelta(days=1))
        observed = NOW + timedelta(days=2)
        services.refresh_resource(second.resource_id, now=observed)
        services.refresh_resource(first.resource_id, now=observed)
        self.student.refresh_from_db()
        self.assertEqual(self.student.suspended_until, datetime(2030, 2, 16, tzinfo=timezone.utc))
        self.assertEqual(NoShow.objects.filter(user=self.student).count(), 2)

    def test_late_cancel_rejection_recomputes_chronological_penalty(self):
        pending = self.raw(start=NOW.replace(hour=10), status="CANCEL_PENDING")
        later = self.raw(resource=self.room2, start=NOW.replace(hour=10) + timedelta(days=1))
        observed = NOW + timedelta(days=2)
        services.refresh_resource(later.resource_id, now=observed)
        self.decide(pending, "REJECT", now=observed)
        self.student.refresh_from_db()
        self.assertEqual(self.student.suspended_until, datetime(2030, 2, 16, tzinfo=timezone.utc))

    def test_revocation_rebuilds_penalty_from_remaining_special_absence(self):
        events = []
        for day in (1, 2, 3):
            start = datetime(2030, 1, day, 10, tzinfo=timezone.utc)
            booking = self.raw(start=start, status="CANCELLED", cancel_reason="NO_SHOW", is_special=day == 3)
            events.append(
                NoShow.objects.create(
                    booking=booking,
                    user=self.student,
                    occurred_at=start + timedelta(minutes=15, microseconds=1),
                )
            )
        self.student.suspension_started_at = events[1].occurred_at
        self.student.suspended_until = datetime(2030, 2, 2, tzinfo=timezone.utc)
        self.student.save(update_fields=["suspension_started_at", "suspended_until"])
        services.revoke_no_show(
            self.admin,
            events[0].id,
            {"reason": "Verified first reader error"},
            now=datetime(2030, 1, 4, tzinfo=timezone.utc),
        )
        self.student.refresh_from_db()
        self.assertEqual(self.student.suspension_started_at, events[2].occurred_at)
        self.assertEqual(self.student.suspended_until, datetime(2030, 2, 3, tzinfo=timezone.utc))
