"""Passwords, storage encryption, UTC boundaries, and resource permission matrices."""

import base64
import secrets
from datetime import datetime, timezone

from django.conf import settings
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings

from booking import crypto, policy
from booking.crypto import DataEncryptionError, blind_index
from booking.errors import AppError
from booking.models import Department, Evidence, User
from tests.helpers import PASSWORD, Fixtures


class PolicyBoundaryTests(SimpleTestCase):
    def test_suspension_calendar_month_clamps_and_resets_to_utc_midnight(self):
        for source, expected in (
            (datetime(2030, 1, 31, 23, 59, tzinfo=timezone.utc), datetime(2030, 2, 28, tzinfo=timezone.utc)),
            (datetime(2028, 1, 31, 12, tzinfo=timezone.utc), datetime(2028, 2, 29, tzinfo=timezone.utc)),
            (datetime(2030, 12, 1, 10, tzinfo=timezone.utc), datetime(2031, 1, 1, tzinfo=timezone.utc)),
            (datetime(2030, 3, 31, 10, tzinfo=timezone.utc), datetime(2030, 4, 30, tzinfo=timezone.utc)),
        ):
            with self.subTest(source=source):
                self.assertEqual(policy.suspension_end(source), expected)

    def test_naive_time_boolean_and_float_rejected(self):
        for value in (datetime(2030, 1, 1), True, 1.25, "2030-01-01T00:00:00Z"):
            with self.subTest(value=value), self.assertRaises(AppError):
                policy.utc_datetime(value)

    def test_ciphertext_randomized_authenticated_and_rotation_supported(self):
        plain = b"Sensitive laboratory reason"
        one, two = crypto.encrypt(plain), crypto.encrypt(plain)
        self.assertNotEqual(one, two)
        self.assertNotIn(plain, one)
        self.assertEqual(crypto.decrypt(one), plain)
        wrong = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
        with override_settings(FIELD_ENCRYPTION_KEYS=[wrong]):
            with self.assertRaises(DataEncryptionError):
                crypto.decrypt(one)
        with override_settings(FIELD_ENCRYPTION_KEYS=[wrong, *settings.FIELD_ENCRYPTION_KEYS]):
            self.assertEqual(crypto.decrypt(one), plain)
        with self.assertRaises(DataEncryptionError):
            crypto.decrypt(one[:-2] + b"xx")
        with self.assertRaises(DataEncryptionError):
            crypto.decrypt(plain)

    def test_blind_indexes_are_namespaced_and_case_normalized(self):
        self.assertEqual(
            blind_index(" School@Test.Example ", "email"), blind_index("school@test.example", "email")
        )
        self.assertNotEqual(blind_index("same", "card"), blind_index("same", "email"))


class StorageAndRoleTests(Fixtures, TestCase):
    def test_same_password_uses_different_argon_hash_and_database_encrypts_hash(self):
        self.assertTrue(self.student.password.startswith("argon2$"))
        self.assertNotEqual(self.student.password, self.second.password)
        self.assertTrue(User.objects.get(pk=self.student.pk).check_password(PASSWORD))
        table = connection.ops.quote_name(User._meta.db_table)
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT password,email,display_name FROM {table} WHERE id=%s", [self.student.id])
            password, email, name = cursor.fetchone()
        self.assertNotIn(PASSWORD, password)
        self.assertNotIn("argon2$", password)
        self.assertNotIn("student@example.test", email)
        self.assertNotIn("Private student", name)
        self.assertTrue(password.startswith("cb2:"))

    def test_reason_and_evidence_are_encrypted_at_rest(self):
        booking = self.raw()
        evidence = Evidence.objects.create(
            owner=self.student,
            filename="proof.pdf",
            content_type="application/pdf",
            content=b"%PDF-1.4 Private evidence",
            size=25,
        )
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT reason FROM {connection.ops.quote_name(booking._meta.db_table)} WHERE id=%s",
                [booking.id],
            )
            self.assertNotIn("Private booking reason", cursor.fetchone()[0])
            cursor.execute(
                f"SELECT content,filename FROM {connection.ops.quote_name(Evidence._meta.db_table)} WHERE id=%s",
                [evidence.id],
            )
            content, filename = cursor.fetchone()
        self.assertNotIn(b"Private evidence", bytes(content))
        self.assertNotIn("proof.pdf", filename)
        self.assertEqual(Evidence.objects.get(pk=evidence.pk).content, b"%PDF-1.4 Private evidence")

    def test_student_all_departments_and_teacher_computer_whitelist(self):
        for code in ("CS", "ENG", "MATH", "CHEM", "PHYS", "WMG", "BUSINESS"):
            department, _ = Department.objects.get_or_create(code=code, defaults={"name": code})
            for role in ("STUDENT", "TEACHER"):
                #Permissions are determined purely through calculation; there is no need to create passwords or database accounts for every possible combination.
                user = User(role=role, department=department, is_active=True)
                self.assertEqual(
                    policy.eligible(user, self.computer), role == "STUDENT" or code in {"CS", "ENG", "MATH"}
                )

    def test_classroom_support_and_specialist_hard_permissions(self):
        self.assertTrue(policy.eligible(self.teacher, self.classroom))
        self.assertTrue(policy.eligible(self.teacher, self.support))
        for actor in (self.student, self.other, self.admin):
            self.assertFalse(policy.eligible(actor, self.classroom))
            self.assertFalse(policy.eligible(actor, self.support))
        self.assertTrue(policy.eligible(self.student, self.chemical))
        self.assertFalse(policy.eligible(self.student, self.physical))
        self.assertTrue(policy.eligible(self.teacher, self.chemical))
        self.assertFalse(policy.eligible(self.teacher, self.room))
