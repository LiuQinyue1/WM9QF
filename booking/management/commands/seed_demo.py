"""显式创建虚构演示数据，不向已有业务库混入样例。"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from booking.crypto import blind_index
from booking.models import Course, Department, Resource, User


class Command(BaseCommand):
    help = "Seed 40 synthetic resources and demo accounts into an empty development database."

    def handle(self, *args, **options):
        if settings.APP_PRODUCTION:
            raise CommandError("Demo data is disabled in production.")
        password = "DemoCampus!2026"
        with transaction.atomic():
            if User.objects.exists() or Resource.objects.exists() or Department.objects.exists():
                raise CommandError("Demo seeding requires an empty business database.")
            names = {
                "CS": "Computer Science",
                "ENG": "Engineering",
                "MATH": "Mathematics",
                "CHEM": "Chemistry",
                "PHYS": "Physics",
                "WMG": "Warwick Manufacturing Group",
                "BUSINESS": "Business Studies",
            }
            departments = {
                code: Department.objects.create(code=code, name=name) for code, name in names.items()
            }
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
            Course.objects.bulk_create(
                [
                    Course(code="WM9QF", name="Programming for Artificial Intelligence"),
                    Course(code="WM9QE", name="Applied Statistics for AI"),
                ]
            )
        self.stdout.write(self.style.SUCCESS("Created 40 resources and 16 synthetic accounts."))
        self.stdout.write("Demo password: DemoCampus!2026")
        self.stdout.write(
            "Usernames: admin, other, student-cs / teacher-cs (also eng, math, chem, phys, wmg, business)."
        )
        self.stdout.write(
            "Demo student/teacher card value: CARD-<username>. These are simulation values, not real ID cards."
        )
