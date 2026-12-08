"""Clean up expired framework states; business appointment records and audit history are not automatically deleted."""

from datetime import timedelta

from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand

from booking import clock
from booking.audit_logging import logged_command
from booking.models import IdempotencyRecord


class Command(BaseCommand):
    help = "Delete expired sessions and idempotency receipts older than seven days."

    @logged_command("cleanup_state")
    def handle(self, *args, **options):
        moment = clock.now()
        sessions, _ = Session.objects.filter(expire_date__lte=moment).delete()
        receipts, _ = IdempotencyRecord.objects.filter(created_at__lt=moment - timedelta(days=7)).delete()
        self.stdout.write(f"Deleted {sessions} expired sessions and {receipts} expired receipts.")
