"""有界扫描；数据库临时繁忙时下一轮重试，不产生重复处罚。"""

import logging
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, close_old_connections

from booking.errors import AppError
from booking.services import sweep_due

LOGGER = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Settle overdue/pending bookings and expired suspensions in bounded batches."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")
        parser.add_argument("--interval", type=int, default=5)
        parser.add_argument("--batch", type=int, default=100)

    def handle(self, *args, **options):
        if not 1 <= options["interval"] <= 3600 or not 1 <= options["batch"] <= 1000:
            raise CommandError("Interval must be 1–3600 seconds and batch size 1–1000.")
        try:
            while True:
                close_old_connections()
                try:
                    counts = sweep_due(batch_size=options["batch"])
                except (OperationalError, AppError) as exc:
                    transient = isinstance(exc, OperationalError) or getattr(exc, "status", None) == 503
                    if not options["watch"] or not transient:
                        raise CommandError(
                            "Booking settlement failed; no partial transaction was committed."
                        ) from exc
                    LOGGER.warning("Database temporarily busy; booking scan will retry.")
                else:
                    self.stdout.write(str(counts))
                if not options["watch"]:
                    break
                time.sleep(options["interval"])
        except KeyboardInterrupt:
            self.stdout.write("Booking scanner stopped.")
