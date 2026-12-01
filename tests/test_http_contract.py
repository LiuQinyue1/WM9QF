"""Django HTTP 合同测试；使用真实路由、中间件和数据库会话，无需监听端口。

每项测试使用从合成演示库复制的独立临时库；不修改项目演示库或用户数据库。
保留原有业务合同断言，补充 Django 会话、CSRF 与输入边界回归验证。
"""

from contextlib import closing, contextmanager
from datetime import datetime
from http.cookies import SimpleCookie
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from django.core.cache import cache
from django.contrib.sessions.models import Session
from django.db import OperationalError
from django.test import Client as DjangoClient, TestCase, override_settings

from booking_api.runtime import CampusRuntime, override_runtime
from campus_booking.errors import AppError


def epoch(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


class MutableClock:
    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value


class Response:
    def __init__(self, status, headers, body):
        self.status = int(status.split()[0])
        self.headers = headers
        self.body = body
        self.json = json.loads(body) if body and dict(headers).get("Content-Type", "").startswith("application/json") else None

    @property
    def data(self):
        return self.json["data"]


class Client:
    def __init__(self, app):
        self.app = app
        self.native = DjangoClient(enforce_csrf_checks=True, HTTP_HOST="localhost:8000")
        self.cookie = ""
        self.csrf = None

    def request(self, method, path, data=None, csrf=True, headers=None, content_type="application/json"):
        body = data if isinstance(data, bytes) else b"" if data is None else json.dumps(data).encode("utf-8")
        environ = {"SERVER_NAME": "localhost", "SERVER_PORT": "8000"}
        if self.cookie:
            self.native.cookies.load(self.cookie)
        if csrf and self.csrf:
            environ["HTTP_X_CSRF_TOKEN"] = self.csrf
        for key, value in (headers or {}).items():
            environ["HTTP_" + key.upper().replace("-", "_")] = value
        with override_runtime(self.app):
            result = self.native.generic(method, path, body, content_type=content_type, **environ)
        payload = b"".join(result.streaming_content) if result.streaming else result.content
        response_headers = list(result.headers.items())
        response_headers.extend(("Set-Cookie", item.OutputString()) for item in result.cookies.values())
        result.close()
        response = Response(str(result.status_code), response_headers, payload)
        for name, value in response_headers:
            if name.lower() == "set-cookie":
                parsed = SimpleCookie()
                parsed.load(value)
                if "campus_session" in parsed:
                    self.cookie = "campus_session=" + parsed["campus_session"].value
        if response.json and "data" in response.json and isinstance(response.data, dict):
            if "csrf_token" in response.data:
                self.csrf = response.data["csrf_token"]
        return response

    def login(self, account):
        return self.request("POST", "/api/auth/login", {"identifier": account["identifier"], "password": account["password"]})


class HTTPContractTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.base_time = epoch("2030-01-30T08:00:00Z")
        cls.seed_folder = tempfile.TemporaryDirectory(prefix="campusbooking_seed_")
        cls.seed_path = Path(cls.seed_folder.name) / "seed.sqlite"
        app = CampusRuntime(cls.seed_path, demo=True, clock=MutableClock(cls.base_time))
        result = Client(app).request("GET", "/api/public-config")
        if result.status != 200:
            raise AssertionError(result.body)
        accounts = result.data["demo_accounts"]
        cls.admin_account = next(a for a in accounts if a["is_admin"])
        cls.student_account = next(a for a in accounts if a["role_code"] == "STUDENT" and not a["is_admin"])
        cls.teacher_account = next(a for a in accounts if a["role_code"] == "TEACHER" and not a["is_admin"])

    @classmethod
    def tearDownClass(cls):
        cls.seed_folder.cleanup()
        super().tearDownClass()

    def setUp(self):
        cache.clear()
        self.folder = tempfile.TemporaryDirectory(prefix="campusbooking_http_")
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "test.sqlite"
        with closing(sqlite3.connect(self.seed_path)) as source, closing(sqlite3.connect(self.path)) as target:
            source.backup(target)
        self.clock = MutableClock(self.base_time)
        self.app = CampusRuntime(self.path, demo=True, clock=self.clock)
        self.client = Client(self.app)
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.addCleanup(self.db.close)
        self.admin = self.user_id(self.admin_account["identifier"])
        self.student = self.user_id(self.student_account["identifier"])
        self.teacher = self.user_id(self.teacher_account["identifier"])
        self.programme = self.insert("programme_info", programme_code="TEST_PROGRAMME", programme_name="Contract programme")
        self.department = self.insert("resource_department_info", department_code="TEST_DEPARTMENT", resource_department_name="Contract department")
        self.other_department = self.insert("resource_department_info", department_code="TEST_OTHER_DEPARTMENT", resource_department_name="Other contract department")
        self.insert("department_manager", user_id=self.teacher, resource_department_id=self.department)
        student_row = self.db.execute("SELECT password_hash,role_id FROM user_info WHERE user_id=?", (self.student,)).fetchone()
        self.other = self.insert("user_info", school_id="TEST_OTHER_STUDENT", user_name="Private student name",
                                 email_address="other.student@example.invalid", password_hash=student_row[0],
                                 role_id=student_row[1], programme_id=self.programme)
        self.other_account = {"identifier": "other.student@example.invalid", "password": self.student_account["password"]}
        self.types = dict(self.db.execute("SELECT type_code,resource_type_id FROM resource_type_info"))
        self.room = self.resource("TEST_LAB", "COMPUTER_LAB")
        self.seat = self.resource("TEST_SEAT_1", "COMPUTER_SEAT", parent=self.room)
        self.seat2 = self.resource("TEST_SEAT_2", "COMPUTER_SEAT", parent=self.room)
        self.equipment = self.resource("TEST_EQUIPMENT", "EQUIPMENT")
        self.other_resource = self.resource("TEST_OTHER_EQUIPMENT", "EQUIPMENT", department=self.other_department)
        self.course = self.insert("course_info", course_code="TEST_COURSE", course_name="Contract teaching course")
        self.start = epoch("2030-01-30T10:00:00Z")
        self.end = self.start + 3600

    def user_id(self, identifier):
        return self.db.execute("SELECT user_id FROM user_info WHERE email_address=? OR school_id=?", (identifier, identifier)).fetchone()[0]

    def insert(self, table, **values):
        columns = ",".join(values)
        marks = ",".join("?" for _ in values)
        return self.db.execute(f"INSERT INTO {table}({columns}) VALUES({marks})", tuple(values.values())).lastrowid

    def resource(self, code, kind, parent=None, department=None):
        return self.insert("resource_info", resource_code=code, resource_name=code,
                           resource_type_id=self.types[kind], resource_department_id=department or self.department,
                           parent_resource_id=parent)

    def login(self, account=None):
        response = self.client.login(account or self.student_account)
        self.assertEqual(response.status, 200, response.body)
        return response

    def expect(self, response, status):
        self.assertEqual(response.status, status, response.body)
        return response.data if status < 400 else response.json["error"]

    def booking_data(self, resource=None, start=None, end=None, reason="Contract booking"):
        return dict(resource_id=self.seat if resource is None else resource,
                    start_at=self.start if start is None else start,
                    end_at=self.end if end is None else end, booking_reason=reason)

    def raw_booking(self, user=None, resource=None, start=None, end=None, reason="Private reason"):
        data = self.booking_data(resource, start, end, reason)
        data["user_id"] = self.other if user is None else user
        return self.insert("booking_resource_info", **data)

    def test_health_and_public_demo_configuration(self):
        self.assertTrue(self.expect(self.client.request("GET", "/api/health"), 200)["demo_mode"])
        config = self.expect(self.client.request("GET", "/api/public-config"), 200)
        self.assertTrue(config["demo_mode"])
        self.assertTrue(config["demo_accounts"])

    def test_non_demo_configuration_never_publishes_credentials(self):
        app = CampusRuntime(Path(self.folder.name) / "clean.sqlite", demo=False, clock=self.clock)
        data = self.expect(Client(app).request("GET", "/api/public-config"), 200)
        self.assertFalse(data["demo_mode"])
        self.assertFalse(data.get("demo_accounts"))

    def test_existing_sql_database_initializes_extensions_idempotently(self):
        path = Path(self.folder.name) / "original.sqlite"
        schema = Path(__file__).resolve().parents[1] / "SQL" / "01_schema_sqlite.sql"
        with closing(sqlite3.connect(path, isolation_level=None)) as connection:
            connection.executescript(schema.read_text(encoding="utf-8-sig"))
        for _ in range(2):
            app = CampusRuntime(path, demo=False, clock=self.clock)
            config = self.expect(Client(app).request("GET", "/api/public-config"), 200)
            self.assertFalse(config["demo_mode"])
            self.assertFalse(config.get("demo_accounts"))
        with closing(sqlite3.connect(path, isolation_level=None)) as connection:
            tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
            original = {"role_info", "programme_info", "user_info", "resource_department_info", "department_manager",
                        "resource_type_info", "resource_info", "course_info", "course_session", "booking_resource_info"}
            self.assertTrue(original <= tables)
            self.assertEqual(connection.execute("SELECT count(*) FROM user_info").fetchone()[0], 0)
            self.assertEqual({r[0] for r in connection.execute("SELECT name FROM sqlite_schema WHERE type='view'")},
                             {"current_bookings", "booking_history"})

    def test_demo_request_does_not_seed_nonempty_user_database(self):
        path = Path(self.folder.name) / "real-user.sqlite"
        schema = Path(__file__).resolve().parents[1] / "SQL" / "01_schema_sqlite.sql"
        with closing(sqlite3.connect(path, isolation_level=None)) as connection:
            connection.executescript(schema.read_text(encoding="utf-8-sig"))
            programme = connection.execute("INSERT INTO programme_info(programme_code,programme_name) VALUES('EXISTING','Existing')").lastrowid
            role = connection.execute("SELECT role_id FROM role_info WHERE role_code='STUDENT'").fetchone()[0]
            connection.execute("INSERT INTO user_info(school_id,user_name,email_address,password_hash,role_id,programme_id) VALUES(?,?,?,?,?,?)",
                               ("EXISTING_USER", "Existing user", "existing@example.invalid", "not-a-login-hash", role, programme))
        app = CampusRuntime(path, demo=True, clock=self.clock)
        config = self.expect(Client(app).request("GET", "/api/public-config"), 200)
        self.assertFalse(config["demo_mode"])
        self.assertFalse(config.get("demo_accounts"))
        with closing(sqlite3.connect(path, isolation_level=None)) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM user_info").fetchone()[0], 1)

    def test_reinitialization_preserves_existing_rows_indexes_and_triggers(self):
        bid = self.raw_booking(reason="Existing data must survive migration")
        before_user = self.db.execute("SELECT * FROM user_info ORDER BY user_id").fetchall()
        before_booking = self.db.execute("SELECT * FROM booking_resource_info WHERE booking_id=?", (bid,)).fetchone()
        before_schema = self.db.execute(
            "SELECT type,name,sql FROM sqlite_schema WHERE type IN ('index','trigger','view') ORDER BY type,name"
        ).fetchall()
        restarted = CampusRuntime(self.path, demo=False, clock=self.clock)
        self.addCleanup(restarted.close)
        self.assertEqual(self.db.execute("SELECT * FROM user_info ORDER BY user_id").fetchall(), before_user)
        self.assertEqual(self.db.execute("SELECT * FROM booking_resource_info WHERE booking_id=?", (bid,)).fetchone(), before_booking)
        self.assertEqual(self.db.execute(
            "SELECT type,name,sql FROM sqlite_schema WHERE type IN ('index','trigger','view') ORDER BY type,name"
        ).fetchall(), before_schema)
        self.assertFalse(self.expect(Client(restarted).request("GET", "/api/public-config"), 200)["demo_mode"])

    def test_anonymous_resources_require_authentication(self):
        self.expect(self.client.request("GET", "/api/resources"), 401)

    def test_login_cookie_me_and_no_password_hash_leak(self):
        response = self.login()
        cookie = next(v for k, v in response.headers if k.lower() == "set-cookie")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertIn("Path=/", cookie)
        self.assertTrue(response.data["csrf_token"])
        me = self.expect(self.client.request("GET", "/api/auth/me"), 200)
        self.assertEqual(me["user"]["user_id"], self.student)
        self.assertNotIn("password_hash", json.dumps(me))

    def test_wrong_password_rejected(self):
        self.expect(self.client.request("POST", "/api/auth/login", {"identifier": self.student_account["identifier"], "password": "incorrect"}), 401)

    def test_logout_requires_csrf_and_invalidates_session(self):
        self.login()
        self.expect(self.client.request("POST", "/api/auth/logout", {}, csrf=False), 403)
        self.expect(self.client.request("POST", "/api/auth/logout", {}), 200)
        self.expect(self.client.request("GET", "/api/auth/me"), 401)

    def test_missing_or_wrong_csrf_rejected(self):
        self.login()
        self.expect(self.client.request("POST", "/api/bookings", self.booking_data(), csrf=False), 403)
        self.expect(self.client.request("POST", "/api/bookings", self.booking_data(), headers={"X-CSRF-Token": "wrong"}), 403)
        self.expect(self.client.request("POST", "/api/bookings", self.booking_data(), headers={"X-CSRF-Token": "无效令牌"}), 403)

    def test_cross_origin_login_and_write_rejected(self):
        self.expect(self.client.request("POST", "/api/auth/login", self.student_account,
                                        headers={"Origin": "https://attacker.invalid"}), 403)
        self.login()
        self.expect(self.client.request("POST", "/api/bookings", self.booking_data(),
                                        headers={"Origin": "https://attacker.invalid"}), 403)

    def test_session_expires_after_eight_hours(self):
        self.login()
        self.clock.value += 8 * 3600 + 1
        self.expect(self.client.request("GET", "/api/auth/me"), 401)

    def test_django_session_survives_recreated_runtime_and_client(self):
        self.login()
        cookie = SimpleCookie(self.client.cookie)["campus_session"].value
        self.assertTrue(Session.objects.filter(session_key=cookie).exists())
        restarted = CampusRuntime(self.path, demo=False, clock=self.clock)
        self.addCleanup(restarted.close)
        other_client = Client(restarted)
        other_client.cookie = self.client.cookie
        me = self.expect(other_client.request("GET", "/api/auth/me"), 200)
        self.assertEqual(me["user"]["user_id"], self.student)
        self.expect(other_client.request("POST", "/api/bookings", self.booking_data()), 201)

    def test_login_rotates_session_and_invalidates_old_cookie(self):
        self.login()
        old_cookie, old_csrf = self.client.cookie, self.client.csrf
        self.login()
        self.assertNotEqual(self.client.cookie, old_cookie)
        self.assertNotEqual(self.client.csrf, old_csrf)
        obsolete = Client(self.app)
        obsolete.cookie = old_cookie
        self.expect(obsolete.request("GET", "/api/auth/me"), 401)
        self.expect(self.client.request("POST", "/api/bookings", self.booking_data(),
                                        headers={"X-CSRF-Token": old_csrf}), 403)

    def test_password_reset_revokes_all_existing_sessions(self):
        self.login()
        second = Client(self.app)
        self.expect(second.login(self.student_account), 200)
        administrator = Client(self.app)
        self.expect(administrator.login(self.admin_account), 200)
        new_password = "ReplacementPassword!2030"
        self.expect(administrator.request("PATCH", f"/api/users/{self.student}", {"password": new_password}), 200)
        self.expect(self.client.request("GET", "/api/auth/me"), 401)
        self.expect(second.request("POST", "/api/bookings", self.booking_data()), 401)
        self.expect(self.client.login(self.student_account), 401)
        self.expect(self.client.login(dict(self.student_account, password=new_password)), 200)

    def test_disabled_account_loses_existing_session(self):
        self.login()
        self.db.execute("UPDATE user_info SET is_active=0 WHERE user_id=?", (self.student,))
        self.expect(self.client.request("GET", "/api/auth/me"), 401)

    def test_existing_session_rechecks_changed_administrator_privilege(self):
        self.login(self.admin_account)
        self.db.execute("UPDATE user_info SET is_admin=0 WHERE user_id=?", (self.admin,))
        self.expect(self.client.request("GET", "/api/users"), 403)

    def test_session_does_not_cross_business_databases(self):
        self.login()
        alternate_path = Path(self.folder.name) / "alternate.sqlite"
        with closing(sqlite3.connect(self.path)) as source, closing(sqlite3.connect(alternate_path)) as target:
            source.backup(target)
        alternate = CampusRuntime(alternate_path, clock=self.clock)
        self.addCleanup(alternate.close)
        other = Client(alternate)
        other.cookie = self.client.cookie
        self.expect(other.request("GET", "/api/auth/me"), 401)

    def test_tampered_session_fingerprint_cannot_authenticate(self):
        self.login()
        session = self.client.native.session
        session["campus_password_fingerprint"] = "forged"
        session.save()
        self.expect(self.client.request("GET", "/api/auth/me"), 401)

    def test_login_rate_limit_and_expiry(self):
        data = dict(identifier=self.student_account["identifier"], password="incorrect")
        for _ in range(8):
            self.expect(self.client.request("POST", "/api/auth/login", data), 401)
        result = self.expect(self.client.request("POST", "/api/auth/login", data), 429)
        self.assertEqual(result["code"], "LOGIN_RATE_LIMIT")
        self.clock.value += 301
        self.login()

    def test_login_rejects_form_json_constants_and_oversized_body(self):
        for body, content_type, status in (
            (b"identifier=x&password=y", "application/x-www-form-urlencoded", 415),
            (b"{broken", "application/json", 400),
            (b'{"identifier":NaN}', "application/json", 400),
            (b"[]", "application/json", 422),
            (b"x" * (64 * 1024 + 1), "application/json", 413),
        ):
            with self.subTest(content_type=content_type, status=status):
                self.expect(self.client.request("POST", "/api/auth/login", body, content_type=content_type), status)

    def test_fetch_metadata_and_host_are_enforced(self):
        self.expect(self.client.request("POST", "/api/auth/login", self.student_account,
                                        headers={"Sec-Fetch-Site": "cross-site"}), 403)
        self.expect(self.client.request("GET", "/api/health", headers={"Host": "attacker.invalid"}), 403)

    def test_duplicate_query_parameters_rejected(self):
        self.login()
        self.expect(self.client.request("GET", "/api/resources?q=one&q=two"), 422)

    def test_unknown_routes_and_unsupported_methods_use_json_errors(self):
        self.login()
        self.expect(self.client.request("GET", "/api/does-not-exist"), 404)
        self.expect(self.client.request("PUT", "/api/resources", {}), 405)
        self.expect(self.client.request("GET", f"/api/bookings/{self.seat}/check-in"), 405)

    def test_security_headers_apply_to_errors_and_success(self):
        for response in (self.client.request("GET", "/api/health"), self.client.request("GET", "/api/resources")):
            headers = dict(response.headers)
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(headers["X-Frame-Options"], "DENY")
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])

    def test_session_database_failure_returns_private_json_error(self):
        with patch("django.contrib.sessions.backends.db.SessionStore.save", side_effect=OperationalError("private database path")):
            response = self.client.login(self.student_account)
        self.assertEqual(self.expect(response, 503)["code"], "DATABASE_BUSY")
        self.assertNotIn(b"private database path", response.body)

    def test_catalog_and_resource_types(self):
        self.login()
        catalog = self.expect(self.client.request("GET", "/api/catalog"), 200)
        for key in ("roles", "programmes", "departments", "resource_types", "courses", "settings"):
            self.assertIn(key, catalog)
        resources = self.expect(self.client.request("GET", "/api/resources?q=TEST_"), 200)
        self.assertTrue(resources)
        self.assertTrue(all("booking_hint" in row and "can_manage" in row for row in resources))

    def test_booking_create_read_update_delete(self):
        self.login()
        created = self.expect(self.client.request("POST", "/api/bookings", self.booking_data()), 201)
        bid = created["booking_id"]
        self.assertEqual(created["user_id"], self.student)
        listing = self.expect(self.client.request("GET", "/api/bookings?history=0&scope=mine"), 200)
        self.assertIn(bid, {row["booking_id"] for row in listing})
        updated = self.expect(self.client.request("PATCH", f"/api/bookings/{bid}", self.booking_data(reason="Revised reason")), 200)
        self.assertEqual(updated["booking_reason"], "Revised reason")
        self.expect(self.client.request("DELETE", f"/api/bookings/{bid}"), 200)
        self.assertIsNone(self.db.execute("SELECT 1 FROM booking_resource_info WHERE booking_id=?", (bid,)).fetchone())

    def test_non_owner_calendar_is_masked_and_mutation_forbidden(self):
        bid = self.raw_booking(reason="Secret group project")
        self.login()
        data = self.expect(self.client.request("GET", f"/api/calendar?resource_id={self.seat}&start_at={self.start}&end_at={self.end}"), 200)
        masked = next(event for event in data["events"] if event["id"] == f"booking-{bid}")
        self.assertEqual(masked["title"], "Reserved")
        self.assertIsNone(masked["booking_id"])
        self.assertFalse(masked["owned"])
        self.assertFalse(masked["editable"])
        self.assertNotIn("booking", masked)
        for secret in ("Private student name", "Secret group project", '"user_id"'):
            self.assertNotIn(secret, json.dumps(masked))
        self.expect(self.client.request("PATCH", f"/api/bookings/{bid}", self.booking_data(reason="hacked")), 403)
        self.expect(self.client.request("DELETE", f"/api/bookings/{bid}"), 403)
        self.expect(self.client.request("POST", f"/api/bookings/{bid}/cancel", {}), 403)

    def test_admin_can_view_all_history_student_cannot(self):
        bid = self.raw_booking()
        self.db.execute("UPDATE booking_resource_info SET booking_status='CANCELLED' WHERE booking_id=?", (bid,))
        self.login()
        self.expect(self.client.request("GET", "/api/bookings?history=1&scope=all"), 403)
        self.login(self.admin_account)
        history = self.expect(self.client.request("GET", "/api/bookings?history=1&scope=all"), 200)
        self.assertIn(bid, {b["booking_id"] for b in history})

    def test_student_user_administration_forbidden(self):
        self.login()
        self.expect(self.client.request("GET", "/api/users"), 403)
        self.expect(self.client.request("POST", "/api/users", {}), 403)

    def test_admin_user_crud_and_password_hash_privacy(self):
        self.login(self.admin_account)
        role = self.db.execute("SELECT role_id FROM role_info WHERE role_code='STUDENT'").fetchone()[0]
        data = dict(school_id="NEW_CONTRACT_USER", user_name="New contract user", email_address="new@example.invalid",
                    password="StrongContract!2030", role_id=role, programme_id=self.programme, is_admin=False)
        user = self.expect(self.client.request("POST", "/api/users", data), 201)
        self.assertNotIn("password_hash", json.dumps(user))
        uid = user["user_id"]
        updated = self.expect(self.client.request("PATCH", f"/api/users/{uid}", {"user_name": "Changed name"}), 200)
        self.assertEqual(updated["user_name"], "Changed name")
        self.expect(self.client.request("DELETE", f"/api/users/{uid}"), 200)
        self.assertIsNone(self.db.execute("SELECT 1 FROM user_info WHERE user_id=?", (uid,)).fetchone())

    def test_client_supplied_password_hash_rejected(self):
        self.login(self.admin_account)
        self.expect(self.client.request("PATCH", f"/api/users/{self.other}", {"password_hash": "attacker-chosen"}), 422)

    def test_admin_cannot_deactivate_or_delete_self(self):
        self.login(self.admin_account)
        self.expect(self.client.request("PATCH", f"/api/users/{self.admin}", {"is_active": False}), 409)
        self.expect(self.client.request("DELETE", f"/api/users/{self.admin}"), 409)

    def test_last_active_administrator_cannot_be_demoted(self):
        self.db.execute("UPDATE user_info SET is_admin=0 WHERE user_id<>?", (self.admin,))
        self.login(self.admin_account)
        self.expect(self.client.request("PATCH", f"/api/users/{self.admin}", {"is_admin": False}), 409)

    def test_department_manager_scope_checks_old_and_new_department(self):
        self.login(self.teacher_account)
        payload = dict(resource_code="MANAGER_NEW", resource_name="Manager new resource", resource_type_id=self.types["EQUIPMENT"],
                       resource_department_id=self.department)
        created = self.expect(self.client.request("POST", "/api/resources", payload), 201)
        self.expect(self.client.request("PATCH", f"/api/resources/{created['resource_id']}", {"resource_department_id": self.other_department}), 403)
        self.expect(self.client.request("PATCH", f"/api/resources/{self.other_resource}", {"resource_department_id": self.department}), 403)
        payload.update(resource_code="MANAGER_FORBIDDEN", resource_department_id=self.other_department)
        self.expect(self.client.request("POST", "/api/resources", payload), 403)
        self.expect(self.client.request("DELETE", f"/api/resources/{created['resource_id']}"), 200)

    def test_manager_course_scope_and_student_forbidden(self):
        payload = dict(course_id=self.course, resource_id=self.room, start_at=self.start, end_at=self.end)
        self.login()
        self.expect(self.client.request("POST", "/api/course-sessions", payload), 403)
        self.login(self.teacher_account)
        created = self.expect(self.client.request("POST", "/api/course-sessions", payload), 201)
        self.expect(self.client.request("PATCH", f"/api/course-sessions/{created['course_session_id']}", {"resource_id": self.other_resource}), 403)
        self.expect(self.client.request("DELETE", f"/api/course-sessions/{created['course_session_id']}"), 200)

    def test_room_seat_conflict_and_siblings_allowed(self):
        self.login()
        first = self.expect(self.client.request("POST", "/api/bookings", self.booking_data()), 201)
        self.expect(self.client.request("POST", "/api/bookings", self.booking_data(self.room)), 409)
        second = self.expect(self.client.request("POST", "/api/bookings", self.booking_data(self.seat2)), 201)
        self.expect(self.client.request("POST", f"/api/bookings/{first['booking_id']}/cancel", {}), 200)
        self.expect(self.client.request("POST", f"/api/bookings/{second['booking_id']}/cancel", {}), 200)
        self.expect(self.client.request("POST", "/api/bookings", self.booking_data(self.room)), 201)
        self.expect(self.client.request("POST", "/api/bookings", self.booking_data()), 409)

    def test_course_booking_conflicts_both_directions(self):
        self.login()
        bid = self.expect(self.client.request("POST", "/api/bookings", self.booking_data()), 201)["booking_id"]
        self.login(self.admin_account)
        lesson = dict(course_id=self.course, resource_id=self.room, start_at=self.start, end_at=self.end)
        self.expect(self.client.request("POST", "/api/course-sessions", lesson), 409)
        self.expect(self.client.request("POST", f"/api/bookings/{bid}/cancel", {}), 200)
        self.expect(self.client.request("POST", "/api/course-sessions", lesson), 201)
        self.login()
        self.expect(self.client.request("POST", "/api/bookings", self.booking_data()), 409)

    def test_slot_alignment_and_past_booking_validation(self):
        self.login()
        self.expect(self.client.request("POST", "/api/bookings", self.booking_data(start=self.start + 60)), 422)
        self.expect(self.client.request("POST", "/api/bookings", self.booking_data(start=self.base_time - 900, end=self.base_time + 900)), 422)

    def test_oversized_resource_id_is_client_error_not_server_error(self):
        self.login()
        huge = 2 ** 100
        response = self.client.request("GET", f"/api/calendar?resource_id={huge}&start_at={self.start}&end_at={self.end}")
        self.assertTrue(400 <= response.status < 500, response.body)
        response = self.client.request("POST", "/api/bookings", self.booking_data(resource=huge))
        self.assertTrue(400 <= response.status < 500, response.body)
        response = self.client.request("PATCH", "/api/bookings/" + "9" * 5000, self.booking_data())
        self.assertTrue(400 <= response.status < 500, response.body)

    def test_checkin_window_and_checkout(self):
        self.login()
        bid = self.expect(self.client.request("POST", "/api/bookings", self.booking_data()), 201)["booking_id"]
        self.expect(self.client.request("POST", f"/api/bookings/{bid}/check-in", {}), 409)
        self.clock.value = self.start - 900
        checked = self.expect(self.client.request("POST", f"/api/bookings/{bid}/check-in", {}), 200)
        self.assertEqual(checked["checkin_at"], self.clock.value)
        calendar = self.expect(self.client.request("GET", f"/api/calendar?resource_id={self.seat}&start_at={self.start}&end_at={self.end}"), 200)
        event = next(e for e in calendar["events"] if e["id"] == f"booking-{bid}")
        self.assertEqual(event["colour"], "occupied", "Early check-in must already show occupied green")
        self.clock.value += 600
        done = self.expect(self.client.request("POST", f"/api/bookings/{bid}/check-out", {}), 200)
        self.assertEqual(done["booking_status"], "COMPLETED")
        self.assertEqual(done["checkout_at"], self.clock.value)
        calendar = self.expect(self.client.request("GET", f"/api/calendar?resource_id={self.seat}&start_at={self.start}&end_at={self.end}"), 200)
        self.assertNotIn(f"booking-{bid}", {e["id"] for e in calendar["events"]})
        history = self.expect(self.client.request("GET", "/api/bookings?history=1&scope=mine"), 200)
        self.assertIn(bid, {row["booking_id"] for row in history})

    def test_checkin_deadline_is_exclusive_and_auto_no_show(self):
        self.login()
        bid = self.expect(self.client.request("POST", "/api/bookings", self.booking_data()), 201)["booking_id"]
        self.clock.value = self.start + 900
        self.expect(self.client.request("POST", f"/api/bookings/{bid}/check-in", {}), 409)
        history = self.expect(self.client.request("GET", "/api/bookings?history=1&scope=mine"), 200)
        self.assertEqual(next(b for b in history if b["booking_id"] == bid)["booking_status"], "NO_SHOW")

    def test_deadline_crossed_after_sweep_prevents_cancel_or_delete_evading_no_show(self):
        service = self.app.service
        actor = service.get_user(self.student)
        deadline = self.start + 900
        original_transaction = service.db.transaction
        for action, resource, expected_code in (
            ("cancel", self.seat, "INVALID_BOOKING_TRANSITION"),
            ("delete", self.seat2, "BOOKING_DELETE_FORBIDDEN"),
        ):
            with self.subTest(action=action):
                bid = self.raw_booking(user=self.student, resource=resource)
                self.clock.value = deadline - 1
                transaction_count = 0

                @contextmanager
                def transaction_crossing_deadline():
                    nonlocal transaction_count
                    transaction_count += 1
                    with original_transaction() as connection:
                        # The first transaction sweeps at deadline-1. The actual
                        # mutation acquires its write lock at the deadline.
                        if transaction_count == 2:
                            self.clock.value = deadline
                        yield connection

                with patch.object(service.db, "transaction", transaction_crossing_deadline):
                    with self.assertRaises(AppError) as raised:
                        if action == "cancel":
                            service.booking_action(actor, bid, "cancel")
                        else:
                            service.delete_booking(actor, bid)
                self.assertEqual(transaction_count, 2)
                self.assertEqual(raised.exception.status, 409)
                self.assertEqual(raised.exception.code, expected_code)
                preserved = self.db.execute(
                    "SELECT booking_status FROM booking_resource_info WHERE booking_id=?", (bid,)
                ).fetchone()
                self.assertIsNotNone(preserved, "A deadline race must not erase the reservation")
                self.assertNotEqual(preserved[0], "CANCELLED")
                history = service.bookings(actor, {"history": "1", "scope": "mine"})
                self.assertEqual(next(b for b in history if b["booking_id"] == bid)["booking_status"], "NO_SHOW")
                self.assertEqual(self.db.execute(
                    "SELECT booking_status FROM booking_resource_info WHERE booking_id=?", (bid,)
                ).fetchone()[0], "NO_SHOW")

    def test_early_checkin_waits_for_current_booked_reservation(self):
        self.login()
        previous = self.expect(self.client.request("POST", "/api/bookings",
                                                    self.booking_data(start=self.start - 900, end=self.start)), 201)
        following = self.expect(self.client.request("POST", "/api/bookings", self.booking_data()), 201)
        self.clock.value = self.start - 900
        blocked = self.expect(self.client.request("POST", f"/api/bookings/{following['booking_id']}/check-in", {}), 409)
        self.assertEqual(blocked["code"], "RESOURCE_IN_USE")
        self.expect(self.client.request("POST", f"/api/bookings/{previous['booking_id']}/cancel", {}), 200)
        checked = self.expect(self.client.request("POST", f"/api/bookings/{following['booking_id']}/check-in", {}), 200)
        self.assertEqual(checked["booking_status"], "CHECKED_IN")

    def test_overrun_checkin_blocks_next_until_actual_checkout(self):
        self.login()
        previous = self.expect(self.client.request("POST", "/api/bookings",
                                                    self.booking_data(start=self.start - 3600, end=self.start)), 201)
        following = self.expect(self.client.request("POST", "/api/bookings", self.booking_data()), 201)
        self.clock.value = self.start - 3600
        self.expect(self.client.request("POST", f"/api/bookings/{previous['booking_id']}/check-in", {}), 200)
        self.clock.value = self.start + 60
        blocked = self.expect(self.client.request("POST", f"/api/bookings/{following['booking_id']}/check-in", {}), 409)
        self.assertEqual(blocked["code"], "RESOURCE_IN_USE")
        self.expect(self.client.request("POST", f"/api/bookings/{previous['booking_id']}/check-out", {}), 200)
        self.expect(self.client.request("POST", f"/api/bookings/{following['booking_id']}/check-in", {}), 200)

    def test_current_teaching_blocks_early_checkin_until_session_ends(self):
        self.login(self.admin_account)
        self.expect(self.client.request("POST", "/api/course-sessions", dict(course_id=self.course, resource_id=self.room,
                                                                             start_at=self.start-3600, end_at=self.start)), 201)
        self.login()
        bid = self.expect(self.client.request("POST", "/api/bookings", self.booking_data()), 201)["booking_id"]
        self.clock.value = self.start - 900
        blocked = self.expect(self.client.request("POST", f"/api/bookings/{bid}/check-in", {}), 409)
        self.assertEqual(blocked["code"], "RESOURCE_IN_USE")
        self.clock.value = self.start
        self.expect(self.client.request("POST", f"/api/bookings/{bid}/check-in", {}), 200)

    def test_occupied_sibling_does_not_block_early_checkin(self):
        self.login()
        previous = self.expect(self.client.request("POST", "/api/bookings",
                                                    self.booking_data(resource=self.seat2, start=self.start-3600, end=self.start)), 201)
        target = self.expect(self.client.request("POST", "/api/bookings", self.booking_data()), 201)
        self.clock.value = self.start - 3600
        self.expect(self.client.request("POST", f"/api/bookings/{previous['booking_id']}/check-in", {}), 200)
        self.clock.value = self.start - 900
        self.expect(self.client.request("POST", f"/api/bookings/{target['booking_id']}/check-in", {}), 200)

    def test_fourth_monthly_no_show_freezes_until_clamped_calendar_month(self):
        self.clock.value = epoch("2030-01-31T12:15:00Z")
        for hour in (9, 10, 11, 12):
            start = epoch(f"2030-01-31T{hour:02d}:00:00Z")
            self.raw_booking(start=start, end=start + 3600)
        self.app.service.refresh_no_shows()
        self.login(self.other_account)
        denied = self.client.request("POST", "/api/bookings", self.booking_data(start=self.clock.value + 900, end=self.clock.value + 4500))
        self.assertEqual(self.expect(denied, 403)["code"], "BOOKING_SUSPENDED")
        self.clock.value = epoch("2030-02-28T12:15:00Z")
        self.login(self.other_account)
        self.expect(self.client.request("POST", "/api/bookings", self.booking_data(start=self.clock.value + 900, end=self.clock.value + 4500)), 201)

    def test_no_show_counts_do_not_mix_calendar_months(self):
        self.clock.value = epoch("2030-02-01T00:15:00Z")
        for iso in ("2030-01-31T20:00:00Z", "2030-01-31T21:00:00Z", "2030-01-31T22:00:00Z", "2030-02-01T00:00:00Z"):
            start = epoch(iso)
            self.raw_booking(start=start, end=start + 3600)
        self.app.service.refresh_no_shows()
        self.login(self.other_account)
        self.expect(self.client.request("POST", "/api/bookings", self.booking_data(start=self.clock.value + 900, end=self.clock.value + 4500)), 201)

    def test_suspension_blocks_reschedule_but_allows_cancel_and_checkout(self):
        self.clock.value = epoch("2030-01-31T12:15:00Z")
        for hour in (9, 10, 11, 12):
            start = epoch(f"2030-01-31T{hour:02d}:00:00Z")
            self.raw_booking(start=start, end=start + 3600)
        future = self.raw_booking(start=self.clock.value + 86400, end=self.clock.value + 90000)
        using = self.raw_booking(resource=self.equipment, start=self.clock.value - 900, end=self.clock.value + 1800)
        self.db.execute("UPDATE booking_resource_info SET booking_status='CHECKED_IN',checkin_at=? WHERE booking_id=?",
                        (self.clock.value - 300, using))
        self.app.service.refresh_no_shows()
        self.login(self.other_account)
        self.expect(self.client.request("PATCH", f"/api/bookings/{future}",
                                        self.booking_data(start=self.clock.value + 172800, end=self.clock.value + 176400)), 403)
        self.expect(self.client.request("POST", f"/api/bookings/{future}/cancel", {}), 200)
        done = self.expect(self.client.request("POST", f"/api/bookings/{using}/check-out", {}), 200)
        self.assertEqual(done["booking_status"], "COMPLETED")

    def test_calendar_room_contains_seats_but_seat_excludes_sibling(self):
        first = self.raw_booking(resource=self.seat)
        second = self.raw_booking(resource=self.seat2)
        self.login(self.admin_account)
        room = self.expect(self.client.request("GET", f"/api/calendar?resource_id={self.room}&start_at={self.start}&end_at={self.end}"), 200)
        self.assertTrue({f"booking-{first}", f"booking-{second}"} <= {e["id"] for e in room["events"]})
        seat = self.expect(self.client.request("GET", f"/api/calendar?resource_id={self.seat}&start_at={self.start}&end_at={self.end}"), 200)
        self.assertIn(f"booking-{first}", {e["id"] for e in seat["events"]})
        self.assertNotIn(f"booking-{second}", {e["id"] for e in seat["events"]})

    def test_static_entry_and_module_load_without_exposing_database_files(self):
        # 使用临时前端夹具，让纯后端替换包也能独立运行测试。
        web_root = Path(self.folder.name) / "web-fixture"
        web_root.mkdir()
        (web_root / "index.html").write_text('<!doctype html><script src="app.js"></script>', encoding="utf-8")
        (web_root / "app.js").write_text("export const ready = true;", encoding="utf-8")
        with override_settings(CAMPUS_WEB_ROOT=web_root):
            response = self.client.request("GET", "/")
            self.assertEqual(response.status, 200, response.body)
            html = response.body.decode("utf-8")
            scripts = re.findall(r'<script[^>]+src=["\x27]([^"\x27]+)["\x27]', html)
            local_scripts = [src for src in scripts if not src.startswith(("http:", "https:"))]
            self.assertTrue(local_scripts, "Entry page must actually reference its frontend module")
            for src in local_scripts:
                asset = self.client.request("GET", "/" + src.lstrip("/"))
                self.assertEqual(asset.status, 200, src)
            self.assertTrue(400 <= self.client.request("GET", "/data/demo.sqlite").status < 500)
            self.assertTrue(400 <= self.client.request("GET", "/../SQL/01_schema_sqlite.sql").status < 500)

    def test_backend_runs_without_a_frontend_directory(self):
        with override_settings(CAMPUS_WEB_ROOT=None):
            self.expect(self.client.request("GET", "/api/health"), 200)
            self.expect(self.client.request("GET", "/"), 404)

    def test_analytics_splits_and_clips_overlapping_hours(self):
        start = epoch("2031-02-01T09:30:00Z")
        end = epoch("2031-02-01T11:15:00Z")
        self.raw_booking(start=start, end=end)
        self.login(self.admin_account)
        result = self.expect(self.client.request("GET", f"/api/analytics?start_at={start+900}&end_at={start+3600}"), 200)
        hours = {int(row["hour"]): row["booked_hours"] for row in result["by_hour"]}
        self.assertAlmostEqual(hours[9], 0.25)
        self.assertAlmostEqual(hours[10], 0.5)
        self.assertAlmostEqual(sum(hours.values()), 0.75)
        # Booking starts before the report window; counts and interval occupancy differ.
        self.assertEqual(result["summary"]["total_bookings"], 0)

    def test_analytics_retains_zero_demand_resources(self):
        self.login(self.admin_account)
        start = epoch("2031-03-01T00:00:00Z")
        data = self.expect(self.client.request("GET", f"/api/analytics?start_at={start}&end_at={start+86400}"), 200)
        row = next(r for r in data["by_resource"] if r["resource_id"] == self.equipment)
        self.assertEqual(row["booking_count"], 0)
        self.assertEqual(row["actual_hours"], 0)

    def test_two_database_connections_cannot_double_book(self):
        first = sqlite3.connect(self.path, isolation_level=None, timeout=0.05)
        second = sqlite3.connect(self.path, isolation_level=None, timeout=0.05)
        try:
            first.execute("PRAGMA foreign_keys=ON")
            second.execute("PRAGMA foreign_keys=ON")
            first.execute("BEGIN IMMEDIATE")
            first.execute("INSERT INTO booking_resource_info(user_id,resource_id,start_at,end_at) VALUES(?,?,?,?)",
                          (self.other, self.seat, self.start, self.end))
            with self.assertRaisesRegex(sqlite3.OperationalError, "database is locked"):
                second.execute("BEGIN IMMEDIATE")
            first.commit()
            second.execute("BEGIN IMMEDIATE")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "BOOKING_CONFLICT"):
                second.execute("INSERT INTO booking_resource_info(user_id,resource_id,start_at,end_at) VALUES(?,?,?,?)",
                               (self.student, self.room, self.start, self.end))
            second.rollback()
        finally:
            first.close()
            second.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
