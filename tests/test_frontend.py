"""Verify the primary front-end operation chains within the page hosting boundaries and under actual session conditions."""

import re
from unittest.mock import patch

from django.test import Client, SimpleTestCase, TestCase, override_settings

from frontend.views import ASSET_TYPES
from tests.helpers import NOW, APIClient, Fixtures, epoch


def response_bytes(response):
    return b"".join(response.streaming_content) if response.streaming else response.content


@override_settings(DEBUG=False, SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["localhost"])
class FrontendHostingTests(SimpleTestCase):
    def setUp(self):
        self.client = Client(HTTP_HOST="localhost")

    def test_entry_serves_real_html_with_working_local_assets(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Type"], "text/html; charset=utf-8")
        html = response_bytes(response).decode("utf-8")
        self.assertIn("<html", html.lower())
        self.assertIn('type="module"', html)
        references = re.findall(r'(?:src|href)=[\"\'](/assets/[^\"\']+)[\"\']', html)
        self.assertTrue(references, "The entry must load the frontend assets.")
        for reference in references:
            with self.subTest(reference=reference):
                asset = self.client.get(reference)
                self.assertEqual(asset.status_code, 200)
                self.assertTrue(response_bytes(asset))

    def test_all_allowlisted_assets_exist_with_correct_mime_type(self):
        for filename, mime_type in ASSET_TYPES.items():
            with self.subTest(filename=filename):
                response = self.client.get("/assets/" + filename)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["Content-Type"], mime_type)
                self.assertTrue(response_bytes(response))
                self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    def test_page_csp_only_allows_same_origin_dependencies(self):
        response = self.client.get("/")
        policy = response.headers["Content-Security-Policy"]
        for directive in ("script-src 'self'", "style-src 'self'", "connect-src 'self'"):
            self.assertIn(directive, policy)
        for unsafe in ("'unsafe-inline'", "'unsafe-eval'", "https:", "*"):
            self.assertNotIn(unsafe, policy)
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        response.close()

    def test_asset_allowlist_rejects_paths_and_private_files(self):
        for path in (
            "/assets/unknown.js",
            "/assets/../index.html",
            "/assets/..%2fconfig%2fsettings.py",
            "/assets/%2e%2e%5cdata%5c.local_keys.json",
            "/assets/data/dev.sqlite3",
            "/assets/styles.css/extra",
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json()["error"]["code"], "NOT_FOUND")

    def test_page_does_not_accept_writes_and_head_has_no_body(self):
        response = self.client.post("/", {})
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.headers["Allow"], "GET, HEAD")
        for path in ("/", "/assets/app.js"):
            with self.subTest(path=path):
                head = self.client.head(path)
                self.assertEqual(head.status_code, 200)
                self.assertEqual(response_bytes(head), b"")


@override_settings(RATE_LIMITS_ENABLED=False, SECURE_SSL_REDIRECT=False)
class FrontendSessionFlowTests(Fixtures, TestCase):
    def setUp(self):
        clock_patch = patch("booking.clock.now", return_value=NOW)
        self.clock = clock_patch.start()
        self.addCleanup(clock_patch.stop)
        self.api = APIClient()

    def result(self, response, status=200):
        self.assertEqual(response.status_code, status, response.content)
        return response.json()["data"]

    def test_same_origin_login_booking_checkin_checkout_history_and_logout(self):
        page = self.api.native.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"<html", response_bytes(page))
        login = self.result(self.api.login(self.student))
        self.assertEqual(login["user"]["user_id"], self.student.pk)
        self.assertTrue(login["csrf_token"])

        resources = self.result(self.api.request("GET", "/api/resources?limit=100"))["items"]
        room = next(item for item in resources if item["resource_id"] == self.room.pk)
        self.assertTrue(room["can_book"])
        created = self.result(self.api.request("POST", "/api/bookings", self.payload()), 201)
        self.assertEqual(created["booking_status"], "CONFIRMED")
        path = f"/api/bookings/{created['booking_id']}"

        calendar_response = self.api.request(
            "GET",
            f"/api/calendar?resource_id={self.room.pk}&start_at={epoch(NOW)}"
            f"&end_at={epoch(NOW.replace(hour=21))}",
        )
        self.result(calendar_response)
        self.assertIn("default-src 'none'", calendar_response.headers["Content-Security-Policy"])
        self.assertNotIn("script-src", calendar_response.headers["Content-Security-Policy"])

        self.clock.return_value = NOW.replace(hour=9, minute=45)
        current = self.result(self.api.request("GET", path))
        self.assertIn("check-in", current["actions"])
        checked_in = self.result(
            self.api.request(
                "POST", path + "/check-in", {"version": current["version"], "card_id": "CARD-student"}
            )
        )
        self.assertEqual(checked_in["booking_status"], "CHECKED_IN")
        self.assertGreater(checked_in["version"], current["version"])

        self.clock.return_value = NOW.replace(hour=10, minute=30)
        completed = self.result(
            self.api.request("POST", path + "/check-out", {"version": checked_in["version"]})
        )
        self.assertEqual(completed["booking_status"], "COMPLETED")
        history = self.result(self.api.request("GET", "/api/bookings?scope=mine&history=1"))["items"]
        self.assertEqual(history[0]["booking_id"], completed["booking_id"])

        self.result(self.api.request("POST", "/api/auth/logout"))
        self.assertEqual(self.api.request("GET", "/api/auth/me").status_code, 401)

    def test_html_entry_does_not_weaken_api_csrf_or_privacy(self):
        page = self.api.native.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"<html", response_bytes(page))
        self.result(self.api.login(self.student))
        response = self.api.request("POST", "/api/bookings", self.payload(), csrf=False)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"]["code"], "CSRF_FAILED")
        self.assertEqual(self.api.request("GET", "/api/users").status_code, 403)
