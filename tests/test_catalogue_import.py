"""Programme data upgrades and safe, atomic student CSV onboarding."""

import csv
import io
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from booking.crypto import blind_index
from booking.demo_catalogue import load_catalogue
from booking.models import AuditEvent, Course, Department, Programme, Resource, User


class CatalogueTests(TestCase):
    def test_load_is_complete_and_idempotent_without_replacing_custom_data(self):
        original = Course.objects.create(code="WM9QE", name="Existing custom module title", is_active=False)
        programmes, first = load_catalogue()
        self.assertEqual((Programme.objects.count(), Course.objects.count()), (7, 21))
        self.assertEqual(first["courses_created"], 20)
        self.assertTrue(all(item.courses.count() == 3 for item in programmes.values()))
        original.refresh_from_db()
        self.assertEqual(original.name, "Existing custom module title")
        self.assertFalse(original.is_active)
        self.assertEqual(original.source_url, "https://courses.warwick.ac.uk/modules/2026/WM9QE-15")
        _, second = load_catalogue()
        self.assertEqual(second, dict.fromkeys(second, 0))
        self.assertEqual(Course.objects.get(code="WM9QE").pk, original.pk)

    def test_programme_department_conflict_rolls_back_earlier_catalogue_rows(self):
        wrong_department = Department.objects.create(code="CUSTOM", name="Custom department")
        Programme.objects.create(code="WMG-AAI-MSC", name="Custom programme", department=wrong_department)
        with self.assertRaises(ValidationError):
            load_catalogue()
        self.assertEqual(Course.objects.count(), 0)
        self.assertEqual(Department.objects.count(), 1)
        self.assertEqual(Programme.objects.count(), 1)

    def test_existing_users_are_only_assigned_by_explicit_demo_flag(self):
        programmes, _ = load_catalogue()
        wmg = programmes["WMG"].department
        demo = User.objects.create_user(
            "student-wmg", "student-wmg@campus.demo", "UnchangedDemo!20", department=wmg,
        )
        real = User.objects.create_user("u5839963", "u5839963@example.test", "ExistingUser!20", department=wmg)
        cs = programmes["CS"].department
        lookalike = User.objects.create_user(
            "student-cs", "someone@example.test", "ExistingUser!21", department=cs,
        )
        teacher = User.objects.create_user(
            "teacher-wmg", "teacher-wmg@campus.demo", "ExistingUser!22", department=wmg, role="TEACHER",
        )
        original_password = demo.password
        load_catalogue()
        demo.refresh_from_db()
        self.assertIsNone(demo.programme_id)
        output = io.StringIO()
        call_command("load_course_catalogue", assign_demo_users=True, stdout=output)
        demo.refresh_from_db()
        self.assertEqual(demo.programme_id, programmes["WMG"].pk)
        self.assertEqual(demo.password, original_password)
        self.assertEqual(demo.version, 2)
        for user in (real, lookalike, teacher):
            user.refresh_from_db()
            self.assertIsNone(user.programme_id)

    def test_seed_assigns_students_to_programmes_and_retains_existing_demo_contract(self):
        call_command("seed_demo", stdout=io.StringIO())
        self.assertEqual((User.objects.count(), Resource.objects.count()), (16, 40))
        self.assertEqual((Programme.objects.count(), Course.objects.count()), (7, 21))
        for student in User.objects.filter(role="STUDENT").select_related("programme"):
            self.assertEqual(student.programme.department_id, student.department_id)
            self.assertEqual(student.programme.courses.count(), 3)
        with self.assertRaises(CommandError):
            call_command("seed_demo", stdout=io.StringIO())


class StudentImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.programmes, _ = load_catalogue()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="campus-import-test-")
        self.addCleanup(self.directory.cleanup)
        self.source = Path(self.directory.name) / "students.csv"
        self.credentials = Path(self.directory.name) / "credentials.csv"
        self.output = io.StringIO()

    def row(self, **changes):
        return {
            "school_id": "u5839963", "user_name": "Example Student",
            "email_address": "u5839963@example.test", "department_code": "WMG",
            "programme_code": "WMG-AAI-MSC", "card_id": "CARD-u5839963", **changes,
        }

    def write_rows(self, *rows):
        with self.source.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(self.row()))
            writer.writeheader()
            writer.writerows(rows)

    def run_import(self, **options):
        call_command(
            "import_students", str(self.source), stdout=self.output,
            credentials_output=str(self.credentials), **options,
        )

    def assert_no_import(self):
        self.assertEqual(User.objects.count(), 0)
        self.assertEqual(AuditEvent.objects.count(), 0)
        self.assertFalse(self.credentials.exists())

    def test_dry_run_validates_without_hashing_saving_or_exporting(self):
        self.write_rows(self.row())
        with patch.object(User, "set_password", side_effect=AssertionError("dry run must not hash")):
            self.run_import(dry_run=True)
        self.assert_no_import()
        self.assertIn("1 students validated", self.output.getvalue())

    def test_live_import_normalizes_accounts_generates_unique_passwords_and_requires_change(self):
        self.write_rows(
            self.row(school_id="U5839963", email_address="U5839963@EXAMPLE.TEST"),
            self.row(school_id="u1000002", email_address="u1000002@example.test", card_id=""),
        )
        self.run_import(batch_size=1)
        with self.credentials.open(encoding="utf-8", newline="") as stream:
            credentials = list(csv.DictReader(stream))
        self.assertEqual(len(credentials), 2)
        self.assertEqual(len({row["temporary_password"] for row in credentials}), 2)
        for row in credentials:
            user = User.objects.get(username=row["school_id"])
            password = row["temporary_password"]
            self.assertTrue(16 <= len(password) <= 32)
            self.assertTrue(user.check_password(password))
            self.assertNotEqual(user.password, password)
            self.assertTrue(user.must_change_password)
            self.assertEqual(row["must_change_password"], "true")
            self.assertEqual(user.programme_id, self.programmes["WMG"].pk)
            self.assertEqual(user.email_lookup, blind_index(user.email, "email"))
            self.assertEqual(user.card_digest, blind_index(f"CARD-{user.username}", "card"))
            self.assertNotIn(password, self.output.getvalue())
            self.assertFalse(user.is_staff)
        self.assertEqual(AuditEvent.objects.filter(action="user.import").count(), 2)
        self.assertEqual(User.objects.get(username="u5839963").email, "u5839963@example.test")

    def test_case_insensitive_duplicate_usernames_in_csv_reject_entire_file(self):
        self.write_rows(self.row(), self.row(school_id="U5839963", email_address="second@example.test", card_id="second"))
        with self.assertRaisesMessage(CommandError, "Duplicate university username"):
            self.run_import()
        self.assert_no_import()

    def test_case_insensitive_duplicate_emails_in_csv_reject_entire_file(self):
        self.write_rows(self.row(), self.row(school_id="u1000002", email_address="U5839963@EXAMPLE.TEST", card_id="second"))
        with self.assertRaisesMessage(CommandError, "Duplicate email address"):
            self.run_import()
        self.assert_no_import()

    def test_existing_username_is_not_overwritten(self):
        existing = User.objects.create_user(
            "u5839963", "original@example.test", "UnchangedOriginal!20",
            department=self.programmes["WMG"].department, programme=self.programmes["WMG"],
        )
        original_password = existing.password
        self.write_rows(self.row(school_id="U5839963"))
        with self.assertRaises(CommandError):
            self.run_import()
        existing.refresh_from_db()
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(existing.password, original_password)
        self.assertEqual(existing.email, "original@example.test")
        self.assertFalse(self.credentials.exists())

    def test_existing_email_blind_index_is_rejected(self):
        User.objects.create_user("existing", "u5839963@example.test", "ExistingPassword!20")
        self.write_rows(self.row(email_address="U5839963@EXAMPLE.TEST"))
        with self.assertRaisesMessage(CommandError, "email address already belongs"):
            self.run_import()
        self.assertEqual(User.objects.count(), 1)
        self.assertFalse(self.credentials.exists())

    def test_invalid_later_row_prevents_any_account_or_export(self):
        self.write_rows(self.row(), self.row(school_id="u1000002", email_address="invalid", card_id="second"))
        with self.assertRaisesMessage(CommandError, "Line 3"):
            self.run_import()
        self.assert_no_import()

    def test_department_mismatch_and_inactive_programme_are_rejected(self):
        for change in ({"department_code": "CS"}, {"programme_code": "MISSING"}):
            with self.subTest(change=change):
                self.write_rows(self.row(**change))
                with self.assertRaises(CommandError):
                    self.run_import(dry_run=True)
                self.assert_no_import()
        programme = self.programmes["WMG"]
        programme.is_active = False
        programme.save(update_fields=["is_active"])
        self.write_rows(self.row())
        with self.assertRaisesMessage(CommandError, "active programme"):
            self.run_import()
        self.assert_no_import()

    def test_duplicate_cards_are_rejected(self):
        self.write_rows(self.row(), self.row(school_id="u1000002", email_address="second@example.test"))
        with self.assertRaisesMessage(CommandError, "Card identifier"):
            self.run_import()
        self.assert_no_import()

    def test_live_import_requires_new_credentials_destination(self):
        self.write_rows(self.row())
        with self.assertRaisesMessage(CommandError, "requires --credentials-output"):
            call_command("import_students", str(self.source), stdout=self.output)
        self.assert_no_import()
        self.credentials.write_text("Keep this existing file", encoding="utf-8")
        with self.assertRaisesMessage(CommandError, "already exists"):
            self.run_import()
        self.assertEqual(self.credentials.read_text(encoding="utf-8"), "Keep this existing file")
        self.assertEqual(User.objects.count(), 0)

    def test_export_failure_rolls_back_all_accounts_and_audit_rows(self):
        self.write_rows(self.row())
        with patch("booking.management.commands.import_students.os.fsync", side_effect=OSError("disk unavailable")):
            with self.assertRaisesMessage(CommandError, "no accounts were committed"):
                self.run_import()
        self.assert_no_import()

    def test_private_permissions_failure_never_writes_passwords_or_accounts(self):
        self.write_rows(self.row())
        with patch("booking.management.commands.import_students.restrict_credentials_access", side_effect=OSError("ACL unavailable")):
            with self.assertRaises(CommandError):
                self.run_import()
        self.assert_no_import()

    def test_row_limit_and_unknown_headers_are_rejected(self):
        self.write_rows(self.row(), self.row(school_id="u1000002", email_address="second@example.test", card_id="second"))
        with patch("booking.management.commands.import_students.MAX_ROWS", 1):
            with self.assertRaisesMessage(CommandError, "limited to 1"):
                self.run_import()
        self.source.write_text("school_id,password\nu1000001,unsafe\n", encoding="utf-8")
        with self.assertRaisesMessage(CommandError, "CSV headers"):
            self.run_import()
        self.assert_no_import()
