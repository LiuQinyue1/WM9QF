"""Protect retained records, encrypted fields and startup configuration."""

import base64
import os
import runpy
import secrets
from datetime import timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from booking.models import AuditEvent, Booking, Evidence, IdempotencyRecord, NoShow, Notification, User
from tests.helpers import NOW, PASSWORD, Fixtures


def encryption_key():
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")


class MaintenanceCommandTests(Fixtures, TestCase):
    def test_cleanup_uses_distinct_session_and_receipt_deadlines_and_keeps_history(self):
        booking = self.raw()
        audit = AuditEvent.objects.create(
            actor=self.student, action="test.retained", entity="booking", entity_id=str(booking.pk),
        )
        Session.objects.create(session_key="due", session_data="", expire_date=NOW)
        live_session = Session.objects.create(
            session_key="live", session_data="", expire_date=NOW + timedelta(seconds=1),
        )
        cutoff = NOW - timedelta(days=7)
        receipt_dates = (("expired", cutoff - timedelta(seconds=1)), ("boundary", cutoff), ("recent", NOW))
        for key, moment in receipt_dates:
            IdempotencyRecord.objects.create(
                owner=self.student, key_digest=key, request_digest=key, response='{"saved":true}',
                status_code=201, created_at=moment,
            )

        output = StringIO()
        with patch("booking.clock.now", return_value=NOW):
            call_command("cleanup_state", stdout=output)
            call_command("cleanup_state", stdout=output)

        self.assertIn("Deleted 1 expired sessions and 1 expired receipts.", output.getvalue())
        self.assertIn("Deleted 0 expired sessions and 0 expired receipts.", output.getvalue())
        self.assertEqual(list(Session.objects.values_list("pk", flat=True)), [live_session.pk])
        retained_keys = IdempotencyRecord.objects.values_list("key_digest", flat=True)
        self.assertCountEqual(retained_keys, ["boundary", "recent"])
        self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())
        self.assertTrue(AuditEvent.objects.filter(pk=audit.pk).exists())

    @override_settings(MAINTENANCE_MODE=True)
    def test_key_rotation_keeps_binary_fields_passwords_and_existing_receipts_readable(self):
        booking = self.raw()
        contents = b"%PDF-1.4 Booking evidence"
        evidence = Evidence.objects.create(
            owner=self.student, filename="workshop.pdf", content_type="application/pdf",
            content=contents, size=len(contents),
        )
        notice = Notification.objects.create(
            owner=self.student, event_key="test-rotation-notification", kind="TEST",
            message="Booking confirmation",
        )
        receipt = IdempotencyRecord.objects.create(
            owner=self.student, key_digest="test-key", request_digest="test-payload",
            response='{"saved":true}', status_code=201,
        )
        new_key = encryption_key()
        with override_settings(FIELD_ENCRYPTION_KEYS=[new_key, *settings.FIELD_ENCRYPTION_KEYS]):
            call_command("rotate_encryption", batch=1, stdout=StringIO())

        with override_settings(FIELD_ENCRYPTION_KEYS=[new_key]):
            user = User.objects.get(email_lookup=self.student.email_lookup)
            self.assertTrue(user.check_password(PASSWORD))
            self.assertEqual(user.email, self.student.email)
            self.assertEqual(Booking.objects.get(pk=booking.pk).reason, booking.reason)
            updated_evidence = Evidence.objects.get(pk=evidence.pk)
            self.assertEqual(updated_evidence.filename, "workshop.pdf")
            self.assertEqual(bytes(updated_evidence.content), contents)
            self.assertEqual(Notification.objects.get(pk=notice.pk).message, "Booking confirmation")
            self.assertEqual(IdempotencyRecord.objects.get(pk=receipt.pk).response, '{"saved":true}')

    def test_key_rotation_rejects_unsafe_mode_and_out_of_range_batches(self):
        with override_settings(MAINTENANCE_MODE=False):
            with self.assertRaisesMessage(CommandError, "Set MAINTENANCE_MODE=true"):
                call_command("rotate_encryption")
        with override_settings(MAINTENANCE_MODE=True):
            for batch in (0, 1001):
                with self.subTest(batch=batch), self.assertRaisesMessage(CommandError, "Batch size must be"):
                    call_command("rotate_encryption", batch=batch)

    def test_startup_check_only_settles_due_bookings_when_repair_is_requested(self):
        overdue = self.raw(start=NOW.replace(hour=10) - timedelta(days=1))
        upcoming = self.raw(start=NOW.replace(hour=12))
        with patch("booking.clock.now", return_value=NOW):
            call_command("startup_check", stdout=StringIO())
            overdue.refresh_from_db()
            self.assertEqual(overdue.status, "CONFIRMED")
            self.assertFalse(NoShow.objects.filter(booking=overdue).exists())
            call_command("startup_check", repair=True, stdout=StringIO())

        overdue.refresh_from_db()
        upcoming.refresh_from_db()
        self.assertEqual(overdue.status, "CANCELLED")
        self.assertEqual(upcoming.status, "CONFIRMED")
        self.assertEqual(NoShow.objects.get(booking=overdue).user_id, self.student.pk)
        self.assertFalse(NoShow.objects.filter(booking=upcoming).exists())


class ConfigurationBoundaryTests(SimpleTestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix="campus-config-test-")
        self.addCleanup(directory.cleanup)
        self.data_dir = Path(directory.name)
        self.settings_path = Path(settings.BASE_DIR) / "config" / "settings.py"
        self.production = {
            "APP_PRODUCTION": "1", "CAMPUS_DATA_DIR": directory.name,
            "DJANGO_SECRET_KEY": secrets.token_urlsafe(48), "FIELD_ENCRYPTION_KEYS": encryption_key(),
            "INDEX_KEY": encryption_key(), "DJANGO_ALLOWED_HOSTS": "campus.example.test",
            "DATABASE_URL": "postgresql://campus@localhost:5544/campus?sslmode=require",
            "REDIS_URL": "redis://localhost:6380/0",
        }

    def load_settings(self, environment):
        with patch.dict(os.environ, environment, clear=True):
            return runpy.run_path(str(self.settings_path))

    def test_production_enables_https_and_passes_tls_and_trusted_proxy_settings(self):
        proxy = {"TRUST_PROXY_HEADERS": "true", "TRUSTED_PROXY_IPS": "127.0.0.1"}
        config = self.load_settings({**self.production, **proxy})
        self.assertTrue(config["SESSION_COOKIE_SECURE"])
        self.assertTrue(config["SECURE_SSL_REDIRECT"])
        database = config["DATABASES"]["default"]
        tls_connection = (database["HOST"], database["PORT"], database["OPTIONS"]["sslmode"])
        self.assertEqual(tls_connection, ("localhost", 5544, "require"))
        self.assertEqual(config["SECURE_PROXY_SSL_HEADER"], ("HTTP_X_FORWARDED_PROTO", "https"))
        self.assertEqual(config["TRUSTED_PROXY_IPS"], ["127.0.0.1"])

    def test_production_refuses_missing_or_insecure_configuration(self):
        examples = (
            ("DJANGO_DEBUG", "1", "must not enable DJANGO_DEBUG"),
            ("DJANGO_SECRET_KEY", "short", "Provide DJANGO_SECRET_KEY"),
            ("FIELD_ENCRYPTION_KEYS", "!", "URL-safe base64"),
            ("FIELD_ENCRYPTION_KEYS", "YQ==", "32 random bytes"),
            ("INDEX_KEY", self.production["FIELD_ENCRYPTION_KEYS"], "must differ"),
            ("DJANGO_ALLOWED_HOSTS", "*", "Do not allow all hosts"),
            ("DATABASE_URL", "", "requires PostgreSQL"),
            ("DATABASE_URL", "sqlite:///local.sqlite3", "must identify a PostgreSQL database"),
            ("REDIS_URL", "", "requires REDIS_URL"),
            ("DJANGO_SECURE_COOKIES", "0", "requires HTTPS-only and Secure session cookies"),
            ("RATE_LIMITS_ENABLED", "0", "rate limiting cannot be disabled"),
            ("MAINTENANCE_MODE", "maybe", "must be true or false"),
        )
        for name, value, message in examples:
            with (
                self.subTest(option=name, error=message),
                self.assertRaisesMessage(ImproperlyConfigured, message),
            ):
                self.load_settings({**self.production, name: value})

    def test_invalid_local_key_store_fails_without_replacing_it(self):
        filename = self.data_dir / ".local_keys.json"
        filename.write_text("invalid-json", encoding="utf-8")
        with self.assertRaisesMessage(ImproperlyConfigured, "Cannot read local encryption keys"):
            self.load_settings({"APP_PRODUCTION": "0", "CAMPUS_DATA_DIR": str(self.data_dir)})
        self.assertEqual(filename.read_text(encoding="utf-8"), "invalid-json")

    def test_bad_log_configuration_is_rejected_before_exposing_or_growing_logs(self):
        examples = (
            ("CAMPUS_LOG_DIR", str(Path(settings.BASE_DIR) / "frontend" / "logs"), "frontend assets"),
            ("CAMPUS_LOG_LEVEL", "invalid", "CAMPUS_LOG_LEVEL must be"),
            ("CAMPUS_LOG_BACKUP_COUNT", "many", "must be integers"),
            ("CAMPUS_LOG_BACKUP_COUNT", "0", "backup count must be"),
        )
        for name, value, message in examples:
            with (
                self.subTest(option=name, error=message),
                self.assertRaisesMessage(ImproperlyConfigured, message),
            ):
                self.load_settings({**self.production, name: value})
