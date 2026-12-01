"""独立可停止的爽约扫描命令；避免 runserver 自动重载重复创建线程。"""
import logging
import time

from django.core.management.base import BaseCommand, CommandError

from booking_api.runtime import get_runtime
from campus_booking.errors import AppError

LOGGER = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Refresh overdue bookings once, or keep scanning with --watch."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true", help="Continue scanning until Ctrl+C.")
        parser.add_argument("--interval", type=int, default=30, help="Seconds between scans (1–3600, default 30).")

    def handle(self, *args, **options):
        interval = options["interval"]
        if not 1 <= interval <= 3600:
            raise CommandError("--interval must be between 1 and 3600 seconds.")
        runtime = get_runtime()
        try:
            while True:
                try:
                    runtime.service.refresh_no_shows()
                except AppError as error:
                    if not options["watch"] or error.status != 503:
                        raise CommandError(error.message) from error
                    # 临时锁冲突不终止后台任务，等待下一轮重试。
                    LOGGER.warning("Database busy; retrying the no-show scan in %s seconds.", interval)
                else:
                    self.stdout.write("No-show scan completed.")
                if not options["watch"]:
                    break
                time.sleep(interval)
        except KeyboardInterrupt:
            self.stdout.write("No-show scanner stopped.")
