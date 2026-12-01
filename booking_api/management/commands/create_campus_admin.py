"""创建原业务 user_info 中的首位管理员；不创建 Django auth_user。"""
from pathlib import Path
import sqlite3

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from booking_api.runtime import CampusRuntime
from campus_booking.bootstrap import create_first_admin
from campus_booking.errors import AppError


class Command(BaseCommand):
    help = "Interactively create the first CampusBooking administrator; never adds demo data."

    def add_arguments(self, parser):
        parser.add_argument("--database", help="Business SQLite path; defaults to CAMPUS_DATABASE_PATH.")

    def handle(self, *args, **options):
        database = Path(options["database"]).expanduser().resolve() if options["database"] else settings.CAMPUS_DATABASE_PATH
        if str(database) == str(settings.DATABASES["default"]["NAME"]):
            raise CommandError("The business database must differ from the Django session database.")
        runtime = None
        try:
            runtime = CampusRuntime(database, demo=False)
            create_first_admin(runtime.db)
        except (ValueError, sqlite3.Error, OSError, AppError, EOFError) as error:
            raise CommandError(str(error)) from error
        finally:
            if runtime is not None:
                runtime.close()
