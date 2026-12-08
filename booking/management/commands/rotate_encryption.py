"""Rewrite encrypted fields using the current master key; retain the old key until historical backups have expired."""

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from booking.fields import EncryptedBinaryField, EncryptedTextField
from booking.audit_logging import logged_command


class Command(BaseCommand):
    help = "Re-encrypt fields using the first FIELD_ENCRYPTION_KEYS key; keep INDEX_KEY unchanged. Requires maintenance mode."

    def add_arguments(self, parser):
        parser.add_argument("--batch", type=int, default=100)

    @logged_command("rotate_encryption")
    def handle(self, *args, **options):
        if not settings.MAINTENANCE_MODE:
            raise CommandError(
                "Set MAINTENANCE_MODE=true and stop API/scheduler workers before key rotation."
            )
        if not 1 <= options["batch"] <= 1000:
            raise CommandError("Batch size must be 1–1000.")
        total = 0
        for model in apps.get_app_config("booking").get_models():
            fields = [
                field.name
                for field in model._meta.concrete_fields
                if isinstance(field, (EncryptedTextField, EncryptedBinaryField))
            ]
            if not fields:
                continue
            last_id = 0
            while True:
                with transaction.atomic():
                    rows = list(
                        model.objects.select_for_update()
                        .filter(pk__gt=last_id)
                        .order_by("pk")[: options["batch"]]
                    )
                    for row in rows:
                        row.save(update_fields=fields)
                    if rows:
                        last_id = rows[-1].pk
                        total += len(rows)
                if len(rows) < options["batch"]:
                    break
        self.stdout.write(
            self.style.SUCCESS(f"Re-encrypted {total} records. Keep old keys available for retained backups.")
        )
