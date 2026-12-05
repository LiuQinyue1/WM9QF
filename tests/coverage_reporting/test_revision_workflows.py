"""Exercise account, programme and UTC booking changes through the HTTP API."""

from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase

from booking.models import AuditEvent, Booking, Course, Programme, User
from tests.helpers import NOW, PASSWORD, APIClient, Fixtures, epoch


class RevisionWorkflowTests(Fixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.chem_programme = Programme.objects.create(
            code="CHEM-BSC", name="Chemistry BSc", department=cls.chem,
        )
        cls.phys_programme = Programme.objects.create(
            code="PHYS-BSC", name="Physics BSc", department=cls.phys,
        )
        cls.chem_course = Course.objects.create(code="CHEM101", name="Chemistry Fundamentals")
        cls.phys_course = Course.objects.create(code="PHYS101", name="Physics Fundamentals")
        cls.chem_course.programmes.add(cls.chem_programme)
        cls.phys_course.programmes.add(cls.phys_programme)
        cls.student.programme = cls.chem_programme
        cls.student.save(update_fields=["programme"])

    def setUp(self):
        frozen_clock = patch("booking.clock.now", return_value=NOW)
        self.clock = frozen_clock.start()
        self.addCleanup(frozen_clock.stop)
        self.api = APIClient()

    def data(self, response, status=200):
        self.assertEqual(response.status_code, status, response.content)
        return response.json()["data"]

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(response.json()["error"]["code"], code)

    def change_password(self, client, current, new):
        return client.request("POST", "/api/auth/change-password", {
            "current_password": current,
            "new_password": new,
            "confirm_password": new,
        })

    def course_ids(self, client):
        return [course["course_id"] for course in self.data(client.request("GET", "/api/courses"))["items"]]

    def test_created_student_can_book_own_course_after_first_password_change(self):
        temporary_password = "Wren!Dawn4-Forest"
        replacement = "Meadow!Lantern47"
        admin_api = APIClient()
        self.data(admin_api.login(self.admin))
        created = self.data(admin_api.request("POST", "/api/users", {
            "school_id": "U7012486",
            "user_name": "Example Student",
            "email_address": "u7012486@example.test",
            "password": temporary_password,
            "role": "STUDENT",
            "department_id": self.chem.pk,
            "programme_id": self.chem_programme.pk,
        }), 201)
        student = User.objects.get(pk=created["user_id"])
        self.assertEqual(created["school_id"], "u7012486")
        self.assertTrue(created["must_change_password"])

        first_login = self.data(self.api.login(student, temporary_password))["user"]
        self.assertTrue(first_login["must_change_password"])
        self.assertEqual(first_login["programme_id"], self.chem_programme.pk)
        self.assert_error(self.api.request("GET", "/api/courses"), 403, "PASSWORD_CHANGE_REQUIRED")
        booking = self.payload(course_id=self.chem_course.pk)
        self.assert_error(
            self.api.request("POST", "/api/bookings", booking, key="first-course-booking"),
            403,
            "PASSWORD_CHANGE_REQUIRED",
        )
        self.assertFalse(Booking.objects.filter(owner=student).exists())

        changed = self.data(self.change_password(self.api, temporary_password, replacement))
        self.assertTrue(changed["reauthenticate"])
        self.assert_error(self.api.request("GET", "/api/auth/me"), 401, "AUTH_REQUIRED")
        self.assert_error(APIClient().login(student, temporary_password), 401, "INVALID_CREDENTIALS")
        signed_in = self.data(self.api.login(student, replacement))["user"]
        self.assertFalse(signed_in["must_change_password"])
        self.assertEqual(self.course_ids(self.api), [self.chem_course.pk])

        response = self.api.request("POST", "/api/bookings", booking, key="first-course-booking")
        saved = self.data(response, 201)
        self.assertEqual((saved["user_id"], saved["course_id"]), (student.pk, self.chem_course.pk))
        self.assertEqual(Booking.objects.get(pk=saved["booking_id"]).course_id, self.chem_course.pk)

    def test_replayed_admin_reset_does_not_replace_the_students_new_password(self):
        reset_password = "Spruce!Harbour72"
        replacement = "Quartz!Willow58"
        self.data(self.api.login(self.student))
        admin_api = APIClient()
        self.data(admin_api.login(self.admin))
        path = f"/api/users/{self.student.pk}"
        reset = {"version": self.student.version, "password": reset_password}

        first = self.data(admin_api.request("PATCH", path, reset, key="student-password-reset"))
        self.assertTrue(first["must_change_password"])
        self.assert_error(self.api.request("GET", "/api/auth/me"), 401, "AUTH_REQUIRED")
        self.assert_error(APIClient().login(self.student, PASSWORD), 401, "INVALID_CREDENTIALS")

        signed_in = self.data(self.api.login(self.student, reset_password))["user"]
        self.assertTrue(signed_in["must_change_password"])
        self.assert_error(self.api.request("GET", "/api/bookings"), 403, "PASSWORD_CHANGE_REQUIRED")
        self.data(self.change_password(self.api, reset_password, replacement))
        active = self.data(self.api.login(self.student, replacement))["user"]

        replay = admin_api.request("PATCH", path, reset, key="student-password-reset")
        self.assertEqual(self.data(replay), first)
        self.assertEqual(replay.headers["Idempotency-Replayed"], "true")
        self.student.refresh_from_db()
        self.assertFalse(self.student.must_change_password)
        self.assertEqual(self.student.version, active["version"])
        self.assertTrue(self.student.check_password(replacement))
        self.data(self.api.request("GET", "/api/bookings"))
        updates = AuditEvent.objects.filter(action="user.update", entity_id=str(self.student.pk))
        self.assertEqual(updates.count(), 1)

    def test_programme_transfer_updates_an_open_session_and_preserves_existing_booking(self):
        self.data(self.api.login(self.student))
        previous_booking = self.raw(course=self.chem_course)
        self.assertEqual(self.course_ids(self.api), [self.chem_course.pk])
        admin_api = APIClient()
        self.data(admin_api.login(self.admin))
        self.data(admin_api.request("PATCH", f"/api/users/{self.student.pk}", {
            "version": self.student.version,
            "department_id": self.phys.pk,
            "programme_id": self.phys_programme.pk,
        }))

        self.assertEqual(self.course_ids(self.api), [self.phys_course.pk])
        previous = self.data(self.api.request("GET", f"/api/bookings/{previous_booking.pk}"))
        self.assertEqual(previous["course_id"], self.chem_course.pk)
        next_slot = self.payload(resource=self.room2, start=NOW.replace(hour=12))
        self.assert_error(
            self.api.request("POST", "/api/bookings", {**next_slot, "course_id": self.chem_course.pk}),
            422,
            "INVALID_COURSE",
        )
        upcoming = self.data(self.api.request("POST", "/api/bookings", {
            **next_slot, "course_id": self.phys_course.pk,
        }), 201)
        self.assertEqual(upcoming["course_id"], self.phys_course.pk)
        self.assertEqual(Booking.objects.filter(owner=self.student).count(), 2)

    def test_midnight_allows_reason_edit_after_rejecting_cancellation_and_reschedule(self):
        booking = self.raw(course=self.chem_course)
        path = f"/api/bookings/{booking.pk}"
        midnight = NOW.replace(hour=0)
        self.clock.return_value = midnight - timedelta(seconds=1)
        self.data(self.api.login(self.student))
        before = self.data(self.api.request("GET", path))
        self.assertIn("cancel", before["actions"])
        self.assertTrue(before["time_editable"])

        self.clock.return_value = midnight
        current = self.data(self.api.request("GET", path))
        self.assertNotIn("cancel", current["actions"])
        self.assertTrue(current["reason_only_edit"])
        version = {"version": before["version"]}
        self.assert_error(
            self.api.request("DELETE", path, version), 409, "CANCELLATION_DEADLINE_PASSED",
        )
        self.assert_error(
            self.api.request("PATCH", path, {**version, "resource_id": self.room2.pk}),
            409,
            "SAME_DAY_CHANGE_FORBIDDEN",
        )
        edited = self.data(self.api.request("PATCH", path, {**version, "booking_reason": "Revision session"}))
        self.assertEqual(edited["booking_reason"], "Revision session")
        self.assertEqual(edited["version"], before["version"] + 1)
        for field in ("resource_id", "course_id", "start_at", "end_at", "booking_status"):
            with self.subTest(field=field):
                self.assertEqual(edited[field], before[field])

    def test_checkout_can_retry_at_threshold_and_frees_the_room_for_the_next_student(self):
        self.data(self.api.login(self.student))
        booking = self.raw()
        path = f"/api/bookings/{booking.pk}"
        self.clock.return_value = booking.start_at
        checked_in = self.data(self.api.request("POST", path + "/check-in", {
            "version": booking.version, "card_id": "CARD-student",
        }))
        opens = booking.end_at - timedelta(minutes=30)
        self.assertEqual(checked_in["checkout_available_at"], epoch(opens))
        self.clock.return_value = opens - timedelta(seconds=1)
        payload = {"version": checked_in["version"]}
        checkout_key = "retry-at-checkout-threshold"
        self.assert_error(
            self.api.request("POST", path + "/check-out", payload, key=checkout_key),
            409,
            "CHECKOUT_WINDOW_CLOSED",
        )

        second_api = APIClient()
        self.data(second_api.login(self.second))
        next_booking = self.payload(start=opens + timedelta(minutes=15))
        self.assert_error(
            second_api.request("POST", "/api/bookings", next_booking), 409, "RESOURCE_CONFLICT",
        )

        self.clock.return_value = opens
        at_threshold = self.data(self.api.request("GET", path))
        self.assertIn("check-out", at_threshold["actions"])
        response = self.api.request("POST", path + "/check-out", payload, key=checkout_key)
        completed = self.data(response)
        self.assertNotIn("Idempotency-Replayed", response.headers)
        self.assertEqual((completed["booking_status"], completed["checkout_at"]), ("COMPLETED", epoch(opens)))
        next_response = self.data(second_api.request("POST", "/api/bookings", next_booking), 201)
        self.assertEqual(next_response["resource_id"], self.room.pk)
        self.assertEqual(next_response["user_id"], self.second.pk)
