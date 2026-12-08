"""Check the database and migration status before restarting; repair operations must be explicitly specified."""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from booking.audit_logging import logged_command

class Command(BaseCommand):
    help = "Verify database connectivity, migrations, and SQLite integrity; optionally settle due bookings."

    def add_arguments(self, parser):
        parser.add_argument(
            "--repair", action="store_true", help="Process one bounded batch of due bookings."
        )

    @logged_command("startup_check")
    def handle(self, *args, **options):
        try:
            connection.ensure_connection()
            executor = MigrationExecutor(connection)
            if executor.migration_plan(executor.loader.graph.leaf_nodes()):
                raise CommandError("Unapplied migrations exist. Run manage.py migrate first.")
            with connection.cursor() as cursor:
                if connection.vendor == "sqlite":
                    cursor.execute("PRAGMA quick_check")
                    if cursor.fetchone()[0] != "ok":
                        raise CommandError("SQLite integrity check failed.")
                    cursor.execute("PRAGMA foreign_key_check")
                    if cursor.fetchone() is not None:
                        raise CommandError("SQLite contains broken foreign key references.")
                    cursor.execute(
                        "SELECT name FROM sqlite_master WHERE type='trigger' AND name IN (%s,%s)",
                        ["booking_overlap_insert", "booking_overlap_update"],
                    )
                    if len(cursor.fetchall()) != 2:
                        raise CommandError(
                            "Booking overlap triggers are missing. Restore the migration guards before serving requests."
                        )
                else:
                    cursor.execute(
                        "SELECT conname FROM pg_constraint WHERE conrelid='booking_booking'::regclass "
                        "AND conname IN (%s,%s)",
                        ["booking_resource_no_overlap", "booking_owner_no_overlap"],
                    )
                    if len(cursor.fetchall()) != 2:
                        raise CommandError("Booking exclusion constraints are missing.")
            from booking.models import Booking, User

            # Reading an encrypted field triggers verification of the configured key; only an identifier is reported, with no sensitive content being output.
            User.objects.values_list("password", flat=True).first()
            for identifier, start, end in Booking.objects.values_list("id", "start_at", "end_at").iterator(
                chunk_size=1000
            ):
                duration = (end - start).total_seconds()
                if (
                    start.date() != end.date()
                    or not 900 <= duration <= 7200
                    or start.hour < 9
                    or end.hour > 21
                    or (end.hour == 21 and end.minute)
                    or any(value.minute % 15 or value.second or value.microsecond for value in (start, end))
                ):
                    raise CommandError(
                        f"Booking {identifier} violates stored time-slot invariants; no automatic changes were made."
                    )
            if options["repair"]:
                from booking.services import sweep_due

                self.stdout.write(str(sweep_due(batch_size=100)))
        except CommandError:
            raise
        except Exception as exc:
            raise CommandError(
                "Startup check failed. Inspect the server logs and database configuration."
            ) from exc
        self.stdout.write(self.style.SUCCESS("Database, migration and integrity checks passed."))
