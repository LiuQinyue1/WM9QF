"""Testing of log content boundaries, request correlation, and multi-process log rotation; does not access the application database."""

import asyncio
import errno
import io
import json
import logging
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

from django.http import JsonResponse
from django.test import AsyncClient, Client, RequestFactory, SimpleTestCase, override_settings
from django.urls import resolve

from booking import middleware
from booking.observability import (
    LockedRotatingFileHandler,
    StructuredJsonFormatter,
    capture_context,
    emit_event,
    request_context,
)
from booking.request_logging import RequestLoggingMiddleware


@contextmanager
def captured_events():
    """Format messages at the point of the log call to preserve context and prevent test-related content from being written to actual log files."""
    events = []
    formatter = StructuredJsonFormatter()

    def collect(_logger, record):
        events.append(json.loads(formatter.format(record)))

    with patch.object(logging.Logger, "handle", autospec=True, side_effect=collect):
        yield events


def access_events(events):
    return [event for event in events if event.get("event_name") == "http.request"]


class StructuredLoggingTests(SimpleTestCase):
    def test_event_has_version_time_severity_and_typed_safe_fields(self):
        with captured_events() as events:
            emit_event("test.completed", outcome="success", actor_id=17, count=3)
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["schema_version"], 1)
        self.assertEqual(event["event_name"], "test.completed")
        self.assertEqual(event["severity_text"], "INFO")
        self.assertEqual(event["severity_number"], 9)
        self.assertIsNotNone(datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00")).tzinfo)
        self.assertTrue(event["timestamp"].endswith("Z"))
        self.assertEqual(event["attributes"]["actor_id"], 17)
        self.assertEqual(event["attributes"]["count"], 3)
        self.assertIn("service.name", event["resource"])

    def test_unknown_sensitive_fields_and_log_injection_are_not_exported(self):
        secret = "PrivatePassword\r\n{\"severity_text\":\"CRITICAL\"}snow\u2028"
        with captured_events() as events:
            emit_event(
                "test.boundaries", password=secret, email="private@example.test",
                authorization="Bearer private-token", body=secret, metadata={"password": secret},
            )
        serialized = json.dumps(events)
        for forbidden in ("PrivatePassword", "private@example.test", "private-token"):
            self.assertNotIn(forbidden, serialized)
        self.assertNotIn("password", events[0]["attributes"])
        self.assertNotIn("metadata", events[0]["attributes"])

    def test_framework_message_and_exception_values_are_not_written(self):
        secret = "ExceptionPassword! user=person@example.test"
        try:
            raise ValueError(secret)
        except ValueError:
            with captured_events() as events:
                logging.getLogger("django.request").error("Dangerous free text %s", secret, exc_info=True)
        serialized = json.dumps(events)
        self.assertNotIn(secret, serialized)
        self.assertNotIn("person@example.test", serialized)
        self.assertNotIn("Dangerous free text", serialized)
        self.assertIn("ValueError", serialized)
        self.assertNotIn('raise ValueError(secret)', serialized)

    def test_formatter_is_one_json_line_even_for_hostile_external_record(self):
        record = logging.LogRecord("third.party", logging.ERROR, __file__, 1, "password=privacy\nForged", (), None)
        record.secret = "Bearer do-not-export"
        rendered = StructuredJsonFormatter().format(record)
        self.assertNotIn("\n", rendered)
        self.assertNotIn("\r", rendered)
        self.assertNotIn("privacy", rendered)
        self.assertNotIn("do-not-export", rendered)
        self.assertIsInstance(json.loads(rendered), dict)

    def test_frozen_context_is_authoritative_after_later_request_starts(self):
        old_id, new_id = "a" * 32, "b" * 32
        old_token = request_context.set({"request_id": old_id, "method": "POST"})
        try:
            frozen = capture_context()
        finally:
            request_context.reset(old_token)
        later_token = request_context.set({"request_id": new_id, "actor_id": 999, "route": "api/users"})
        try:
            with captured_events() as events:
                emit_event("test.deferred", context=frozen)
                emit_event("test.no_request", context={})
        finally:
            request_context.reset(later_token)
        self.assertEqual(events[0]["attributes"]["request_id"], old_id)
        self.assertNotIn("actor_id", events[0]["attributes"])
        self.assertNotIn("route", events[0]["attributes"])
        self.assertNotIn("request_id", events[1]["attributes"])
        self.assertNotIn("actor_id", events[1]["attributes"])

    def test_explicit_anonymous_actor_does_not_inherit_prior_account(self):
        token = request_context.set({"request_id": "c" * 32, "actor_id": 999})
        try:
            with captured_events() as events:
                emit_event("auth.login", category="audit", actor_id=None, outcome="failure")
        finally:
            request_context.reset(token)
        self.assertNotIn("actor_id", events[0]["attributes"])
        self.assertEqual(events[0]["attributes"]["request_id"], "c" * 32)


@override_settings(DEBUG=False, SECURE_SSL_REDIRECT=False, RATE_LIMITS_ENABLED=False, ALLOWED_HOSTS=["localhost"])
class RequestLoggingTests(SimpleTestCase):
    def setUp(self):
        self.client = Client(HTTP_HOST="localhost")
        middleware.clear_local_limits()

    def test_request_id_is_generated_and_query_headers_never_enter_logs(self):
        with captured_events() as events:
            response = self.client.get(
                "/api/public-config?password=SecretQueryValue&email=private@example.test",
                HTTP_X_REQUEST_ID="client-controlled-id",
                HTTP_AUTHORIZATION="Bearer SecretHeaderValue",
                HTTP_COOKIE="external=SecretCookieValue",
            )
        self.assertEqual(response.status_code, 200)
        identifier = response.headers["X-Request-ID"]
        self.assertRegex(identifier, r"^[a-f0-9]{32}$")
        self.assertNotEqual(identifier, "client-controlled-id")
        requests = access_events(events)
        self.assertEqual(len(requests), 1)
        attrs = requests[0]["attributes"]
        self.assertEqual(attrs["request_id"], identifier)
        self.assertEqual(attrs["status_code"], 200)
        self.assertGreaterEqual(attrs["duration_ms"], 0)
        self.assertIn("public-config", attrs["route"])
        for forbidden in ("SecretQueryValue", "private@example.test", "SecretHeaderValue", "SecretCookieValue", "client-controlled-id"):
            self.assertNotIn(forbidden, json.dumps(events))
        self.assertEqual(capture_context(), {})

    def test_unmatched_paths_are_not_copied_and_private_logs_are_not_served(self):
        paths = (
            "/private@example.test/SecretPathValue",
            "/data/logs/application.jsonl",
            "/assets/../data/logs/application.jsonl",
            "/assets/data/logs/audit.jsonl",
        )
        for path in paths:
            with self.subTest(path=path), captured_events() as events:
                response = self.client.get(path)
                self.assertEqual(response.status_code, 404)
                self.assertIn("X-Request-ID", response.headers)
                self.assertEqual(len(access_events(events)), 1)
                self.assertNotIn("SecretPathValue", json.dumps(events))
                self.assertNotIn("private@example.test", json.dumps(events))

    def test_early_origin_and_csrf_failures_are_correlated(self):
        scenarios = (
            (Client(HTTP_HOST="localhost"), {"HTTP_ORIGIN": "https://untrusted.example.test"}),
            (Client(enforce_csrf_checks=True, HTTP_HOST="localhost"), {}),
        )
        for client, headers in scenarios:
            with self.subTest(headers=headers), captured_events() as events:
                response = client.post(
                    "/api/auth/login", {"identifier": "private@example.test", "password": "NeverLogThis!"},
                    content_type="application/json", **headers,
                )
                self.assertEqual(response.status_code, 403)
                requests = access_events(events)
                self.assertEqual(len(requests), 1)
                self.assertEqual(requests[0]["attributes"]["request_id"], response.headers["X-Request-ID"])
                self.assertEqual(requests[0]["attributes"]["status_code"], 403)
                self.assertNotIn("NeverLogThis", json.dumps(events))

    @override_settings(RATE_LIMITS_ENABLED=True, ANON_RATE_LIMIT=1, API_RATE_WINDOW=60)
    def test_rate_limit_failure_is_recorded_with_request_id(self):
        self.client.get("/api/public-config")
        with captured_events() as events:
            response = self.client.get("/api/public-config")
        self.assertEqual(response.status_code, 429)
        record = access_events(events)[0]
        self.assertEqual(record["attributes"]["status_code"], 429)
        self.assertEqual(record["attributes"]["request_id"], response.headers["X-Request-ID"])

    def test_unhandled_error_has_safe_details_and_same_request_id(self):
        with captured_events() as events, patch("booking.api.success", side_effect=RuntimeError("ExceptionSensitiveValue")):
            response = self.client.get("/api/public-config")
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("ExceptionSensitiveValue", json.dumps(events))
        self.assertIn("RuntimeError", json.dumps(events))
        request_event = access_events(events)[0]
        self.assertEqual(request_event["attributes"]["request_id"], response.headers["X-Request-ID"])
        self.assertTrue(any(event["severity_number"] >= 17 for event in events))
        self.assertEqual(capture_context(), {})

    def test_framework_warning_after_middleware_reset_keeps_request_id(self):
        with captured_events() as events:
            response = self.client.get("/UnmatchedPrivateWarningPath")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(capture_context(), {})
        warnings = [event for event in events if event["attributes"]["logger"] == "django.request"]
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["attributes"]["request_id"], response.headers["X-Request-ID"])
        self.assertNotIn("UnmatchedPrivateWarningPath", json.dumps(events))

    def test_parallel_requests_have_isolated_context_and_actor(self):
        barrier = threading.Barrier(2)
        factory = RequestFactory()

        def response(request):
            request.resolver_match = resolve(request.path)
            app.process_view(request, response, (), {})
            barrier.wait(timeout=5)
            emit_event("test.inside_request")
            return JsonResponse({"ok": True})

        app = RequestLoggingMiddleware(response)

        def run(actor_id):
            request = factory.get("/api/public-config", HTTP_HOST="localhost")
            request.user = SimpleNamespace(is_authenticated=True, pk=actor_id)
            result = app(request)
            return actor_id, result.headers["X-Request-ID"], capture_context()

        with captured_events() as events, ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(run, [81, 82]))
        identifiers = {identifier for _, identifier, _ in results}
        self.assertEqual(len(identifiers), 2)
        requests = access_events(events)
        self.assertEqual(len(requests), 2)
        for actor_id, identifier, context in results:
            self.assertEqual(context, {})
            record = next(item for item in requests if item["attributes"]["request_id"] == identifier)
            self.assertEqual(record["attributes"]["actor_id"], actor_id)

    @skipUnless(os.environ.get("CAMPUS_TEST_ASGI") == "1", "Set CAMPUS_TEST_ASGI=1 in an environment supporting asyncio local sockets")
    async def test_real_asgi_requests_preserve_isolation_and_reset_context(self):
        client = AsyncClient()
        with self.settings(ALLOWED_HOSTS=["testserver"]), captured_events() as events:
            responses = await asyncio.wait_for(asyncio.gather(
                client.get("/api/public-config?private=SecretAsyncOne"),
                client.get("/api/public-config?private=SecretAsyncTwo"),
            ), timeout=8)
        self.assertEqual([response.status_code for response in responses], [200, 200])
        identifiers = {response.headers["X-Request-ID"] for response in responses}
        self.assertEqual(len(identifiers), 2)
        requests = access_events(events)
        self.assertEqual(len(requests), 2)
        self.assertEqual({event["attributes"]["request_id"] for event in requests}, identifiers)
        self.assertEqual(capture_context(), {})
        self.assertNotIn("SecretAsync", json.dumps(events))


class LockedFileLoggingTests(SimpleTestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="campus-log-tests-")
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)

    def make_handler(self, **kwargs):
        handler = LockedRotatingFileHandler(str(self.folder / "application.jsonl"), **kwargs)
        handler.setFormatter(logging.Formatter("%(message)s"))
        self.addCleanup(handler.close)
        return handler

    def test_rotation_keeps_bounded_backups_with_valid_complete_json_lines(self):
        handler = self.make_handler(max_bytes=512, backup_count=2)
        for index in range(60):
            record = logging.LogRecord("rotation", logging.INFO, __file__, 1, json.dumps({"sequence": index, "value": "x" * 70}), (), None)
            handler.handle(record)
        files = [path for path in self.folder.iterdir() if re.fullmatch(r"application\.jsonl(?:\.\d+)?", path.name)]
        self.assertLessEqual(len(files), 3)
        self.assertGreater(len(files), 1)
        for path in files:
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            self.assertTrue(rows)
            self.assertTrue(all(isinstance(row["sequence"], int) for row in rows))
        latest = (self.folder / "application.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(json.loads(latest[-1])["sequence"], 59)

    def test_independent_processes_share_rotation_without_lost_or_torn_records(self):
        script = """
import json,logging,sys
from booking.observability import LockedRotatingFileHandler
handler=LockedRotatingFileHandler(sys.argv[1],max_bytes=1000,backup_count=20,lock_timeout=5)
handler.setFormatter(logging.Formatter('%(message)s'))
for sequence in range(60):
    body=json.dumps({'worker':int(sys.argv[2]),'sequence':sequence})
    handler.handle(logging.LogRecord('worker',logging.INFO,__file__ if '__file__' in globals() else 'worker.py',1,body,(),None))
handler.close()
"""
        processes = [
            subprocess.Popen(
                [sys.executable, "-c", script, str(self.folder / "application.jsonl"), str(worker)],
                cwd=Path(__file__).resolve().parents[1], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            for worker in range(3)
        ]
        try:
            for process in processes:
                _out, error = process.communicate(timeout=25)
                self.assertEqual(process.returncode, 0, error)
                self.assertEqual(error, "")
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
        records = []
        for path in self.folder.iterdir():
            if re.fullmatch(r"application\.jsonl(?:\.\d+)?", path.name):
                records.extend(json.loads(line) for line in path.read_text(encoding="utf-8").splitlines())
        keys = {(item["worker"], item["sequence"]) for item in records}
        self.assertEqual(len(records), 180)
        self.assertEqual(keys, {(worker, sequence) for worker in range(3) for sequence in range(60)})

    def test_disk_failure_has_constant_safe_fallback_and_does_not_raise(self):
        handler = self.make_handler()
        secret = "DiskExceptionPrivatePayload"
        record = logging.LogRecord("rotation", logging.ERROR, __file__, 1, secret, (), None)
        output = io.StringIO()
        with patch("booking.observability.os.open", side_effect=OSError(secret)), \
                patch("booking.observability.sys.stderr", output), \
                patch("booking.observability._fallback_at", None):
            handler.handle(record)
            handler.handle(record)
        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), 1, "Repeated write failures should not flood stderr")
        self.assertEqual(json.loads(lines[0])["event_name"], "logging.write_failed")
        self.assertNotIn(secret, output.getvalue())

    def test_busy_os_lock_times_out_without_hanging_or_leaking_record(self):
        handler = self.make_handler(lock_timeout=0.05)
        descriptor = os.open(handler.lock_filename, os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(descriptor, "r+b", buffering=0) as held:
            handler._lock(held)
            try:
                output = io.StringIO()
                started = time.monotonic()
                with patch("booking.observability.sys.stderr", output), patch("booking.observability._fallback_at", None):
                    handler.handle(logging.LogRecord("rotation", logging.INFO, __file__, 1, "PrivateBlockedRecord", (), None))
                self.assertLess(time.monotonic() - started, 1)
                self.assertIn("logging.write_failed", output.getvalue())
                self.assertNotIn("PrivateBlockedRecord", output.getvalue())
            finally:
                handler._unlock(held)

    def test_nonregular_lock_target_is_rejected_without_changing_its_contents(self):
        handler = self.make_handler()
        handler.lock_filename.mkdir()
        marker = handler.lock_filename / "keep.txt"
        marker.write_text("Keep original contents", encoding="utf-8")
        output = io.StringIO()
        with patch("booking.observability.sys.stderr", output), patch("booking.observability._fallback_at", None):
            handler.handle(logging.LogRecord("rotation", logging.INFO, __file__, 1, "RejectedRecord", (), None))
        self.assertEqual(marker.read_text(encoding="utf-8"), "Keep original contents")
        self.assertFalse(handler.filename.exists())
        self.assertIn("logging.write_failed", output.getvalue())

    def test_symlink_lock_target_is_rejected_without_changing_external_file(self):
        handler = self.make_handler()
        outside = self.folder / "outside-original.txt"
        outside.write_bytes(b"Unchanged outside marker")
        link_metadata = nullcontext()
        try:
            handler.lock_filename.symlink_to(outside)
        except OSError as error:
            unavailable = {errno.EACCES, errno.EPERM, errno.ENOSYS, errno.ENOTSUP}
            if getattr(error, "winerror", None) != 1314 and error.errno not in unavailable:
                raise
            # On hosts without symlink permission, supply the metadata returned by lstat for a link.
            original_lstat = Path.lstat

            def lstat(path):
                if path == handler.lock_filename:
                    return SimpleNamespace(st_mode=stat.S_IFLNK)
                return original_lstat(path)

            link_metadata = patch.object(Path, "lstat", autospec=True, side_effect=lstat)

        output = io.StringIO()
        with (
            link_metadata,
            patch("booking.observability.os.open", wraps=os.open) as open_file,
            patch("booking.observability.sys.stderr", output),
            patch("booking.observability._fallback_at", None),
        ):
            handler.handle(logging.LogRecord("rotation", logging.INFO, __file__, 1, "RejectedRecord", (), None))
        open_file.assert_not_called()
        self.assertEqual(outside.read_bytes(), b"Unchanged outside marker")
        self.assertFalse(handler.filename.exists())
        self.assertIn("logging.write_failed", output.getvalue())

