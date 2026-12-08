"""Explicitly create dummy demonstration data, ensuring that sample data is not mixed into existing operational databases."""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from booking.crypto import blind_index
from booking.audit_logging import logged_command
from booking.demo_catalogue import DEPARTMENT_NAMES, load_catalogue
from booking.models import Department, Resource, User


class Command(BaseCommand):
    help = "Seed 40 synthetic resources and demo accounts into an empty development database."

    @logged_command("seed_demo")
    def handle(self, *args, **options):
        if settings.APP_PRODUCTION:
            raise CommandError("Demo data is disabled in production.")
        password = "DemoCampus!2026"
        with transaction.atomic():
            if User.objects.exists() or Resource.objects.exists() or Department.objects.exists():
                raise CommandError("Demo seeding requires an empty business database.")
            names = DEPARTMENT_NAMES
            programmes, _ = load_catalogue()
            departments = {item.code: item for item in Department.objects.all()}
            for code, department in departments.items():
                for role in ("STUDENT", "TEACHER"):
                    username = f"{role.lower()}-{code.lower()}"
                    User.objects.create_user(
                        username=username,
                        email=f"{username}@campus.demo",
                        password=password,
                        display_name=f"Demo {department.name} {role.title()}",
                        role=role,
                        department=department,
                        programme=programmes[code] if role == "STUDENT" else None,
                        card_digest=blind_index(f"CARD-{username}", "card"),
                    )
            User.objects.create_superuser(
                username="admin",
                email="admin@campus.demo",
                password=password,
                display_name="Demo Administrator",
            )
            User.objects.create_user(
                username="other",
                email="other@campus.demo",
                password=password,
                role="OTHER",
                display_name="Demo Visitor",
            )
            groups = [
                ("STUDY_ROOM", "STUDY", "Study Room", 12, 6),
                ("COMPUTER_LAB", "COMP", "Computer Lab", 6, 30),
                ("ACADEMIC_SUPPORT", "SUPPORT", "Academic Support", 4, 4),
                ("GROUP_WORK", "GROUP", "Group-work Space", 6, 8),
                ("CLASSROOM", "CLASS", "Classroom", 4, 50),
            ]
            resources = []
            for kind, prefix, label, count, capacity in groups:
                resources.extend(
                    Resource(
                        code=f"{prefix}-{number:02}",
                        name=f"{label} {number:02}",
                        type_code=kind,
                        capacity=capacity,
                        location=f"Learning Building / Floor {(number - 1) // 4 + 1}",
                    )
                    for number in range(1, count + 1)
                )
            for code in ("CHEM", "PHYS", "ENG", "WMG"):
                resources.extend(
                    Resource(
                        code=f"{code}-LAB-{number:02}",
                        name=f"{names[code]} Specialist Lab {number}",
                        type_code="SPECIALIST_EQUIPMENT",
                        department=departments[code],
                        capacity=12,
                        location=f"{names[code]} Building",
                    )
                    for number in (1, 2)
                )
            Resource.objects.bulk_create(resources)
        self.stdout.write(self.style.SUCCESS(
            "Created 40 resources, 16 synthetic accounts, 7 programmes and 21 sample courses."
        ))
        self.stdout.write("Demo password: DemoCampus!2026")
        self.stdout.write(
            "Usernames: admin, other, student-cs / teacher-cs (also eng, math, chem, phys, wmg, business)."
        )
        self.stdout.write(
            "Demo student/teacher card value: CARD-<username>. These are simulation values, not real ID cards."
        )
