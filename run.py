"""本地快捷入口：初始化会话表，然后启动 Django 开发服务器。"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sqlite3
import sys

from campus_booking.bootstrap import create_first_admin
from campus_booking.errors import AppError


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run CampusBooking with Django.")
    parser.add_argument("--database", help="Business SQLite file; explicitly disables demo seeding.")
    parser.add_argument("--host", default="127.0.0.1", choices=("127.0.0.1", "localhost"))
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--create-admin", action="store_true", help="Create the first administrator; requires --database.")
    parser.add_argument("--no-sweeper", action="store_true", help="Compatibility option: background scans now use manage.py sweep_no_shows --watch.")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if args.create_admin and not args.database:
        parser.error("--create-admin requires an explicit --database path")
    if args.database:
        os.environ["CAMPUS_DATABASE_PATH"] = str(Path(args.database).expanduser().resolve())
        os.environ["CAMPUS_DEMO"] = "false"
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

    try:
        import django
        from django.core.management import call_command
        from django.core.management.base import CommandError

        django.setup()
        from booking_api.runtime import get_runtime

        # Django 仅迁移自身会话库，原有业务表由 Database.initialize 校验。
        runtime = get_runtime()
        call_command("migrate", interactive=False, verbosity=1)
        if args.create_admin:
            create_first_admin(runtime.db)
        print(f"Business database: {runtime.db.path}")
        print("Mode: synthetic demo." if runtime.demo_mode else "Mode: business data; demo credentials are hidden.")
        print("Background scans: python manage.py sweep_no_shows --watch (requests also refresh no-shows).")
        call_command("runserver", f"{args.host}:{args.port}", use_reloader=False)
    except ImportError as error:
        print(f"Missing dependency: {error}. Run python -m pip install -r requirements.txt", file=sys.stderr)
        return 1
    except (AppError, CommandError, ValueError, sqlite3.Error, OSError) as error:
        print(f"Unable to start CampusBooking: {error}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nStartup cancelled.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
