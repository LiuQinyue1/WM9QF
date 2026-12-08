"""Audit logs and actual business boundaries: operations such as commits, rollbacks, authentication, and background tasks do not interact with the demonstration database."""

import io
import logging
from datetime import timedelta
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.test import SimpleTestCase, TestCase, override_settings

from booking import audit_logging, services
from booking.errors import AppError
from booking.models import AuditEvent
from tests.helpers import APIClient, Fixtures, NOW, PASSWORD


@override_settings(RATE_LIMITS_ENABLED=False, SECURE_SSL_REDIRECT=False)
class AuditIntegrationTests(Fixtures, TestCase):
    def setUp(self):
        mocked_clock = patch("booking.clock.now", return_value=NOW)
        mocked_clock.start()
        self.addCleanup(mocked_clock.stop)

    def test_committed_booking_preserves_context_and_excludes_private_metadata(self):
        context = {"request_id": "a" * 32, "method": "POST", "route": "api/bookings"}
        with patch("booking.audit_logging.capture_context", return_value=context.copy()), \
                patch("booking.audit_logging.emit_event") as emit:
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                booking = services.create_booking(self.student, self.payload(), now=NOW)
                emit.assert_not_called()
            self.assertEqual(len(callbacks), 1)
            emit.assert_called_once()
        event_name = emit.call_args.args[0]
        fields = emit.call_args.kwargs
        self.assertEqual(event_name, "audit.committed")
        self.assertEqual(fields["action"], "BOOKING_CREATED")
        self.assertEqual(fields["target_id"], booking.pk)
        self.assertEqual(fields["actor_id"], self.student.pk)
        self.assertEqual(fields["context"], context)
        self.assertNotIn(booking.reason, repr(fields))

    def test_rolled_back_audit_never_logs_success(self):
        with patch("booking.audit_logging.emit_event") as emit:
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                with self.assertRaises(RuntimeError):
                    with transaction.atomic():
                        AuditEvent.objects.create(
                            actor=self.admin, action="user.update", entity="user",
                            entity_id=str(self.student.pk), metadata={"email": self.student.email},
                        )
                        raise RuntimeError("roll back this operation")
            self.assertEqual(callbacks, [])
            emit.assert_not_called()
        self.assertFalse(AuditEvent.objects.exists())

    def test_audit_payload_is_allowlisted_and_unknown_fields_do_not_leak(self):
        private = "private-password-email@example.test"
        with patch("booking.audit_logging.emit_event") as emit:
            with self.captureOnCommitCallbacks(execute=True):
                AuditEvent.objects.create(
                    action=private, entity=private, entity_id=private,
                    metadata={"password": private, "reason": private},
                )
        fields = emit.call_args.kwargs
        self.assertEqual(fields["action"], "unrecognized")
        self.assertEqual(fields["target_type"], "unrecognized")
        self.assertIsNone(fields["target_id"])
        self.assertNotIn(private, repr(emit.call_args))

    def test_updating_existing_audit_and_raw_fixture_does_not_duplicate_events(self):
        event = AuditEvent.objects.create(action="user.update", entity="user", entity_id="1")
        with patch("booking.audit_logging.emit_event") as emit:
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                event.metadata = {"not_logged": "private"}
                event.save(update_fields=["metadata"])
                audit_logging.committed_audit(AuditEvent, event, created=True, raw=True)
            self.assertEqual(callbacks, [])
            emit.assert_not_called()

    def test_registering_receivers_twice_still_publishes_once(self):
        audit_logging.register_receivers()
        audit_logging.register_receivers()
        with patch("booking.audit_logging.emit_event") as emit:
            with self.captureOnCommitCallbacks(execute=True):
                AuditEvent.objects.create(action="user.update", entity="user", entity_id="1")
            emit.assert_called_once()

    def test_login_success_failure_and_logout_log_ids_without_credentials(self):
        browser = APIClient()
        with patch("booking.audit_logging.emit_event") as emit:
            self.assertEqual(browser.login(self.student, "PrivateRejected!9").status_code, 401)
            self.assertEqual(browser.login(self.student).status_code, 200)
            self.assertEqual(browser.request("POST", "/api/auth/logout", {}).status_code, 200)
        events = [(call.args[0], call.kwargs) for call in emit.call_args_list]
        self.assertEqual([event for event, _ in events], ["auth.login", "auth.login", "auth.logout"])
        self.assertEqual(events[0][1]["outcome"], "failure")
        self.assertIsNone(events[0][1]["actor_id"])
        self.assertEqual(events[1][1]["actor_id"], self.student.pk)
        self.assertEqual(events[2][1]["actor_id"], self.student.pk)
        serialized = repr(events)
        for private in ("PrivateRejected!9", PASSWORD, self.student.username, self.student.email):
            self.assertNotIn(private, serialized)

    def test_rejected_password_change_logs_only_code_and_actor(self):
        browser = APIClient()
        self.assertEqual(browser.login(self.student).status_code, 200)
        with patch("booking.auth_api.emit_event") as emit:
            response = browser.request("POST", "/api/auth/change-password", {
                "current_password": "PrivateRejected!9", "new_password": "FreshRiver!2042",
                "confirm_password": "FreshRiver!2042",
            })
        self.assertEqual(response.status_code, 403)
        self.assertEqual(emit.call_args.kwargs["error_code"], "CURRENT_PASSWORD_INCORRECT")
        self.assertEqual(emit.call_args.kwargs["actor_id"], self.student.pk)
        self.assertNotIn("PrivateRejected!9", repr(emit.call_args))
        self.assertNotIn("FreshRiver!2042", repr(emit.call_args))
        self.assertFalse(AuditEvent.objects.filter(action="password.change").exists())

    def test_successful_password_audit_retains_actor_after_logout(self):
        browser = APIClient()
        self.assertEqual(browser.login(self.student).status_code, 200)
        with patch("booking.audit_logging.emit_event") as emit:
            with self.captureOnCommitCallbacks(execute=True):
                response = browser.request("POST", "/api/auth/change-password", {
                    "current_password": PASSWORD, "new_password": "FreshRiver!2042",
                    "confirm_password": "FreshRiver!2042",
                })
        self.assertEqual(response.status_code, 200)
        committed = [call for call in emit.call_args_list if call.args[0] == "audit.committed"]
        self.assertEqual(len(committed), 1)
        self.assertEqual(committed[0].kwargs["action"], "password.change")
        self.assertEqual(committed[0].kwargs["actor_id"], self.student.pk)
        self.assertNotIn("FreshRiver!2042", repr(emit.call_args_list))

    def test_short_takeover_expiration_has_a_single_committed_audit(self):
        booking = self.raw(
            start=NOW.replace(hour=10), end=NOW.replace(hour=10, minute=10), is_takeover=True
        )
        with patch("booking.audit_logging.emit_event") as emit:
            with self.captureOnCommitCallbacks(execute=True):
                services.sweep_due(now=booking.end_at + timedelta(minutes=1))
                services.sweep_due(now=booking.end_at + timedelta(minutes=1))
        self.assertEqual(AuditEvent.objects.filter(action="SHORT_TAKEOVER_EXPIRED").count(), 1)
        emit.assert_called_once()
        self.assertEqual(emit.call_args.kwargs["action"], "SHORT_TAKEOVER_EXPIRED")
        self.assertEqual(emit.call_args.kwargs["target_id"], booking.pk)


class CommandLoggingTests(SimpleTestCase):
    def test_keyboard_interrupt_is_cancelled_and_propagates(self):
        @audit_logging.logged_command("backup_db")
        def cancelled():
            raise KeyboardInterrupt

        with patch("booking.audit_logging.emit_event") as emit:
            with self.assertRaises(KeyboardInterrupt):
                cancelled()
        self.assertEqual([call.args[0] for call in emit.call_args_list],
                         ["command.started", "command.cancelled"])

    def test_backup_failure_never_claims_completion(self):
        with patch("booking.management.commands.backup_db.publish_backup", side_effect=OSError("private file")), \
                patch("booking.audit_logging.emit_event") as emit:
            with self.assertRaises(CommandError):
                call_command("backup_db", "private-snapshot.cbk", stdout=io.StringIO())
        self.assertEqual([call.args[0] for call in emit.call_args_list],
                         ["command.started", "command.failed"])
        self.assertNotIn("private", repr(emit.call_args_list))

    def test_sweep_records_counters_and_lifecycle(self):
        values = {"no_shows": 2, "expired_pending": 1, "restored_users": 0, "skipped": 3}
        with patch("booking.management.commands.sweep_bookings.sweep_due", return_value=values), \
                patch("booking.audit_logging.emit_event") as lifecycle, \
                patch("booking.management.commands.sweep_bookings.emit_event") as emit:
            call_command("sweep_bookings", stdout=io.StringIO())
        self.assertEqual([call.args[0] for call in lifecycle.call_args_list],
                         ["command.started", "command.completed"])
        self.assertEqual(emit.call_args.args[0], "booking.sweep.batch")
        self.assertEqual(emit.call_args.kwargs["no_shows"], 2)
        self.assertEqual(emit.call_args.kwargs["skipped"], 3)

    def test_sweep_failure_is_logged_and_still_propagates(self):
        with patch("booking.management.commands.sweep_bookings.sweep_due", side_effect=AppError(
            503, "DATABASE_BUSY", "private database connection details"
        )), patch("booking.audit_logging.emit_event") as emit:
            with self.assertRaises(CommandError):
                call_command("sweep_bookings", stdout=io.StringIO())
        self.assertEqual([call.args[0] for call in emit.call_args_list],
                         ["command.started", "command.failed"])
        self.assertEqual(emit.call_args.kwargs["level"], logging.ERROR)
        self.assertTrue(emit.call_args.kwargs["exc_info"])
        self.assertNotIn("private database", repr(emit.call_args_list))

    def test_idle_watch_batch_is_debug_and_does_not_flood_human_stdout(self):
        output = io.StringIO()
        values = dict.fromkeys(("no_shows", "expired_pending", "restored_users", "skipped"), 0)
        with patch("booking.management.commands.sweep_bookings.sweep_due", return_value=values), \
                patch("booking.management.commands.sweep_bookings.time.sleep", side_effect=KeyboardInterrupt), \
                patch("booking.management.commands.sweep_bookings.emit_event") as emit:
            call_command("sweep_bookings", watch=True, stdout=output)
        batch = emit.call_args_list[0]
        self.assertEqual(batch.args[0], "booking.sweep.batch")
        self.assertEqual(batch.kwargs["level"], logging.DEBUG)
        self.assertEqual(emit.call_args_list[1].args[0], "booking.sweep.stopped")
        self.assertNotIn("no_shows", output.getvalue())

    def test_import_validation_failure_has_no_path_or_credentials_in_logs(self):
        with patch("booking.management.commands.import_students.read_rows",
                   side_effect=CommandError("private input file: sensitive-students.csv")), \
                patch("booking.audit_logging.emit_event") as emit:
            with self.assertRaises(CommandError):
                call_command("import_students", "sensitive-students.csv", stdout=io.StringIO())
        self.assertEqual([call.args[0] for call in emit.call_args_list],
                         ["command.started", "command.failed"])
        self.assertNotIn("sensitive-students.csv", repr(emit.call_args_list))

    def test_import_dry_run_logs_count_without_student_content(self):
        with patch("booking.management.commands.import_students.read_rows", return_value=(None, [])), \
                patch("booking.management.commands.import_students.prepare_students",
                      return_value=["private-student-record"]), \
                patch("booking.management.commands.import_students.emit_event") as emit:
            call_command("import_students", "students.csv", dry_run=True, stdout=io.StringIO())
        emit.assert_called_once_with(
            "students.import.validated", category="audit", command="import_students", count=1, outcome="success"
        )
