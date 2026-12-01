"""管理命令回归：临时数据库锁不能永久停止周期扫描。"""
import io
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

from campus_booking.errors import AppError

COMMAND = "booking_api.management.commands.sweep_no_shows"


class NoShowCommandTests(SimpleTestCase):
    def setUp(self):
        self.service = Mock()
        self.output = io.StringIO()
        runtime = SimpleNamespace(service=self.service)
        self.runtime_patch = patch(COMMAND + ".get_runtime", return_value=runtime)
        self.get_runtime = self.runtime_patch.start()
        self.addCleanup(self.runtime_patch.stop)
        self.sleep_patch = patch(COMMAND + ".time.sleep")
        self.sleep = self.sleep_patch.start()
        self.addCleanup(self.sleep_patch.stop)

    def test_watch_retries_busy_database_and_recovers(self):
        self.service.refresh_no_shows.side_effect = [AppError(503, "DATABASE_BUSY", "Try again."), None]
        self.sleep.side_effect = [None, KeyboardInterrupt]
        with self.assertLogs(COMMAND, level="WARNING") as logs:
            call_command("sweep_no_shows", watch=True, interval=7, stdout=self.output)
        self.assertEqual(self.service.refresh_no_shows.call_count, 2)
        self.assertEqual(self.sleep.call_count, 2)
        self.sleep.assert_called_with(7)
        self.assertIn("retrying", logs.output[0])
        self.assertEqual(self.output.getvalue().count("No-show scan completed."), 1)
        self.assertIn("No-show scanner stopped.", self.output.getvalue())

    def test_one_shot_busy_database_fails_without_retry(self):
        self.service.refresh_no_shows.side_effect = AppError(503, "DATABASE_BUSY", "Try again.")
        with self.assertRaisesMessage(CommandError, "Try again."):
            call_command("sweep_no_shows", stdout=self.output)
        self.service.refresh_no_shows.assert_called_once_with()
        self.sleep.assert_not_called()

    def test_watch_nontransient_error_fails_without_retry(self):
        self.service.refresh_no_shows.side_effect = AppError(422, "INVALID_INPUT", "Invalid scan state.")
        with self.assertRaisesMessage(CommandError, "Invalid scan state."):
            call_command("sweep_no_shows", watch=True, stdout=self.output)
        self.service.refresh_no_shows.assert_called_once_with()
        self.sleep.assert_not_called()

    def test_one_shot_completes_without_sleeping(self):
        call_command("sweep_no_shows", stdout=self.output)
        self.service.refresh_no_shows.assert_called_once_with()
        self.sleep.assert_not_called()
        self.assertIn("No-show scan completed.", self.output.getvalue())

    def test_invalid_interval_does_not_open_database(self):
        for interval in (0, 3601):
            with self.subTest(interval=interval), self.assertRaises(CommandError):
                call_command("sweep_no_shows", interval=interval, stdout=self.output)
        self.get_runtime.assert_not_called()
