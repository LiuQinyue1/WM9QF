from django.core.management.base import BaseCommand, CommandError

from booking.audit_logging import logged_command
from scripts.operational.backups import publish_backup


class Command(BaseCommand):
    help = (
        "Create a consistent, authenticated encrypted database backup. Existing files are never overwritten."
    )

    def add_arguments(self, parser):
        parser.add_argument("output")

    @logged_command("backup_db")
    def handle(self, *args, **options):
        try:
            output = publish_backup(options["output"])
        except OSError as exc:
            raise CommandError(
                "Unable to write backup; check destination permissions and disk space."
            ) from exc
        self.stdout.write(self.style.SUCCESS(f"Encrypted backup created: {output}"))
