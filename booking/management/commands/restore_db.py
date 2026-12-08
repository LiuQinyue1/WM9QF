"""Perform full authentication and validation first, then transition to a clearly defined new target state; do not overwrite services that are currently running."""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections

from booking.audit_logging import logged_command
from scripts.operational.backups import (
    decrypt_file,
    pg_arguments,
    pg_program,
    publish_without_overwrite,
    validate_snapshot,
)


class Command(BaseCommand):
    help = "Validate a backup; use --target to restore to a separate SQLite file or new PostgreSQL database."

    def add_arguments(self, parser):
        parser.add_argument("backup")
        parser.add_argument(
            "--target", help="New SQLite filename or PostgreSQL database name; omitted means validation only."
        )
        parser.add_argument(
            "--replace",
            action="store_true",
            help="SQLite only; also requires MAINTENANCE_MODE=true and stopped services.",
        )

    @logged_command("restore_db")
    def handle(self, *args, **options):
        source = Path(options["backup"]).expanduser().resolve()
        if not source.is_file():
            raise CommandError("Backup file does not exist.")
        with tempfile.TemporaryDirectory(prefix="campus-restore-") as folder:
            snapshot = Path(folder) / "snapshot"
            metadata = decrypt_file(source, snapshot)
            validate_snapshot(snapshot, metadata["vendor"])
            if not options["target"]:
                self.stdout.write(
                    self.style.SUCCESS(
                        "Backup authentication and structure checks passed; no target was modified."
                    )
                )
                return
            configured = (
                "sqlite" if settings.DATABASES["default"]["ENGINE"].endswith("sqlite3") else "postgresql"
            )
            if metadata["vendor"] != configured:
                raise CommandError(
                    "Backup engine differs from the configured engine; cross-engine migration is not a restore."
                )
            if configured == "sqlite":
                self.restore_sqlite(snapshot, options["target"], options["replace"])
            else:
                if options["replace"]:
                    raise CommandError(
                        "PostgreSQL restoration only permits a new database; --replace is not supported."
                    )
                self.restore_postgres(snapshot, options["target"])
        self.stdout.write(
            self.style.SUCCESS(
                "Backup restored to the requested separate target. Run startup_check with that target before using it."
            )
        )

    def restore_sqlite(self, source, name, replace):
        if replace and not settings.MAINTENANCE_MODE:
            raise CommandError("--replace requires MAINTENANCE_MODE=true and stopped application processes.")
        target = Path(name).expanduser().absolute()
        if target.is_symlink():
            raise CommandError("The restore target must not be a symbolic link.")
        target = target.resolve()
        if target.exists() and not (replace and settings.MAINTENANCE_MODE):
            raise CommandError(
                "Existing SQLite target requires --replace and MAINTENANCE_MODE=true; stop all application processes first."
            )
        if target == Path(settings.DATABASES["default"]["NAME"]).resolve() and not (
            replace and settings.MAINTENANCE_MODE
        ):
            raise CommandError("Refusing to replace the configured application database.")
        for suffix in ("-wal", "-shm", "-journal"):
            if Path(str(target) + suffix).exists():
                raise CommandError(
                    "SQLite sidecar files exist; shut down and checkpoint the database before offline restore."
                )
        target.parent.mkdir(parents=True, exist_ok=True)
        connections.close_all()
        with tempfile.TemporaryDirectory(prefix=".campus-restore-", dir=target.parent) as folder:
            prepared = Path(folder) / "restored.sqlite3"
            shutil.copyfile(source, prepared)
            prepared.chmod(0o600)
            if replace:
                os.replace(prepared, target)
            else:
                try:
                    publish_without_overwrite(prepared, target)
                except FileExistsError as exc:
                    raise CommandError("Restore target already exists; it was not replaced.") from exc

    def restore_postgres(self, source, target):
        import psycopg
        from psycopg import sql

        config = settings.DATABASES["default"]
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", target) or target == config["NAME"]:
            raise CommandError(
                "Choose a new PostgreSQL database name, distinct from the configured database."
            )
        kwargs = {
            "host": config.get("HOST") or "localhost",
            "port": config.get("PORT") or 5432,
            "user": config.get("USER"),
            "password": config.get("PASSWORD"),
            "dbname": "postgres",
            "autocommit": True,
        }
        if config.get("OPTIONS", {}).get("sslmode"):
            kwargs["sslmode"] = config["OPTIONS"]["sslmode"]
        try:
            with psycopg.connect(**kwargs) as maintenance:
                if maintenance.execute("SELECT 1 FROM pg_database WHERE datname=%s", (target,)).fetchone():
                    raise CommandError("The PostgreSQL target already exists; it was not modified.")
                maintenance.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target)))
                try:
                    args, env = pg_arguments(target)
                    result = subprocess.run(
                        [
                            pg_program("pg_restore"),
                            *args,
                            "--exit-on-error",
                            "--single-transaction",
                            "--no-owner",
                            "--no-acl",
                            str(source),
                        ],
                        env=env,
                        capture_output=True,
                    )
                    if result.returncode:
                        raise CommandError("PostgreSQL restore failed; the new empty target was removed.")
                except BaseException:
                    maintenance.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(target)))
                    raise
        except psycopg.Error as exc:
            raise CommandError("PostgreSQL restore could not create or access the separate target.") from exc
