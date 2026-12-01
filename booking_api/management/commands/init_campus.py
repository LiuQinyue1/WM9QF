"""仅新增缺失表与扩展，绝不删除已有业务数据。"""
from pathlib import Path
import sqlite3

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from booking_api.runtime import CampusRuntime


class Command(BaseCommand):
    help = "Initialize the CampusBooking business schema, optionally with safe synthetic demo data."

    def add_arguments(self, parser):
        parser.add_argument("--database", help="Business SQLite path; does not change the Django session database.")
        parser.add_argument("--demo", action="store_true", help="Seed synthetic records only into an empty or marked demo database.")

    def handle(self, *args, **options):
        database = Path(options["database"]).expanduser().resolve() if options["database"] else settings.CAMPUS_DATABASE_PATH
        if str(database) == str(settings.DATABASES["default"]["NAME"]):
            raise CommandError("The business database must differ from the Django session database.")
        runtime = None
        try:
            runtime = CampusRuntime(database, demo=options["demo"])
            if options["demo"] and not runtime.demo_mode:
                raise CommandError("Demo seeding refused: the database contains existing business data.")
            self.stdout.write(self.style.SUCCESS(f"CampusBooking database ready: {database}"))
            self.stdout.write("Mode: synthetic demo." if runtime.demo_mode else "Mode: business data; no demo records inserted.")
        except (ValueError, sqlite3.Error, OSError) as error:
            raise CommandError(str(error)) from error
        finally:
            if runtime is not None:
                runtime.close()
