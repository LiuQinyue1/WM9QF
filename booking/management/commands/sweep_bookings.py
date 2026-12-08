"""Bounded sweep; retry in the next cycle if the database is temporarily busy, without generating duplicate penalties."""

import logging
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, close_old_connections

from booking.errors import AppError
from booking.audit_logging import logged_command
from booking.observability import emit_event
from booking.services import sweep_due

class Command(BaseCommand):
    help = "Settle overdue/pending bookings and expired suspensions in bounded batches."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")
        parser.add_argument("--interval", type=int, default=5)
        parser.add_argument("--batch", type=int, default=100)

    @logged_command("sweep_bookings")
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
                    emit_event(
                        "booking.sweep.retry", command="sweep_bookings", outcome="retry",
                        error_code="DATABASE_BUSY", level=logging.WARNING,
                    )
                else:
                    counters = {name: counts.get(name, 0) for name in (
                        "no_shows", "expired_pending", "restored_users", "skipped"
                    )}
                    emit_event(
                        "booking.sweep.batch", command="sweep_bookings", outcome="success",
                        level=logging.INFO if any(counters.values()) or not options["watch"] else logging.DEBUG,
                        **counters,
                    )
                    # In watch mode, meaningful work is reported through structured logs; idle cycles do not produce console output.
                    if not options["watch"]:
                        self.stdout.write(str(counts))
                if not options["watch"]:
                    break
                time.sleep(options["interval"])
        except KeyboardInterrupt:
            emit_event("booking.sweep.stopped", command="sweep_bookings", outcome="cancelled")
            self.stdout.write("Booking scanner stopped.")
