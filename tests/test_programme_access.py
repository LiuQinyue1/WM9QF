"""Enforce strict disciplinary isolation via real-world API validation, preventing users from bypassing dropdown menu filters to submit courses from outside their designated field of study."""

from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings

from booking import services
from booking.errors import AppError
from booking.models import Booking, Course, Programme, User
from tests.helpers import NOW, PASSWORD, APIClient, Fixtures


@override_settings(RATE_LIMITS_ENABLED=False, SECURE_SSL_REDIRECT=False)
class ProgrammeAccessTests(Fixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.chem_programme = Programme.objects.create(code="CHEM-BSC", name="Chemistry BSc", department=cls.chem)
        cls.chem_other = Programme.objects.create(code="CHEM-MSC", name="Chemistry MSc", department=cls.chem)
        cls.phys_programme = Programme.objects.create(code="PHYS-BSC", name="Physics BSc", department=cls.phys)
        cls.inactive_programme = Programme.objects.create(
            code="CHEM-OLD", name="Former programme", department=cls.chem, is_active=False
        )
        cls.student.programme = cls.chem_programme
        cls.student.save(update_fields=["programme"])
        cls.second.programme = cls.phys_programme
        cls.second.save(update_fields=["programme"])
        cls.own_course = Course.objects.create(code="CH001", name="Own module")
        cls.own_course.programmes.add(cls.chem_programme)
        cls.same_department_course = Course.objects.create(code="CH002", name="Another programme module")
        cls.same_department_course.programmes.add(cls.chem_other)
        cls.foreign_course = Course.objects.create(code="PX001", name="Foreign module")
        cls.foreign_course.programmes.add(cls.phys_programme)
        cls.shared_course = Course.objects.create(code="SH001", name="Shared module")
        cls.shared_course.programmes.add(cls.chem_programme, cls.chem_other, cls.phys_programme)
        cls.inactive_course = Course.objects.create(code="CH000", name="Archived module", is_active=False)
        cls.inactive_course.programmes.add(cls.chem_programme)
        cls.orphan_course = Course.objects.create(code="OLD001", name="Unassigned legacy module")

    def setUp(self):
        clock = patch("booking.clock.now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)
        self.api = APIClient()

    def result(self, response, status=200):
        self.assertEqual(response.status_code, status, response.content)
        return response.json()["data" if status < 400 else "error"]

    def login(self, user=None):
        return self.result(self.api.login(user or self.student))

    def course_ids(self):
        return [row["course_id"] for row in self.result(self.api.request("GET", "/api/courses"))["items"]]

    def student_payload(self, **changes):
        return {
            "school_id": "u5839963",
            "user_name": "Example learner",
            "email_address": "example.learner@warwick.example",
            "password": PASSWORD,
            "role": "STUDENT",
            "department_id": self.chem.pk,
            "programme_id": self.chem_programme.pk,
            **changes,
        }

    def test_student_only_sees_own_active_programme_and_courses(self):
        login = self.login()
        self.assertEqual(login["user"]["programme_id"], self.chem_programme.pk)
        self.assertEqual(login["user"]["programme_code"], "CHEM-BSC")
        self.assertCountEqual(self.course_ids(), [self.own_course.pk, self.shared_course.pk])
        catalog = self.result(self.api.request("GET", "/api/catalog"))
        self.assertEqual([item["programme_id"] for item in catalog["programmes"]], [self.chem_programme.pk])
        self.assertEqual(
            self.result(self.api.request("GET", f"/api/courses/{self.own_course.pk}"))["course_id"],
            self.own_course.pk,
        )
        for course in (self.same_department_course, self.foreign_course, self.inactive_course, self.orphan_course):
            with self.subTest(code=course.code):
                self.result(self.api.request("GET", f"/api/courses/{course.pk}"), 404)

    def test_direct_cross_programme_course_booking_fails_without_partial_records(self):
        self.login()
        for course in (self.same_department_course, self.foreign_course, self.inactive_course, self.orphan_course):
            with self.subTest(code=course.code):
                error = self.result(self.api.request("POST", "/api/bookings", self.payload(course_id=course.pk)), 422)
                self.assertEqual(error["code"], "INVALID_COURSE")
        self.assertFalse(Booking.objects.exists())
        booking = self.result(self.api.request("POST", "/api/bookings", self.payload(course_id=self.own_course.pk)), 201)
        self.assertEqual(Booking.objects.get(pk=booking["booking_id"]).course_id, self.own_course.pk)

    def test_shared_course_is_available_to_both_programmes_without_duplicate_rows(self):
        for user in (self.student, self.second, self.teacher):
            with self.subTest(user=user.username):
                self.login(user)
                self.assertEqual(self.course_ids().count(self.shared_course.pk), 1)
        self.login(self.second)
        booking = self.result(self.api.request("POST", "/api/bookings", self.payload(course_id=self.shared_course.pk)), 201)
        self.assertEqual(Booking.objects.get(pk=booking["booking_id"]).course_id, self.shared_course.pk)

    def test_unassigned_student_sees_no_courses_but_can_make_unlinked_booking(self):
        self.login(self.third)
        self.assertEqual(self.course_ids(), [])
        self.assertEqual(self.result(self.api.request("GET", "/api/catalog"))["programmes"], [])
        self.result(self.api.request("POST", "/api/bookings", self.payload(course_id=self.own_course.pk)), 422)
        self.result(self.api.request("POST", "/api/bookings", self.payload()), 201)

    def test_inactive_or_mismatched_programme_does_not_grant_course_access(self):
        for programme in (self.inactive_programme, self.phys_programme):
            with self.subTest(programme=programme.code):
                User.objects.filter(pk=self.student.pk).update(programme=programme)
                self.login()
                self.assertEqual(self.course_ids(), [])
                self.assertEqual(self.result(self.api.request("GET", "/api/catalog"))["programmes"], [])
                self.result(self.api.request("POST", "/api/bookings", self.payload(course_id=self.shared_course.pk)), 422)

    def test_inactivated_programme_hides_previously_available_courses(self):
        self.login()
        self.assertIn(self.own_course.pk, self.course_ids())
        Programme.objects.filter(pk=self.chem_programme.pk).update(is_active=False)
        self.assertEqual(self.course_ids(), [])
        self.result(self.api.request("GET", f"/api/courses/{self.own_course.pk}"), 404)

    def test_teacher_department_fallback_and_explicit_programme(self):
        self.login(self.teacher)
        self.assertCountEqual(self.course_ids(), [self.own_course.pk, self.same_department_course.pk, self.shared_course.pk])
        catalog = self.result(self.api.request("GET", "/api/catalog"))
        self.assertCountEqual(
            [row["programme_id"] for row in catalog["programmes"]], [self.chem_programme.pk, self.chem_other.pk]
        )
        User.objects.filter(pk=self.teacher.pk).update(programme=self.chem_other)
        self.assertCountEqual(self.course_ids(), [self.same_department_course.pk, self.shared_course.pk])

    def test_admin_can_see_archived_unassigned_and_all_programmes(self):
        self.login(self.admin)
        self.assertCountEqual(self.course_ids(), list(Course.objects.values_list("pk", flat=True)))
        catalog = self.result(self.api.request("GET", "/api/catalog"))
        self.assertEqual(len(catalog["programmes"]), Programme.objects.count())

    def test_active_course_requires_existing_unique_active_programmes(self):
        self.login(self.admin)
        for programme_ids in ([], None, "1", [True], [0], [999999], [self.inactive_programme.pk], [self.chem_programme.pk] * 2):
            with self.subTest(programme_ids=programme_ids):
                self.result(self.api.request("POST", "/api/courses", {
                    "course_code": "NEW", "course_name": "New module", "programme_ids": programme_ids,
                }), 422)
        self.result(self.api.request("POST", "/api/courses", {"course_code": "NEW", "course_name": "New module"}), 422)
        self.assertFalse(Course.objects.filter(code="NEW").exists())

    def test_admin_updates_shared_course_memberships_transactionally(self):
        self.login(self.admin)
        created = self.result(self.api.request("POST", "/api/courses", {
            "course_code": "NEW", "course_name": "New shared module",
            "programme_ids": [self.chem_programme.pk, self.phys_programme.pk],
        }), 201)
        self.assertCountEqual(created["programme_ids"], [self.chem_programme.pk, self.phys_programme.pk])
        path = f"/api/courses/{created['course_id']}"
        self.result(self.api.request("PATCH", path, {"version": created["version"], "programme_ids": []}), 422)
        current = Course.objects.get(pk=created["course_id"])
        self.assertEqual(current.version, created["version"])
        self.assertCountEqual(current.programmes.values_list("pk", flat=True), created["programme_ids"])
        updated = self.result(self.api.request("PATCH", path, {
            "version": created["version"], "programme_ids": [self.phys_programme.pk],
        }))
        self.assertEqual(updated["programme_ids"], [self.phys_programme.pk])
        self.login()
        self.result(self.api.request("GET", path), 404)

    def test_admin_student_creation_requires_active_matching_programme(self):
        self.login(self.admin)
        for programme_id, code in (
            (None, "PROGRAMME_REQUIRED"),
            (self.phys_programme.pk, "PROGRAMME_DEPARTMENT_MISMATCH"),
            (self.inactive_programme.pk, "PROGRAMME_INACTIVE"),
        ):
            with self.subTest(programme_id=programme_id):
                error = self.result(self.api.request("POST", "/api/users", self.student_payload(programme_id=programme_id)), 422)
                self.assertEqual(error["code"], code)
        self.assertFalse(User.objects.filter(username="u5839963").exists())
        created = self.result(self.api.request("POST", "/api/users", self.student_payload()), 201)
        self.assertEqual(created["school_id"], "u5839963")
        self.assertEqual(created["programme_id"], self.chem_programme.pk)
        self.assertTrue(created["must_change_password"])
        university_user = User.objects.get(pk=created["user_id"])
        self.result(APIClient().login(university_user))

    def test_admin_cannot_change_department_without_consistent_programme(self):
        self.login(self.admin)
        path = f"/api/users/{self.student.pk}"
        original_version = self.student.version
        error = self.result(self.api.request("PATCH", path, {
            "version": original_version, "department_id": self.phys.pk,
        }), 422)
        self.assertEqual(error["code"], "PROGRAMME_DEPARTMENT_MISMATCH")
        self.student.refresh_from_db()
        self.assertEqual(self.student.department_id, self.chem.pk)
        self.assertEqual(self.student.version, original_version)
        updated = self.result(self.api.request("PATCH", path, {
            "version": original_version, "department_id": self.phys.pk, "programme_id": self.phys_programme.pk,
        }))
        self.assertEqual(updated["programme_id"], self.phys_programme.pk)
        self.login()
        self.assertCountEqual(self.course_ids(), [self.foreign_course.pk, self.shared_course.pk])

    def test_student_cannot_change_own_programme_or_course_membership(self):
        self.login()
        self.result(self.api.request("PATCH", f"/api/users/{self.student.pk}", {
            "version": self.student.version, "programme_id": self.phys_programme.pk,
        }), 403)
        self.result(self.api.request("PATCH", f"/api/courses/{self.foreign_course.pk}", {
            "version": self.foreign_course.version, "programme_ids": [self.chem_programme.pk],
        }), 403)
        self.student.refresh_from_db()
        self.assertEqual(self.student.programme_id, self.chem_programme.pk)

    def test_admin_booking_edit_validates_course_against_owner_programme(self):
        booking = self.raw(start=NOW.replace(hour=10) + timedelta(days=1), course=self.own_course)
        # Administrators can view all courses; however, when modifying a booking, the service layer must still adhere to the professional scope of the person who made the booking.
        with self.assertRaises(AppError) as caught:
            services.update_booking(self.admin, booking.pk, {
                "version": booking.version, "course_id": self.foreign_course.pk,
            })
        self.assertEqual(caught.exception.code, "INVALID_COURSE")
        booking.refresh_from_db()
        self.assertEqual(booking.course_id, self.own_course.pk)
