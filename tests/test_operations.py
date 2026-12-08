"""Operational verification utilizes separate, temporary files; it neither reads from nor replaces the actual production database."""

import base64
import io
import secrets
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from cryptography import x509
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings

from booking.models import Department, Resource, User
from scripts.operational.backups import publish_backup, publish_without_overwrite
from tests.helpers import NOW, Fixtures


def key():
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


class BackupFileTests(SimpleTestCase):
    def setUp(self):
        # Exercise URI escaping as well as Windows handle cleanup on every backup path.
        directory = tempfile.TemporaryDirectory(prefix="test_backup_# ")
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.source = self.folder / "source.sqlite3"
        with closing(sqlite3.connect(self.source)) as database, database:
            database.executescript(
                "CREATE TABLE booking_user(id INTEGER PRIMARY KEY, note TEXT);"
                "CREATE TABLE booking_booking(id INTEGER PRIMARY KEY);"
                "CREATE TABLE django_migrations(id INTEGER PRIMARY KEY);"
            )
            database.execute("INSERT INTO booking_user VALUES (?,?)", (1, "private-snapshot-text"))
        override = override_settings(
            DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": self.source}},
            FIELD_ENCRYPTION_KEYS=[key()],
            MAINTENANCE_MODE=False,
        )
        override.enable()
        self.addCleanup(override.disable)
        self.backup = self.folder / "snapshot.cbk"
        self.target = self.folder / "recovered.sqlite3"

    def command(self, *args, **kwargs):
        call_command(*args, stdout=io.StringIO(), stderr=io.StringIO(), **kwargs)

    def test_backup_is_encrypted_and_restores_to_fresh_target(self):
        publish_backup(self.backup)
        self.assertNotIn(b"private-snapshot-text", self.backup.read_bytes())
        self.command("restore_db", str(self.backup), target=str(self.target))
        with closing(sqlite3.connect(self.target)) as database:
            self.assertEqual(
                database.execute("SELECT note FROM booking_user").fetchone()[0], "private-snapshot-text"
            )

    def test_validation_only_creates_no_target(self):
        publish_backup(self.backup)
        self.command("restore_db", str(self.backup))
        self.assertFalse(self.target.exists())

    def test_ciphertext_corruption_leaves_target_unchanged(self):
        publish_backup(self.backup)
        data = bytearray(self.backup.read_bytes())
        data[-1] ^= 1
        self.backup.write_bytes(data)
        self.target.write_bytes(b"original-target")
        with self.assertRaisesMessage(CommandError, "authentication failed"):
            self.command("restore_db", str(self.backup), target=str(self.target))
        self.assertEqual(self.target.read_bytes(), b"original-target")

    def test_wrong_key_never_creates_target(self):
        publish_backup(self.backup)
        with override_settings(FIELD_ENCRYPTION_KEYS=[key()]):
            with self.assertRaisesMessage(CommandError, "authentication failed"):
                self.command("restore_db", str(self.backup), target=str(self.target))
        self.assertFalse(self.target.exists())

    def test_old_key_can_read_backup_during_rotation(self):
        from django.conf import settings

        old_key = settings.FIELD_ENCRYPTION_KEYS[0]
        publish_backup(self.backup)
        with override_settings(FIELD_ENCRYPTION_KEYS=[key(), old_key]):
            self.command("restore_db", str(self.backup), target=str(self.target))
        self.assertTrue(self.target.exists())

    def test_backup_refuses_existing_destination(self):
        self.backup.write_bytes(b"existing-backup")
        with self.assertRaisesMessage(CommandError, "already exists"):
            publish_backup(self.backup)
        self.assertEqual(self.backup.read_bytes(), b"existing-backup")

    def test_publication_does_not_replace_a_target_that_already_exists(self):
        prepared = self.folder / "prepared-file"
        prepared.write_bytes(b"prepared-content")
        self.backup.write_bytes(b"existing-content")
        # Exercise the publication primitive itself, bypassing the earlier exists() check.
        with self.assertRaises(FileExistsError):
            publish_without_overwrite(prepared, self.backup)
        self.assertEqual(self.backup.read_bytes(), b"existing-content")
        self.assertEqual(prepared.read_bytes(), b"prepared-content")

    def test_existing_restore_target_requires_explicit_maintenance(self):
        publish_backup(self.backup)
        self.target.write_bytes(b"existing-target")
        for replace in (False, True):
            with self.subTest(replace=replace), self.assertRaises(CommandError):
                self.command("restore_db", str(self.backup), target=str(self.target), replace=replace)
        self.assertEqual(self.target.read_bytes(), b"existing-target")
        with override_settings(MAINTENANCE_MODE=True):
            self.command("restore_db", str(self.backup), target=str(self.target), replace=True)
        with closing(sqlite3.connect(self.target)) as database:
            self.assertEqual(database.execute("SELECT count(*) FROM booking_user").fetchone()[0], 1)

    def test_live_sqlite_sidecar_prevents_replacement(self):
        publish_backup(self.backup)
        self.target.write_bytes(b"existing-target")
        Path(str(self.target) + "-wal").write_bytes(b"not-checkpointed")
        with override_settings(MAINTENANCE_MODE=True), self.assertRaisesMessage(CommandError, "sidecar"):
            self.command("restore_db", str(self.backup), target=str(self.target), replace=True)
        self.assertEqual(self.target.read_bytes(), b"existing-target")

    def test_replace_flag_requires_maintenance_even_for_absent_target(self):
        publish_backup(self.backup)
        with self.assertRaisesMessage(CommandError, "--replace requires"):
            self.command("restore_db", str(self.backup), target=str(self.target), replace=True)
        self.assertFalse(self.target.exists())


class CertificateTests(SimpleTestCase):
    def test_certificate_has_local_sans_and_does_not_overwrite(self):
        with tempfile.TemporaryDirectory(prefix="test_certificate_") as directory:
            call_command("create_local_cert", directory=directory, stdout=io.StringIO())
            root = Path(directory)
            certificate = x509.load_pem_x509_certificate((root / "localhost.crt").read_bytes())
            sans = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            self.assertIn("localhost", sans.get_values_for_type(x509.DNSName))
            self.assertEqual(
                {str(address) for address in sans.get_values_for_type(x509.IPAddress)}, {"127.0.0.1", "::1"}
            )
            old_key = (root / "localhost.key").read_bytes()
            with self.assertRaisesMessage(CommandError, "already exist"):
                call_command("create_local_cert", directory=directory, stdout=io.StringIO())
            self.assertEqual((root / "localhost.key").read_bytes(), old_key)

    @override_settings(APP_PRODUCTION=True)
    def test_local_certificate_command_is_disabled_in_production(self):
        with self.assertRaises(CommandError):
            call_command("create_local_cert", stdout=io.StringIO())


class SeedTests(TestCase):
    def test_explicit_empty_demo_creates_40_resources_and_salted_accounts(self):
        call_command("seed_demo", stdout=io.StringIO())
        self.assertEqual(Resource.objects.count(), 40)
        self.assertEqual(User.objects.count(), 16)
        hashes = list(User.objects.values_list("password", flat=True))
        self.assertEqual(len(hashes), len(set(hashes)))
        self.assertTrue(all(value.startswith("argon2$") for value in hashes))
        self.assertEqual(
            Resource.objects.filter(type_code="SPECIALIST_EQUIPMENT", department__code="CHEM").count(), 2
        )

    def test_nonempty_or_production_seed_is_refused(self):
        Department.objects.create(code="KEEP", name="Existing department")
        with self.assertRaises(CommandError):
            call_command("seed_demo", stdout=io.StringIO())
        self.assertEqual(Department.objects.count(), 1)
        with override_settings(APP_PRODUCTION=True), self.assertRaises(CommandError):
            call_command("seed_demo", stdout=io.StringIO())


class StartupTests(Fixtures, TestCase):
    def test_healthy_database_passes(self):
        call_command("startup_check", stdout=io.StringIO())

    def test_missing_overlap_guard_is_detected(self):
        with connection.cursor() as cursor:
            if connection.vendor == "sqlite":
                cursor.execute("DROP TRIGGER booking_overlap_insert")
            else:
                cursor.execute("ALTER TABLE booking_booking DROP CONSTRAINT booking_resource_no_overlap")
        with self.assertRaises(CommandError):
            call_command("startup_check", stdout=io.StringIO())

    def test_bad_stored_grid_is_reported_without_modification(self):
        booking = self.raw(start=NOW.replace(hour=10, minute=7), end=NOW.replace(hour=10, minute=22))
        with self.assertRaisesMessage(CommandError, "time-slot invariants"):
            call_command("startup_check", stdout=io.StringIO())
        booking.refresh_from_db()
        self.assertEqual(booking.start_at.minute, 7)
