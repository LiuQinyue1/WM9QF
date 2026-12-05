"""Verify upgrading a populated version 0003 test database to the WM9QF-5 schema."""

from datetime import timedelta
from io import StringIO

from django.contrib.auth.hashers import make_password
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from booking.crypto import blind_index
from booking.models import Booking, Course, User
from tests.helpers import NOW, APIClient


class RevisionMigrationTests(TransactionTestCase):
    def restore_current_schema(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_upgrade_preserves_legacy_password_and_course_linked_booking(self):
        executor = MigrationExecutor(connection)
        previous_schema = [("booking", "0003_user_user_username_ci_unique")]
        new_schema = [("booking", "0004_programmes_and_account_security")]
        self.addCleanup(self.restore_current_schema)
        old_apps = executor.migrate(previous_schema).apps

        long_password = "legacy-phrases-" * 5
        password_hash = make_password(long_password)
        email = "legacy-student@example.test"
        department = old_apps.get_model("booking", "Department").objects.create(code="CS", name="Computing")
        old_user = old_apps.get_model("booking", "User").objects.create(
            username="legacy-student",
            display_name="Legacy student",
            department=department,
            email=email,
            email_lookup=blind_index(email, "email"),
            password=password_hash,
        )
        old_course = old_apps.get_model("booking", "Course").objects.create(
            code="LEG101", name="Legacy course",
        )
        resource = old_apps.get_model("booking", "Resource").objects.create(
            code="LEGACY-ROOM", name="Legacy room", type_code="STUDY_ROOM",
        )
        start = NOW.replace(hour=10) - timedelta(days=1)
        end = start + timedelta(hours=1)
        old_booking = old_apps.get_model("booking", "Booking").objects.create(
            owner=old_user,
            resource=resource,
            course=old_course,
            start_at=start,
            end_at=end,
            checkin_at=start,
            checkout_at=end,
            status="COMPLETED",
            reason="Original private booking reason",
        )

        MigrationExecutor(connection).migrate(new_schema)
        call_command("load_course_catalogue", assign_demo_users=True, stdout=StringIO())

        user = User.objects.get(pk=old_user.pk)
        self.assertEqual(user.password, password_hash)
        self.assertEqual(user.email, email)
        self.assertIsNone(user.programme_id)
        self.assertFalse(user.must_change_password)
        course = Course.objects.get(pk=old_course.pk)
        self.assertEqual(course.name, "Legacy course")
        booking = Booking.objects.get(pk=old_booking.pk)
        self.assertEqual(
            (booking.owner_id, booking.resource_id, booking.course_id), (user.pk, resource.pk, course.pk),
        )

        client = APIClient()
        login = client.login(user, long_password)
        self.assertEqual(login.status_code, 200, login.content)
        self.assertFalse(login.json()["data"]["user"]["must_change_password"])
        history = client.request("GET", "/api/bookings?history=1")
        self.assertEqual(history.status_code, 200, history.content)
        items = history.json()["data"]["items"]
        self.assertEqual([item["booking_id"] for item in items], [old_booking.pk])
        self.assertEqual(items[0]["course_id"], course.pk)
        self.assertEqual(items[0]["booking_reason"], "Original private booking reason")

        new_password = "Juniper Bridge 47"
        changed = client.request("POST", "/api/auth/change-password", {
            "current_password": long_password, "new_password": new_password, "confirm_password": new_password,
        })
        self.assertEqual(changed.status_code, 200, changed.content)
        user.refresh_from_db()
        self.assertTrue(user.check_password(new_password))
