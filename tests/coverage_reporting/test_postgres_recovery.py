"""Run backup and restore against a disposable PostgreSQL test database."""

import shutil
import subprocess
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import psycopg
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TransactionTestCase
from psycopg import sql

from booking.crypto import decrypt
from booking.models import Department
from tests.helpers import make_user


class PostgreSQLRecoveryTests(TransactionTestCase):
    def setUp(self):
        source = connection.settings_dict
        if connection.vendor != "postgresql" or source["HOST"] not in {"localhost", "127.0.0.1", "::1"}:
            self.skipTest("Requires a disposable PostgreSQL test database on loopback.")
        if not str(source["NAME"]).startswith("test_"):
            self.skipTest("Requires a test-prefixed source database.")
        if not all(shutil.which(tool) for tool in ("pg_dump", "pg_restore")):
            self.skipTest("Requires PostgreSQL client tools on PATH.")
        self.connection_options = {
            "host": source["HOST"], "port": source["PORT"], "user": source["USER"],
            "password": source["PASSWORD"], "autocommit": True, "connect_timeout": 5,
        }
        if sslmode := source["OPTIONS"].get("sslmode"):
            self.connection_options["sslmode"] = sslmode
        self.destination = f"test_wm9qf5_restore_{uuid4().hex}"
        self.assertFalse(self.destination_exists())
        self.addCleanup(self.drop_destination)
        temporary = TemporaryDirectory(prefix="campus-pg-recovery-test-")
        self.addCleanup(temporary.cleanup)
        department = Department.objects.create(code="RECOVERY", name="Recovery department")
        self.account = make_user("backup-student", department=department)
        self.backup = Path(temporary.name) / "snapshot.cbk"
        call_command("backup_db", str(self.backup), stdout=StringIO())

    def destination_exists(self):
        with psycopg.connect(dbname="postgres", **self.connection_options) as database:
            row = database.execute("SELECT 1 FROM pg_database WHERE datname=%s", (self.destination,)).fetchone()
            return row is not None

    def drop_destination(self):
        with psycopg.connect(dbname="postgres", **self.connection_options) as database:
            database.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(self.destination)))

    def test_encrypted_restore_preserves_records_and_rejects_overwriting_existing_database(self):
        self.assertTrue(self.backup.read_bytes().startswith(b"CAMPUS-BACKUP-2\n"))
        call_command("restore_db", str(self.backup), target=self.destination, stdout=StringIO())
        with psycopg.connect(dbname=self.destination, **self.connection_options) as database:
            row = database.execute(
                "SELECT d.name, u.email FROM booking_user u "
                "JOIN booking_department d ON d.id = u.department_id WHERE u.username = %s",
                (self.account.username,),
            ).fetchone()
        self.assertEqual(row[0], "Recovery department")
        self.assertNotEqual(row[1], self.account.email)
        self.assertEqual(decrypt(row[1].encode("ascii")).decode("utf-8"), self.account.email)

        with self.assertRaisesMessage(CommandError, "target already exists"):
            call_command("restore_db", str(self.backup), target=self.destination, stdout=StringIO())
        with self.assertRaisesMessage(CommandError, "only permits a new database"):
            call_command(
                "restore_db", str(self.backup), target=self.destination, replace=True, stdout=StringIO(),
            )
        with self.assertRaisesMessage(CommandError, "distinct from the configured database"):
            call_command(
                "restore_db", str(self.backup), target=connection.settings_dict["NAME"], stdout=StringIO(),
            )
        self.assertTrue(self.destination_exists())

    def test_restore_command_removes_only_the_new_target_after_restore_tool_failure(self):
        run = subprocess.run

        def fail_data_restore(command, **kwargs):
            if "--single-transaction" in command:
                return subprocess.CompletedProcess(command, returncode=1)
            return run(command, **kwargs)

        with patch("booking.management.commands.restore_db.subprocess.run", side_effect=fail_data_restore):
            with self.assertRaisesMessage(CommandError, "the new empty target was removed"):
                call_command("restore_db", str(self.backup), target=self.destination, stdout=StringIO())

        self.assertFalse(self.destination_exists())
        self.assertTrue(Department.objects.filter(code="RECOVERY").exists())
