"""命令行首个管理员初始化；模拟输入，不监听端口、不写真实用户数据库。"""

from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from campus_booking.auth import verify_password
from campus_booking.database import Database
import run


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:").initialize()
        self.addCleanup(self.db.close)
        self.password = "LocalAdmin!2030"

    def bootstrap(self, answers=None, passwords=None):
        answers = answers or ["STAFF-001", "Local Administrator", "admin@example.invalid", "Artificial Intelligence"]
        output = io.StringIO()
        with patch("builtins.input", side_effect=answers), patch("campus_booking.bootstrap.getpass", side_effect=passwords or [self.password] * 2), redirect_stdout(output):
            run.create_first_admin(self.db)
        return output.getvalue()

    def test_fresh_schema_creates_hashed_admin_and_programme(self):
        output = self.bootstrap()
        with self.db.connection() as connection:
            user = connection.execute("SELECT u.*,r.role_code,p.programme_name FROM user_info u "
                                      "JOIN role_info r USING(role_id) JOIN programme_info p USING(programme_id)").fetchone()
            self.assertEqual(user["school_id"], "STAFF-001")
            self.assertEqual(user["is_admin"], 1)
            self.assertEqual(user["is_active"], 1)
            self.assertEqual(user["role_code"], "TEACHER")
            self.assertEqual(user["programme_name"], "Artificial Intelligence")
            self.assertNotEqual(user["password_hash"], self.password)
            self.assertTrue(verify_password(self.password, user["password_hash"]))
            self.assertFalse(connection.execute("SELECT 1 FROM app_metadata WHERE key='demo_mode'").fetchone())
        self.assertNotIn(self.password, output)

    def test_existing_active_admin_refused_before_prompt(self):
        self.bootstrap()
        with patch("builtins.input") as prompt, patch("campus_booking.bootstrap.getpass") as password_prompt:
            with self.assertRaisesRegex(ValueError, "active administrator already exists"):
                run.create_first_admin(self.db)
            prompt.assert_not_called()
            password_prompt.assert_not_called()
        with self.db.connection() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM user_info").fetchone()[0], 1)

    def test_password_mismatch_leaves_database_empty(self):
        with self.assertRaisesRegex(ValueError, "passwords do not match"):
            self.bootstrap(passwords=[self.password, "AnotherPassword!2030"])
        with self.db.connection() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM user_info").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT count(*) FROM programme_info").fetchone()[0], 0)

    def test_existing_programme_is_selected_without_replacement(self):
        with self.db.transaction() as connection:
            programme = connection.execute("INSERT INTO programme_info(programme_code,programme_name) "
                                           "VALUES ('EXISTING','Existing programme')").lastrowid
        self.bootstrap(answers=["STAFF-002", "Local Admin", "other@example.invalid", str(programme)])
        with self.db.connection() as connection:
            self.assertEqual(connection.execute("SELECT programme_id FROM user_info").fetchone()[0], programme)
            self.assertEqual(connection.execute("SELECT count(*) FROM programme_info").fetchone()[0], 1)

    def test_explicit_database_disables_demo_and_optional_worker(self):
        fake_app = SimpleNamespace(demo_mode=False, db=SimpleNamespace(path="selected.sqlite"))
        with patch.dict(os.environ), patch("django.setup"), patch("booking_api.runtime.get_runtime", return_value=fake_app), \
                patch("django.core.management.call_command") as command, redirect_stdout(io.StringIO()):
            code = run.main(["--database", "selected.sqlite", "--port", "8766", "--no-sweeper"])
            self.assertEqual(os.environ["CAMPUS_DATABASE_PATH"], str(Path("selected.sqlite").resolve()))
            self.assertEqual(os.environ["CAMPUS_DEMO"], "false")
        self.assertEqual(code, 0)
        self.assertEqual(command.call_count, 2)
        self.assertEqual(command.call_args_list[0].args, ("migrate",))
        self.assertEqual(command.call_args_list[0].kwargs, {"interactive": False, "verbosity": 1})
        self.assertEqual(command.call_args_list[1].args, ("runserver", "127.0.0.1:8766"))
        self.assertEqual(command.call_args_list[1].kwargs, {"use_reloader": False})

    def test_bootstrap_requires_explicit_database(self):
        with patch("django.setup") as setup, redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as exc:
                run.main(["--create-admin"])
        self.assertEqual(exc.exception.code, 2)
        setup.assert_not_called()


if __name__ == "__main__":
    unittest.main()
