"""Add a complete set of sample courses to the existing library, without resetting the database or user accounts."""

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from booking.demo_catalogue import load_catalogue
from booking.audit_logging import logged_command


class Command(BaseCommand):
    help = "Add the verified 2026/27 sample programme/module catalogue without overwriting existing data."

    def add_arguments(self, parser):
        parser.add_argument(
            "--assign-demo-users", action="store_true",
            help="Assign only matching student-<department>@campus.demo accounts that have no programme.",
        )

    @logged_command("load_course_catalogue")
    def handle(self, *args, **options):
        try:
            _, counts = load_catalogue(assign_demo_users=options["assign_demo_users"])
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from error
        self.stdout.write(self.style.SUCCESS(
            "Catalogue loaded: " + ", ".join(f"{key}={value}" for key, value in counts.items()) + "."
        ))
