"""Regression testing for password changes, initial password restrictions, and shared account verification."""

from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings

from booking import accounts, middleware
from booking.errors import AppError
from booking.models import AuditEvent, Programme, User
from tests.helpers import NOW, PASSWORD, APIClient, Fixtures, make_user

NEW_PASSWORD = "FreshRiver!2042"
CHANGE_URL = "/api/auth/change-password"


class PasswordRulesTests(SimpleTestCase):
    def setUp(self):
        self.user = User(username="u5839963", display_name="Alex Example", email="alex@example.test")

    def test_eight_and_thirty_two_codepoints_accepted_without_required_composition(self):
        for password in ("K7!vQ2$r", "Xr7!kQ2$aB9@cD3%eF4&gH5*jK6(mN8)", "山河海风松月星辰", "violet river meadow"):
            with self.subTest(password_length=len(password)):
                self.assertEqual(accounts.validate_new_password(password, self.user), password)

    def test_out_of_range_common_numeric_whitespace_and_account_similar_rejected(self):
        for password in ("Ab3!xy7", "Q" * 33, "password", "92847160", " " * 8, "Alex Example", "u5839963"):
            with self.subTest(password_length=len(password)):
                with self.assertRaises(AppError):
                    accounts.validate_new_password(password, self.user)

    def test_spaces_preserved_and_invalid_unicode_rejected(self):
        password = "  velvet rock  "
        self.assertEqual(accounts.validate_new_password(password, self.user), password)
        for invalid in ("Abc\x00defgh", "Abc\ud800defgh"):
            with self.assertRaises(AppError):
                accounts.validate_new_password(invalid, self.user)

    def test_unchanged_password_rejected_without_saving(self):
        self.user.set_password(NEW_PASSWORD)
        with self.assertRaises(AppError) as error:
            accounts.validate_new_password(NEW_PASSWORD, self.user)
        self.assertEqual(error.exception.code, "PASSWORD_UNCHANGED")


@override_settings(RATE_LIMITS_ENABLED=False, SECURE_SSL_REDIRECT=False)
class AccountRevisionTests(Fixtures, TestCase):
    def setUp(self):
        clock = patch("booking.clock.now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)
        middleware.clear_local_limits()
        self.browser = APIClient()
        self.assertEqual(self.browser.login(self.student).status_code, 200)

    def payload(self, **values):
        return {"current_password": PASSWORD, "new_password": NEW_PASSWORD,
                "confirm_password": NEW_PASSWORD, **values}

    def test_university_username_and_email_login(self):
        user = make_user("u5839963", department=self.chem)
        browser = APIClient()
        browser.request("GET", "/api/auth/csrf")
        for identifier in ("u5839963", "U5839963", user.email.upper()):
            response = browser.request("POST", "/api/auth/login", {"identifier": identifier, "password": PASSWORD})
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(response.json()["data"]["user"]["school_id"], "u5839963")

    def test_change_revokes_current_and_other_sessions_and_old_password(self):
        other_browser = APIClient()
        self.assertEqual(other_browser.login(self.student).status_code, 200)
        old_version = self.student.version
        response = self.browser.request("POST", CHANGE_URL, self.payload())
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"], {"password_changed": True, "reauthenticate": True})
        self.student.refresh_from_db()
        self.assertTrue(self.student.check_password(NEW_PASSWORD))
        self.assertFalse(self.student.check_password(PASSWORD))
        self.assertEqual(self.student.version, old_version + 1)
        self.assertFalse(self.student.must_change_password)
        self.assertEqual(self.browser.request("GET", "/api/auth/me").status_code, 401)
        self.assertEqual(other_browser.request("GET", "/api/auth/me").status_code, 401)
        self.assertEqual(APIClient().login(self.student, PASSWORD).status_code, 401)
        self.assertEqual(APIClient().login(self.student, NEW_PASSWORD).status_code, 200)
        event = AuditEvent.objects.get(action="password.change")
        self.assertEqual(event.actor_id, self.student.id)
        self.assertEqual(event.metadata, {})
        self.assertNotIn(NEW_PASSWORD.encode(), response.content)

    def test_bad_current_confirmation_and_same_password_leave_account_unchanged(self):
        for payload, expected_code in (
            (self.payload(current_password="Incorrect!2042"), "CURRENT_PASSWORD_INCORRECT"),
            (self.payload(confirm_password="Different!2042"), "PASSWORD_CONFIRMATION_MISMATCH"),
            (self.payload(new_password=PASSWORD, confirm_password=PASSWORD), "PASSWORD_UNCHANGED"),
            (self.payload(new_password="password", confirm_password="password"), "INVALID_PASSWORD"),
            (self.payload(current_password="Bad\ud800password"), "INVALID_JSON"),
            (self.payload(new_password="Bad\ud800password", confirm_password="Bad\ud800password"), "INVALID_JSON"),
        ):
            with self.subTest(code=expected_code):
                response = self.browser.request("POST", CHANGE_URL, payload)
                self.assertEqual(response.json()["error"]["code"], expected_code, response.content)
                self.student.refresh_from_db()
                self.assertTrue(self.student.check_password(PASSWORD))
                self.assertEqual(self.browser.request("GET", "/api/auth/me").status_code, 200)
        self.assertFalse(AuditEvent.objects.filter(action="password.change").exists())

    def test_only_current_user_and_csrf_authenticated_post_are_accepted(self):
        self.assertEqual(self.browser.request("GET", CHANGE_URL).status_code, 405)
        self.assertEqual(self.browser.request("POST", CHANGE_URL, self.payload(), csrf=False).status_code, 403)
        self.assertEqual(APIClient().request("POST", CHANGE_URL, self.payload()).status_code, 401)
        response = self.browser.request("POST", CHANGE_URL, self.payload(user_id=self.second.pk))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "UNKNOWN_FIELD")
        self.assertTrue(User.objects.get(pk=self.second.pk).check_password(PASSWORD))

    def test_api_eight_and_thirty_two_boundaries_and_spaces_are_preserved(self):
        old = PASSWORD
        for new in ("K7!vQ2$r", "Xr7!kQ2$aB9@cD3%eF4&gH5*jK6(mN8)", "  violet lake  "):
            with self.subTest(length=len(new)):
                response = self.browser.request("POST", CHANGE_URL, self.payload(current_password=old,new_password=new,confirm_password=new))
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(self.browser.login(self.student, new).status_code, 200)
                old = new
        for new in ("K7!vQ2$", "X" * 33):
            response = self.browser.request("POST", CHANGE_URL, self.payload(current_password=old,new_password=new,confirm_password=new))
            self.assertEqual(response.status_code, 422, response.content)

    def test_forced_password_change_limits_api_until_completed(self):
        self.student.must_change_password = True
        self.student.save(update_fields=["must_change_password"])
        for endpoint in ("/api/catalog", "/api/resources", "/api/bookings", "/api/no-shows"):
            response = self.browser.request("GET", endpoint)
            self.assertEqual(response.status_code, 403, response.content)
            self.assertEqual(response.json()["error"]["code"], "PASSWORD_CHANGE_REQUIRED")
        me = self.browser.request("GET", "/api/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertTrue(me.json()["data"]["user"]["must_change_password"])
        self.assertEqual(self.browser.request("GET", "/api/auth/csrf").status_code, 200)
        self.assertEqual(self.browser.request("POST", CHANGE_URL, self.payload()).status_code, 200)
        self.assertEqual(self.browser.login(self.student, NEW_PASSWORD).status_code, 200)
        self.assertEqual(self.browser.request("GET", "/api/resources").status_code, 200)

    @override_settings(RATE_LIMITS_ENABLED=True, LOGIN_RATE_LIMIT=2, LOGIN_RATE_WINDOW=99)
    def test_old_password_guessing_is_rate_limited(self):
        for _ in range(2):
            response = self.browser.request("POST", CHANGE_URL, self.payload(current_password="Incorrect!2042"))
            self.assertEqual(response.status_code, 403)
        response = self.browser.request("POST", CHANGE_URL, self.payload())
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.headers["Retry-After"], "99")
        self.assertTrue(User.objects.get(pk=self.student.pk).check_password(PASSWORD))

    def test_shared_account_validation_supports_dry_run_and_department_constraint(self):
        programme = Programme.objects.create(code="CHEM-BSC", name="Chemistry BSc", department=self.chem)
        user = User(username="U1234567",display_name="New Learner",email="learner@example.test",
                    role="STUDENT",department=self.chem,programme=programme)
        accounts.validate_account(user, card_id="CARD-u1234567", require_programme=True, force_password_change=True)
        self.assertIsNone(user.pk)
        self.assertFalse(user.password)
        self.assertEqual(user.username, "u1234567")
        self.assertTrue(user.must_change_password)
        self.assertFalse(User.objects.filter(username=user.username).exists())
        user.department = self.phys
        with self.assertRaises(AppError) as error:
            accounts.validate_account(user, require_programme=True)
        self.assertEqual(error.exception.code, "PROGRAMME_DEPARTMENT_MISMATCH")

    def test_shared_account_validation_enforces_email_uniqueness(self):
        user = User(username="u2345678",display_name="New Learner",email=self.student.email.upper(),
                    role="STUDENT",department=self.chem)
        with self.assertRaises(AppError) as error:
            accounts.validate_account(user)
        self.assertEqual(error.exception.code, "EMAIL_EXISTS")

    def test_shared_account_validation_normalizes_duplicate_username_error(self):
        user = User(username=self.student.username.upper(), display_name="New Learner",
                    email="unique@example.test", role="STUDENT", department=self.chem)
        with self.assertRaises(AppError) as error:
            accounts.validate_account(user)
        self.assertEqual(error.exception.code, "USERNAME_EXISTS")
