"""Security of actual Django request chains and the API contract between frontend and backend."""

import base64
from datetime import timedelta
from unittest.mock import patch

from django.db import OperationalError, connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from booking import middleware
from booking.models import Booking, Course, Evidence, IdempotencyRecord, NoShow, Notification, Programme, Resource, User
from tests.helpers import NOW, PASSWORD, APIClient, Fixtures


@override_settings(RATE_LIMITS_ENABLED=False, SECURE_SSL_REDIRECT=False)
class APITests(Fixtures, TestCase):
    def setUp(self):
        self.clock = patch("booking.clock.now", return_value=NOW)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        middleware.clear_local_limits()
        self.client_api = APIClient()

    def login(self, user=None):
        response = self.client_api.login(user or self.student)
        self.assertEqual(response.status_code, 200, response.content)
        return response

    def check(self, response, status):
        self.assertEqual(response.status_code, status, response.content)
        return response.json()["data" if status < 400 else "error"]

    def test_public_health_and_unknown_route_json(self):
        self.check(self.client_api.request("GET", "/api/health"), 200)
        response = self.client_api.request("GET", "/api/unknown-endpoint")
        self.assertIn(response.status_code, (401, 404))
        self.assertIn("error", response.json())

    def test_login_requires_csrf_and_password(self):
        self.check(
            self.client_api.request(
                "POST", "/api/auth/login", {"identifier": self.student.username, "password": PASSWORD}
            ),
            403,
        )
        self.check(self.client_api.login(self.student, "IncorrectPassword!"), 401)
        response = self.login()
        self.assertEqual(response.json()["data"]["user"]["user_id"], self.student.id)
        cookie = response.cookies["campus_session"]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Strict")
        self.assertNotIn("password", response.json()["data"]["user"])
        self.assertNotIn(PASSWORD, response.content.decode())
        self.assertNotIn("argon2$", response.content.decode())

    def test_each_role_correct_and_wrong_password(self):
        for user in (self.student, self.teacher, self.admin, self.other):
            with self.subTest(role=user.role):
                client = APIClient()
                self.check(client.login(user, "IncorrectPassword!"), 401)
                data = self.check(client.login(user), 200)
                self.assertEqual(data["user"]["role"], user.role)

    def test_email_login_uses_blind_index(self):
        self.client_api.request("GET", "/api/auth/csrf")
        response = self.client_api.request(
            "POST", "/api/auth/login", {"identifier": self.student.email.upper(), "password": PASSWORD}
        )
        self.assertEqual(self.check(response, 200)["user"]["user_id"], self.student.id)

    def test_login_rotates_session_and_old_session_is_invalid(self):
        self.login()
        old_cookie = self.client_api.native.cookies["campus_session"].value
        self.login()
        self.assertNotEqual(old_cookie, self.client_api.native.cookies["campus_session"].value)
        stale = APIClient()
        stale.native.cookies["campus_session"] = old_cookie
        self.check(stale.request("GET", "/api/auth/me"), 401)

    def test_logout_requires_csrf_and_revokes_session(self):
        self.login()
        self.check(self.client_api.request("POST", "/api/auth/logout", csrf=False), 403)
        self.check(self.client_api.request("POST", "/api/auth/logout"), 200)
        self.check(self.client_api.request("GET", "/api/auth/me"), 401)

    def test_password_change_and_deactivation_revoke_existing_sessions(self):
        self.login()
        self.student.set_password("ChangedPassword!2030")
        self.student.save(update_fields=["password"])
        self.check(self.client_api.request("GET", "/api/auth/me"), 401)
        self.student.set_password(PASSWORD)
        self.student.save(update_fields=["password"])
        self.login()
        self.student.is_active = False
        self.student.save(update_fields=["is_active"])
        self.check(self.client_api.request("GET", "/api/auth/me"), 401)

    def test_student_classroom_hidden_and_direct_booking_denied(self):
        self.login()
        data = self.check(self.client_api.request("GET", "/api/resources"), 200)
        self.assertNotIn(self.classroom.id, [row["resource_id"] for row in data["items"]])
        self.check(self.client_api.request("GET", f"/api/resources/{self.classroom.id}"), 404)
        self.check(self.client_api.request("POST", "/api/bookings", self.payload(self.classroom)), 403)

    def test_specialist_visible_but_not_bookable_for_wrong_department(self):
        self.login(self.second)
        data = self.check(self.client_api.request("GET", "/api/resources"), 200)
        resource = next(row for row in data["items"] if row["resource_id"] == self.chemical.id)
        self.assertFalse(resource["eligible"])
        self.check(self.client_api.request("POST", "/api/bookings", self.payload(self.chemical)), 403)

    def test_booking_idempotency_replay_and_payload_conflict(self):
        self.login()
        payload, key = self.payload(), "same-booking-key"
        first = self.client_api.request("POST", "/api/bookings", payload, key=key)
        data = self.check(first, 201)
        second = self.client_api.request("POST", "/api/bookings", payload, key=key)
        self.assertEqual(self.check(second, 201), data)
        self.assertEqual(second.headers.get("Idempotency-Replayed"), "true")
        self.check(
            self.client_api.request(
                "POST", "/api/bookings", {**payload, "booking_reason": "Different content"}, key=key
            ),
            409,
        )
        self.assertEqual(Booking.objects.count(), 1)
        self.assertEqual(IdempotencyRecord.objects.count(), 1)
        self.check(
            self.client_api.request(
                "POST",
                "/api/bookings",
                {**payload, "booking_reason": payload["booking_reason"].lower()},
                key=key,
            ),
            409,
        )

    def test_missing_idempotency_and_csrf_do_not_create(self):
        self.login()
        self.check(self.client_api.request("POST", "/api/bookings", self.payload(), key=False), 422)
        self.check(self.client_api.request("POST", "/api/bookings", self.payload(), csrf=False), 403)
        self.assertEqual(Booking.objects.count(), 0)

    def test_unknown_fields_and_owner_injection_rejected(self):
        self.login()
        for field, value in (
            ("user_id", self.second.id),
            ("owner_id", self.second.id),
            ("status", "CHECKED_IN"),
            ("password_hash", "fake"),
        ):
            with self.subTest(field=field):
                self.check(
                    self.client_api.request("POST", "/api/bookings", self.payload(**{field: value})), 422
                )
        self.assertFalse(Booking.objects.exists())

    def test_stale_version_cannot_overwrite(self):
        self.login()
        data = self.check(self.client_api.request("POST", "/api/bookings", self.payload()), 201)
        endpoint = f"/api/bookings/{data['booking_id']}"
        changed = self.check(
            self.client_api.request(
                "PATCH", endpoint, {"version": data["version"], "booking_reason": "Accepted update"}
            ),
            200,
        )
        self.check(
            self.client_api.request(
                "PATCH", endpoint, {"version": data["version"], "booking_reason": "Stale update"}
            ),
            409,
        )
        self.assertGreater(changed["version"], data["version"])
        self.assertEqual(Booking.objects.get(pk=data["booking_id"]).reason, "Accepted update")

    def test_non_owner_cannot_mutate_booking(self):
        booking = self.raw(owner=self.second)
        self.login()
        self.check(
            self.client_api.request(
                "PATCH",
                f"/api/bookings/{booking.id}",
                {"version": booking.version, "booking_reason": "Overwrite"},
            ),
            404,
        )
        self.check(
            self.client_api.request(
                "POST", f"/api/bookings/{booking.id}/cancel", {"version": booking.version}
            ),
            404,
        )

    def test_admin_endpoints_forbidden_to_student(self):
        self.login()
        for route in ("/api/users", "/api/approvals", "/api/analytics"):
            self.check(self.client_api.request("GET", route), 403)
        self.check(
            self.client_api.request(
                "POST",
                "/api/resources",
                {"resource_code": "X", "resource_name": "X", "type_code": "STUDY_ROOM"},
            ),
            403,
        )

    def test_sql_injection_query_does_not_bypass_account_or_destroy_tables(self):
        self.check(self.client_api.login(type("Login", (), {"username": "' OR 1=1 --"})(), PASSWORD), 401)
        self.login()
        self.check(
            self.client_api.request("GET", "/api/resources?q=%27%3B%20DROP%20TABLE%20booking_user%3B--"), 200
        )
        self.assertTrue(User.objects.filter(pk=self.student.pk).exists())

    def test_xss_reason_stays_json_text_and_sensitive_hashes_never_return(self):
        self.login()
        reason = '<script>alert("x")</script>'
        response = self.client_api.request("POST", "/api/bookings", self.payload(booking_reason=reason))
        self.check(response, 201)
        self.assertTrue(response.headers["Content-Type"].startswith("application/json"))
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertNotIn("password_hash", response.content.decode())
        self.assertNotIn("argon2$", response.content.decode())
        self.assertEqual(Booking.objects.get().reason, reason)

    def test_calendar_masks_other_people_and_booking_reason(self):
        booking = self.raw(owner=self.second)
        self.login()
        response = self.client_api.request(
            "GET",
            f"/api/calendar?resource_id={self.room.id}&start_at={int(booking.start_at.timestamp())}&end_at={int(booking.end_at.timestamp())}",
        )
        self.check(response, 200)
        body = response.content.decode()
        self.assertNotIn("Private second", body)
        self.assertNotIn("Private booking reason", body)
        self.assertNotIn("second@example.test", body)

    def test_course_sessions_removed_and_no_teaching_conflict(self):
        self.login(self.teacher)
        self.check(self.client_api.request("GET", "/api/course-sessions"), 410)
        self.check(self.client_api.request("POST", "/api/bookings", self.payload(self.classroom)), 201)

    def test_foreign_origin_and_invalid_host_rejected(self):
        self.client_api.request("GET", "/api/auth/csrf")
        self.check(
            self.client_api.request(
                "POST",
                "/api/auth/login",
                {"identifier": "student", "password": PASSWORD},
                HTTP_ORIGIN="https://evil.example",
            ),
            403,
        )
        self.check(self.client_api.request("GET", "/api/health", HTTP_HOST="evil.example"), 403)

    def test_malformed_json_and_body_limit_are_explicit_errors(self):
        self.client_api.request("GET", "/api/auth/csrf")
        headers = {"HTTP_X_CSRF_TOKEN": self.client_api.csrf}
        for raw in (b"{", b'{"identifier":NaN}', b"[]"):
            response = self.client_api.native.generic(
                "POST", "/api/auth/login", raw, content_type="application/json", **headers
            )
            self.assertIn(response.status_code, (400, 422), response.content)
        self.check(self.client_api.request("POST", "/api/auth/login", {"identifier": "x" * 70000}), 413)

    def test_evidence_is_private_attachment_and_rejects_active_content(self):
        self.login()
        content = b"%PDF-1.4\nPrivate proof\n%%EOF"
        data = self.check(
            self.client_api.request(
                "POST",
                "/api/evidence",
                {"filename": "proof.pdf", "content_base64": base64.b64encode(content).decode()},
            ),
            201,
        )
        downloaded = self.client_api.request("GET", f"/api/evidence/{data['evidence_id']}")
        self.assertEqual(downloaded.status_code, 200)
        self.assertIn("attachment", downloaded.headers["Content-Disposition"])
        self.assertEqual(downloaded.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(downloaded.content, content)
        other = APIClient()
        self.check(other.login(self.second), 200)
        response = other.request("GET", f"/api/evidence/{data['evidence_id']}")
        self.assertIn(response.status_code, (403, 404))
        self.check(
            self.client_api.request(
                "POST",
                "/api/evidence",
                {
                    "filename": "attack.html",
                    "content_base64": base64.b64encode(b"<script>alert(1)</script>").decode(),
                },
            ),
            422,
        )
        self.assertEqual(Evidence.objects.count(), 1)

    def test_empty_results_and_pagination_limits(self):
        self.login()
        data = self.check(self.client_api.request("GET", "/api/bookings"), 200)
        self.assertEqual(data["items"], [])
        self.assertIsNone(data["next_offset"])
        self.check(self.client_api.request("GET", "/api/resources?limit=1000000"), 422)
        self.check(self.client_api.request("GET", "/api/resources?limit=2&limit=3"), 422)
        first = self.check(self.client_api.request("GET", "/api/resources?limit=2"), 200)
        self.assertEqual(len(first["items"]), 2)
        self.assertEqual(first["next_offset"], 2)

    def test_failed_mutation_does_not_create_receipt_or_partial_record(self):
        self.raw(owner=self.second)
        self.login()
        self.check(
            self.client_api.request("POST", "/api/bookings", self.payload(), key="conflicting-key"), 409
        )
        self.assertEqual(Booking.objects.count(), 1)
        self.assertEqual(IdempotencyRecord.objects.count(), 0)

    def test_database_error_returns_private_retryable_json(self):
        self.login()
        with patch(
            "booking.idempotency.User.objects.select_for_update",
            side_effect=OperationalError("internal password and /private/database/path"),
        ):
            response = self.client_api.request("POST", "/api/bookings", self.payload())
        self.assertEqual(self.check(response, 503)["code"], "DATABASE_BUSY")
        self.assertNotIn("/private/", response.content.decode())
        self.assertNotIn("Traceback", response.content.decode())

    @override_settings(
        RATE_LIMITS_ENABLED=True, REDIS_URL="", LOGIN_RATE_LIMIT=2, ANON_RATE_LIMIT=100, API_RATE_LIMIT=100
    )
    def test_login_rate_limit_prevents_more_password_checks(self):
        self.client_api.request("GET", "/api/auth/csrf")
        for _ in range(2):
            self.check(
                self.client_api.request(
                    "POST", "/api/auth/login", {"identifier": "student", "password": "Wrong"}
                ),
                401,
            )
        response = self.client_api.request(
            "POST", "/api/auth/login", {"identifier": "student", "password": PASSWORD}
        )
        self.check(response, 429)
        self.assertIn("Retry-After", response.headers)

    @override_settings(RATE_LIMITS_ENABLED=True, REDIS_URL="redis://127.0.0.1:1/0")
    def test_shared_limiter_outage_fails_closed(self):
        with patch("booking.middleware._redis", side_effect=OSError("unreachable")):
            response = self.client_api.request("GET", "/api/health")
        self.assertEqual(self.check(response, 503)["code"], "RATE_LIMIT_UNAVAILABLE")

    @override_settings(RATE_LIMITS_ENABLED=True, REDIS_URL="", API_RATE_LIMIT=2)
    def test_authenticated_api_rate_limit(self):
        self.login()
        self.check(self.client_api.request("GET", "/api/resources"), 200)
        self.check(self.client_api.request("GET", "/api/resources"), 200)
        self.check(self.client_api.request("GET", "/api/resources"), 429)

    def test_resource_list_query_count_does_not_grow_per_row(self):
        self.login()
        with CaptureQueriesContext(connection) as small:
            self.check(self.client_api.request("GET", "/api/resources?limit=100"), 200)
        Resource.objects.bulk_create(
            [Resource(code=f"MANY-{n}", name=f"Resource {n}", type_code="STUDY_ROOM") for n in range(40)]
        )
        with CaptureQueriesContext(connection) as large:
            response = self.client_api.request("GET", "/api/resources?limit=100")
            data = self.check(response, 200)
        self.assertGreater(len(data["items"]), 40)
        self.assertLessEqual(len(large), len(small) + 2)
        self.assertLess(len(large), 15)

    def test_admin_resource_crud_versions_and_in_use_protection(self):
        self.login(self.admin)
        data = self.check(
            self.client_api.request(
                "POST",
                "/api/resources",
                {
                    "resource_code": "NEW-ROOM",
                    "resource_name": "New room",
                    "type_code": "STUDY_ROOM",
                    "resource_status": "ACTIVE",
                    "capacity": 12,
                    "location": "Building A",
                },
            ),
            201,
        )
        path = f"/api/resources/{data['resource_id']}"
        changed = self.check(
            self.client_api.request("PATCH", path, {"version": data["version"], "capacity": 16}), 200
        )
        self.check(self.client_api.request("PATCH", path, {"version": data["version"], "capacity": 20}), 409)
        self.check(self.client_api.request("DELETE", path, {"version": changed["version"]}), 200)
        self.assertFalse(Resource.objects.filter(pk=data["resource_id"]).exists())
        self.raw()
        self.check(
            self.client_api.request(
                "PATCH",
                f"/api/resources/{self.room.id}",
                {
                    "version": self.room.version,
                    "resource_status": "MAINTENANCE",
                },
            ),
            409,
        )
        self.room.refresh_from_db()
        self.assertEqual(self.room.status, "ACTIVE")

    def test_admin_user_create_edit_deactivate_without_secret_disclosure(self):
        self.login(self.admin)
        programme = Programme.objects.create(code="CHEM-BSC", name="Chemistry BSc", department=self.chem)
        data = self.check(
            self.client_api.request(
                "POST",
                "/api/users",
                {
                    "school_id": "NEW-STUDENT",
                    "user_name": "New student",
                    "email_address": "new@example.test",
                    "password": PASSWORD,
                    "role": "STUDENT",
                    "department_id": self.chem.id,
                    "programme_id": programme.pk,
                    "card_id": "NEW-CARD",
                },
            ),
            201,
        )
        self.assertEqual(data["school_id"], "new-student")
        path = f"/api/users/{data['user_id']}"
        response = self.client_api.request("GET", path)
        self.check(response, 200)
        self.assertNotIn("password", response.json()["data"])
        for secret in (PASSWORD, "NEW-CARD", "argon2", "password_hash", "card_digest", "email_lookup"):
            self.assertNotIn(secret, response.content.decode())
        user = User.objects.get(pk=data["user_id"])
        self.assertTrue(user.check_password(PASSWORD))
        changed = self.check(
            self.client_api.request(
                "PATCH",
                path,
                {
                    "version": data["version"],
                    "user_name": "Updated name",
                    "is_active": False,
                },
            ),
            200,
        )
        self.check(
            self.client_api.request("PATCH", path, {"version": data["version"], "user_name": "Stale name"}),
            409,
        )
        self.assertFalse(changed["is_active"])
        self.check(APIClient().login(user), 401)
        self.check(self.client_api.request("DELETE", path, {"version": changed["version"]}), 200)
        self.assertFalse(User.objects.filter(pk=user.pk).exists())

    def test_admin_cannot_deactivate_self_or_remove_last_admin_role(self):
        self.login(self.admin)
        path = f"/api/users/{self.admin.id}"
        for payload in ({"is_active": False}, {"role": "TEACHER"}):
            self.check(
                self.client_api.request("PATCH", path, {"version": self.admin.version, **payload}), 409
            )
        self.check(self.client_api.request("DELETE", path, {"version": self.admin.version}), 409)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertEqual(self.admin.role, "ADMIN")

    def test_course_crud_keeps_catalogue_without_creating_timetable_occupancy(self):
        self.login(self.admin)
        programme = Programme.objects.create(code="CS-BSC", name="Computer Science BSc", department=self.cs)
        data = self.check(
            self.client_api.request(
                "POST", "/api/courses", {
                    "course_code": "WM9QF", "course_name": "Software development", "programme_ids": [programme.pk]
                }
            ),
            201,
        )
        path = f"/api/courses/{data['course_id']}"
        changed = self.check(
            self.client_api.request(
                "PATCH", path, {"version": data["version"], "course_name": "Updated course"}
            ),
            200,
        )
        self.check(
            self.client_api.request("PATCH", path, {"version": data["version"], "is_active": False}), 409
        )
        self.check(self.client_api.request("DELETE", path, {"version": changed["version"]}), 200)
        self.assertFalse(Course.objects.exists())
        self.assertFalse(Booking.objects.exists())

    def test_enum_and_identifier_type_fuzz_returns_validation_errors(self):
        self.login(self.admin)
        for value in ([], {}, True, 0, None):
            with self.subTest(value=value):
                for field in ("type_code", "resource_status"):
                    self.check(
                        self.client_api.request(
                            "POST",
                            "/api/resources",
                            {
                                "resource_code": "BAD",
                                "resource_name": "Bad resource",
                                "type_code": "STUDY_ROOM",
                                field: value,
                            },
                        ),
                        422,
                    )
                self.check(
                    self.client_api.request(
                        "PATCH",
                        f"/api/users/{self.student.id}",
                        {"version": self.student.version, "role": value},
                    ),
                    422,
                )
        self.assertFalse(Resource.objects.filter(code="BAD").exists())

    def test_notification_owner_scope_version_and_idempotent_read(self):
        notice = Notification.objects.create(
            owner=self.student, kind="WARNING", event_key="private-warning", message="Private warning"
        )
        other_notice = Notification.objects.create(
            owner=self.second, kind="WARNING", event_key="other-warning", message="Other warning"
        )
        self.login()
        data = self.check(self.client_api.request("GET", "/api/notifications"), 200)
        self.assertEqual([row["notification_id"] for row in data["items"]], [notice.id])
        self.check(
            self.client_api.request(
                "POST", f"/api/notifications/{other_notice.id}/read", {"version": other_notice.version}
            ),
            404,
        )
        path = f"/api/notifications/{notice.id}/read"
        payload = {"version": notice.version}
        first = self.check(self.client_api.request("POST", path, payload, key="read-notification"), 200)
        replay = self.check(self.client_api.request("POST", path, payload, key="read-notification"), 200)
        self.assertEqual(first, replay)
        self.assertEqual(first["read_at"], int(NOW.timestamp()))
        self.check(self.client_api.request("POST", path, payload), 409)

    def test_receipt_write_failure_rolls_back_booking_and_retry_succeeds(self):
        self.login()
        with patch(
            "booking.idempotency.IdempotencyRecord.objects.create",
            side_effect=OperationalError("disk unavailable"),
        ):
            self.check(
                self.client_api.request("POST", "/api/bookings", self.payload(), key="rollback-and-retry"),
                503,
            )
        self.assertFalse(Booking.objects.exists())
        self.assertFalse(IdempotencyRecord.objects.exists())
        self.check(
            self.client_api.request("POST", "/api/bookings", self.payload(), key="rollback-and-retry"), 201
        )
        self.assertEqual(Booking.objects.count(), 1)
        self.assertEqual(IdempotencyRecord.objects.count(), 1)

    @override_settings(
        SECURE_SSL_REDIRECT=True,
        TRUST_PROXY_HEADERS=True,
        TRUSTED_PROXY_IPS=["127.0.0.1"],
        SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
    )
    def test_only_trusted_proxy_can_assert_https(self):
        forged = self.client_api.request(
            "GET", "/api/health", REMOTE_ADDR="192.0.2.15", HTTP_X_FORWARDED_PROTO="https"
        )
        self.assertEqual(forged.status_code, 301)
        self.assertTrue(forged.headers["Location"].startswith("https://"))
        trusted = self.client_api.request(
            "GET", "/api/health", REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_PROTO="https"
        )
        self.check(trusted, 200)

    def test_extremely_large_path_identifier_is_safe_validation_error(self):
        self.login()
        response = self.client_api.request("GET", "/api/bookings/" + "9" * 5000)
        self.check(response, 422)
        self.assertNotIn("Traceback", response.content.decode())

    def test_only_admin_can_approve_or_revoke_through_real_request_chain(self):
        pending = self.raw(status="PENDING", is_special=True, evidence_text="Documented need")
        old = self.raw(
            start=NOW.replace(hour=10) - timedelta(days=1), status="CANCELLED", cancel_reason="NO_SHOW"
        )
        absence = NoShow.objects.create(
            booking=old, user=self.student, occurred_at=old.start_at + timedelta(minutes=15)
        )
        decision_path = f"/api/bookings/{pending.id}/decision"
        revoke_path = f"/api/no-shows/{absence.id}/revoke"
        decision = {"version": pending.version, "decision": "APPROVE", "reason": "Evidence reviewed"}
        for user in (self.student, self.teacher, self.other):
            self.login(user)
            self.check(self.client_api.request("POST", decision_path, decision), 403)
            self.check(self.client_api.request("POST", revoke_path, {"reason": "Unauthorized"}), 403)
        self.login(self.admin)
        approved = self.check(self.client_api.request("POST", decision_path, decision), 200)
        self.assertEqual(approved["booking_status"], "CONFIRMED")
        revoked = self.check(
            self.client_api.request("POST", revoke_path, {"reason": "Verified reader failure"}), 200
        )
        self.assertIsNotNone(revoked["revoked_at"])

    def test_calendar_exposes_private_safe_takeover_offer_and_rechecks_claim(self):
        source = self.raw(owner=self.second, status="CANCELLED", cancel_reason="NO_SHOW")
        path = f"/api/calendar?resource_id={self.room.id}&start_at={int(source.start_at.timestamp())}&end_at={int(source.end_at.timestamp())}"
        self.login()
        with patch("booking.clock.now", return_value=NOW.replace(hour=10, minute=16)):
            response = self.client_api.request("GET", path)
            data = self.check(response, 200)
            offer = data["takeover_offers"][0]
            self.assertEqual(
                offer,
                {
                    "takeover_of": source.id,
                    "start_at": int(NOW.replace(hour=10, minute=30).timestamp()),
                    "end_at": int(source.end_at.timestamp()),
                    "requires_special": False,
                },
            )
            for private in ("Private second", "second@example.test", "Private booking reason"):
                self.assertNotIn(private, response.content.decode())
            source_owner = APIClient()
            self.check(source_owner.login(self.second), 200)
            self.assertEqual(self.check(source_owner.request("GET", path), 200)["takeover_offers"], [])
            data = self.check(
                self.client_api.request(
                    "POST",
                    "/api/bookings",
                    {
                        "resource_id": self.room.id,
                        "start_at": offer["start_at"],
                        "end_at": offer["end_at"],
                        "takeover_of": source.id,
                        "booking_reason": "Use released time",
                    },
                ),
                201,
            )
            self.assertFalse(data["quota_charged"])
            self.assertEqual(self.check(self.client_api.request("GET", path), 200)["takeover_offers"], [])

    def test_huge_json_identifier_does_not_overflow_database_driver(self):
        self.login()
        self.check(self.client_api.request("POST", "/api/bookings", self.payload(resource_id=10**200)), 422)
        self.assertFalse(Booking.objects.exists())

    def test_admin_dashboard_counts_users_resources_and_unused_resources(self):
        self.login(self.admin)
        self.raw(start=NOW.replace(hour=10) - timedelta(days=1), status="COMPLETED")
        data = self.check(self.client_api.request("GET", "/api/analytics"), 200)
        self.assertEqual(data["summary"]["total_users"], User.objects.count())
        self.assertEqual(data["summary"]["total_resources"], Resource.objects.count())
        self.assertEqual(data["summary"]["total_bookings"], 1)
        by_resource = {row["resource_id"]: row["booking_count"] for row in data["by_resource"]}
        self.assertEqual(by_resource[self.room.id], 1)
        self.assertEqual(by_resource[self.room2.id], 0)
