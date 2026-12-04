"""Regression tests for previously uncovered booking and maintenance behavior."""

import base64
import io
import secrets
import socket
import ssl
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import call, patch, sentinel

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings

from booking import services
from booking.errors import AppError
from booking.management.commands import runhttps, sweep_bookings
from booking.models import AuditEvent, Booking, Evidence, IdempotencyRecord, NoShow, Resource, User
from tests.helpers import NOW, PASSWORD, APIClient, Fixtures, make_user


class MaintenanceCoverageTests(Fixtures, TestCase):
    def test_cleanup_expires_sessions_and_preserves_seven_day_receipts(self):
        booking = self.raw()
        Session.objects.create(session_key="expired", session_data="", expire_date=NOW)
        live = Session.objects.create(
            session_key="live", session_data="", expire_date=NOW + timedelta(seconds=1)
        )
        cutoff = NOW - timedelta(days=7)
        for label, created_at in (("expired", cutoff - timedelta(seconds=1)), ("boundary", cutoff)):
            IdempotencyRecord.objects.create(
                owner=self.student,
                key_digest=label,
                request_digest=label,
                response='{"stored":true}',
                status_code=201,
                created_at=created_at,
            )

        with patch("booking.clock.now", return_value=NOW):
            output = io.StringIO()
            call_command("cleanup_state", stdout=output)

        self.assertIn("Deleted 1 expired sessions and 1 expired receipts.", output.getvalue())
        self.assertEqual(list(Session.objects.values_list("pk", flat=True)), [live.pk])
        self.assertEqual(list(IdempotencyRecord.objects.values_list("key_digest", flat=True)), ["boundary"])
        self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())

    @override_settings(MAINTENANCE_MODE=True)
    def test_key_rotation_preserves_data_after_old_key_is_removed(self):
        booking = self.raw()
        contents = b"%PDF-1.4 Rotation test"
        evidence = Evidence.objects.create(
            owner=self.student, filename="rotation.pdf", content_type="application/pdf",
            content=contents, size=len(contents),
        )
        new_key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
        with override_settings(FIELD_ENCRYPTION_KEYS=[new_key, *settings.FIELD_ENCRYPTION_KEYS]):
            call_command("rotate_encryption", batch=1, stdout=io.StringIO())

        with override_settings(FIELD_ENCRYPTION_KEYS=[new_key]):
            user = User.objects.get(email_lookup=self.student.email_lookup)
            self.assertEqual(user.email, self.student.email)
            self.assertTrue(user.check_password(PASSWORD))
            self.assertEqual(Booking.objects.get(pk=booking.pk).reason, booking.reason)
            rotated = Evidence.objects.get(pk=evidence.pk)
            self.assertEqual((rotated.filename, bytes(rotated.content)), ("rotation.pdf", contents))

    def test_key_rotation_requires_maintenance_and_valid_batch_size(self):
        with override_settings(MAINTENANCE_MODE=False):
            with self.assertRaisesMessage(CommandError, "MAINTENANCE_MODE=true"):
                call_command("rotate_encryption")
        with override_settings(MAINTENANCE_MODE=True):
            with self.assertRaisesMessage(CommandError, "Batch size must be 1–1000."):
                call_command("rotate_encryption", batch=0)


@override_settings(RATE_LIMITS_ENABLED=False, SECURE_SSL_REDIRECT=False)
class BookingApiCoverageTests(Fixtures, TestCase):
    def setUp(self):
        clock = patch("booking.clock.now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)
        self.api = APIClient()

    def data(self, response, status=200):
        self.assertEqual(response.status_code, status, response.content)
        return response.json()["data"]

    def test_public_configuration_describes_booking_limits(self):
        configuration = self.data(self.api.request("GET", "/api/public-config"))
        self.assertEqual(
            configuration,
            {"timezone": "UTC", "slot_minutes": 15, "maximum_booking_hours": 2,
             "booking_window_days": 7, "csrf_endpoint": "/api/auth/csrf"},
        )

    def test_admin_can_page_through_audit_events_in_reverse_order(self):
        first = AuditEvent.objects.create(
            actor=self.admin, action="RESOURCE_CREATED", entity="Resource", entity_id=str(self.room.pk),
            created_at=NOW - timedelta(minutes=1),
        )
        latest = AuditEvent.objects.create(
            actor=self.admin, action="RESOURCE_UPDATED", entity="Resource", entity_id=str(self.room.pk),
            metadata={"capacity": 10}, created_at=NOW,
        )
        self.data(self.api.login(self.admin))

        page = self.data(self.api.request("GET", "/api/audit?limit=1"))
        self.assertEqual(page["next_offset"], 1)
        self.assertEqual([item["audit_id"] for item in page["items"]], [latest.pk])
        self.assertEqual(page["items"][0]["metadata"], {"capacity": 10})
        following = self.data(self.api.request("GET", "/api/audit?limit=1&offset=1"))
        self.assertEqual([item["audit_id"] for item in following["items"]], [first.pk])
        self.assertIsNone(following["next_offset"])

    def test_admin_booking_list_filters_active_bookings_and_completed_history(self):
        upcoming = self.raw(owner=self.second, start=NOW + timedelta(days=1, hours=2))
        completed = self.raw(start=NOW.replace(hour=10) - timedelta(days=1), status="COMPLETED")
        self.raw(owner=self.second, status="CANCELLED")
        self.data(self.api.login(self.admin))

        active = self.data(self.api.request("GET", "/api/bookings?scope=all&history=0"))
        self.assertEqual([item["booking_id"] for item in active["items"]], [upcoming.pk])
        history = self.data(self.api.request("GET", "/api/bookings?scope=all&history=1&status=COMPLETED"))
        self.assertEqual([item["booking_id"] for item in history["items"]], [completed.pk])
        for query in ("scope=department", "history=2"):
            with self.subTest(query=query):
                response = self.api.request("GET", f"/api/bookings?{query}")
                self.assertEqual(response.status_code, 422, response.content)
                self.assertEqual(response.json()["error"]["code"], "INVALID_QUERY")

    def test_delete_cancels_a_future_booking_and_releases_its_quota(self):
        booking = self.raw(start=NOW + timedelta(days=1, hours=2))
        self.data(self.api.login(self.student))
        cancelled = self.data(
            self.api.request("DELETE", f"/api/bookings/{booking.pk}", {"version": booking.version})
        )
        self.assertEqual(cancelled["booking_status"], "CANCELLED")
        self.assertEqual(cancelled["version"], booking.version + 1)
        booking.refresh_from_db()
        self.assertEqual(booking.status, "CANCELLED")
        self.assertFalse(booking.quota_charged)

    def test_pending_support_time_counts_until_a_request_is_rejected(self):
        start = NOW.replace(hour=9)
        services.create_booking(self.teacher, self.payload(self.support, start, start + timedelta(hours=2)))
        pending = services.create_booking(
            self.teacher,
            self.payload(self.support2, start + timedelta(hours=2), start + timedelta(hours=4),
                         is_special=True, evidence_text="Scheduled teaching support"),
        )
        self.assertEqual(pending.status, "PENDING")
        next_slot = self.payload(self.support, start=start + timedelta(hours=4))
        with self.assertRaises(AppError) as failure:
            services.create_booking(self.teacher, next_slot)
        self.assertEqual(failure.exception.code, "SPECIAL_APPROVAL_REQUIRED")

        services.decide_booking(
            self.admin, pending.pk, {"version": pending.version, "decision": "REJECT", "reason": "Reviewed"}
        )
        self.assertEqual(services.create_booking(self.teacher, next_slot).status, "CONFIRMED")


class SchedulerSettlementCoverageTests(TransactionTestCase):
    def test_single_scan_settles_only_the_configured_number_of_due_bookings(self):
        room = Resource.objects.create(code="SWEEP", name="Sweep room", type_code="STUDY_ROOM")
        student = make_user("sweep-student")
        start = NOW.replace(hour=10)
        first, second = [
            Booking.objects.create(
                owner=student, resource=room, start_at=start + timedelta(hours=offset),
                end_at=start + timedelta(hours=offset + 1), reason="Scheduled study",
            )
            for offset in (0, 1)
        ]

        with patch("booking.clock.now", return_value=start + timedelta(hours=1, minutes=16)):
            output = io.StringIO()
            call_command("sweep_bookings", batch=1, stdout=output)

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.status, first.cancel_reason), ("CANCELLED", "NO_SHOW"))
        self.assertEqual(second.status, "CONFIRMED")
        self.assertEqual(list(NoShow.objects.values_list("booking_id", flat=True)), [first.pk])
        self.assertIn("'no_shows': 1", output.getvalue())


class SchedulerControlCoverageTests(SimpleTestCase):
    def test_watch_retries_a_busy_database_and_exits_gracefully(self):
        output = io.StringIO()
        with (
            patch.object(sweep_bookings, "close_old_connections"),
            patch.object(sweep_bookings, "sweep_due", side_effect=[OperationalError("busy"), {"no_shows": 1}])
            as sweep,
            patch.object(sweep_bookings, "time") as timer,
            self.assertLogs(sweep_bookings.LOGGER, level="WARNING") as warning,
        ):
            timer.sleep.side_effect = [None, KeyboardInterrupt]
            call_command("sweep_bookings", watch=True, interval=1, batch=2, stdout=output)

        self.assertEqual(sweep.call_args_list, [call(batch_size=2), call(batch_size=2)])
        self.assertEqual(timer.sleep.call_args_list, [call(1), call(1)])
        self.assertIn("will retry", warning.output[0])
        self.assertIn("{'no_shows': 1}", output.getvalue())
        self.assertIn("Booking scanner stopped.", output.getvalue())

    def test_watch_surfaces_non_transient_settlement_errors(self):
        with (
            patch.object(sweep_bookings, "close_old_connections"),
            patch.object(sweep_bookings, "sweep_due", side_effect=AppError(422, "INVALID_BATCH", "Bad batch")),
            patch.object(sweep_bookings, "time") as timer,
            self.assertRaisesMessage(CommandError, "Booking settlement failed"),
        ):
            call_command("sweep_bookings", watch=True)

        timer.sleep.assert_not_called()

    def test_scanner_rejects_invalid_interval_or_batch_size(self):
        for arguments in ({"interval": 0}, {"batch": 1001}):
            with self.subTest(arguments=arguments), self.assertRaisesMessage(CommandError, "Interval must be"):
                call_command("sweep_bookings", **arguments)


class LocalHttpsCoverageTests(SimpleTestCase):
    def test_local_https_validates_environment_port_and_certificate_files(self):
        with override_settings(APP_PRODUCTION=True):
            with self.assertRaisesMessage(CommandError, "runhttps is local development only"):
                call_command("runhttps")
        with override_settings(APP_PRODUCTION=False):
            with self.assertRaisesMessage(CommandError, "Port must be between 1 and 65535"):
                call_command("runhttps", port=0)
            with tempfile.TemporaryDirectory() as directory:
                missing = Path(directory) / "missing.pem"
                with self.assertRaisesMessage(CommandError, "Run manage.py create_local_cert first"):
                    call_command("runhttps", cert=str(missing), key=str(missing))

    @override_settings(
        APP_PRODUCTION=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False, SECURE_SSL_REDIRECT=False
    )
    def test_local_https_sets_secure_defaults_and_handles_shutdown(self):
        output = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as directory,
            socket.socket() as listener,
            patch.object(runhttps, "LocalTLSServer") as server_factory,
            patch.object(runhttps, "get_internal_wsgi_application", return_value=sentinel.application),
        ):
            tls = Path(directory)
            call_command("create_local_cert", directory=directory, stdout=io.StringIO())
            server = server_factory.return_value.__enter__.return_value
            server.socket = listener
            server.serve_forever.side_effect = KeyboardInterrupt
            try:
                call_command("runhttps", port=9443, cert=str(tls / "localhost.crt"),
                             key=str(tls / "localhost.key"), stdout=output)
                self.assertTrue(server.socket.server_side)
                self.assertEqual(server.socket.context.minimum_version, ssl.TLSVersion.TLSv1_2)
            finally:
                server.socket.close()

        server_factory.assert_called_once_with(("127.0.0.1", 9443), runhttps.HTTPSHandler)
        server.set_app.assert_called_once_with(sentinel.application)
        self.assertTrue(settings.SESSION_COOKIE_SECURE)
        self.assertTrue(settings.CSRF_COOKIE_SECURE)
        self.assertTrue(settings.SECURE_SSL_REDIRECT)
        self.assertIn("https://localhost:9443/api/health", output.getvalue())
        self.assertIn("HTTPS server stopped.", output.getvalue())
