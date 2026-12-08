"""Isolated test fixtures; all times are fixed to UTC and do not depend on the demo database."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from django.test import Client

from booking.crypto import blind_index
from booking.models import Booking, Department, Resource, User

PASSWORD = "TestCampus!2030"
NOW = datetime(2030, 1, 15, 8, tzinfo=timezone.utc)


def epoch(value):
    return int(value.timestamp())


def make_user(username, role="STUDENT", department=None):
    user = User.objects.create_user(
        username=username,
        password=PASSWORD,
        role=role,
        department=department,
        email=f"{username}@example.test",
        display_name=f"Private {username}",
    )
    user.card_digest = blind_index(f"CARD-{username}", "card")
    user.save(update_fields=["card_digest"])
    return user


class Fixtures:
    @classmethod
    def setUpTestData(cls):
        cls.chem = Department.objects.create(code="CHEM", name="Chemistry")
        cls.phys = Department.objects.create(code="PHYS", name="Physics")
        cls.cs = Department.objects.create(code="CS", name="Computer Science")
        cls.student = make_user("student", department=cls.chem)
        cls.second = make_user("second", department=cls.phys)
        cls.third = make_user("third", department=cls.cs)
        cls.teacher = make_user("teacher", "TEACHER", cls.chem)
        cls.admin = make_user("admin", "ADMIN", cls.cs)
        cls.other = make_user("other", "OTHER", cls.cs)
        for name, kind, department in (
            ("room", "STUDY_ROOM", None),
            ("room2", "STUDY_ROOM", None),
            ("group", "GROUP_WORK", None),
            ("computer", "COMPUTER_LAB", None),
            ("chemical", "SPECIALIST_EQUIPMENT", cls.chem),
            ("physical", "SPECIALIST_EQUIPMENT", cls.phys),
            ("support", "ACADEMIC_SUPPORT", None),
            ("support2", "ACADEMIC_SUPPORT", None),
            ("classroom", "CLASSROOM", None),
        ):
            setattr(
                cls,
                name,
                Resource.objects.create(
                    code=name.upper(),
                    name=f"Test {name}",
                    type_code=kind,
                    department=department,
                    capacity=8,
                    location="Test building",
                ),
            )

    def payload(self, resource=None, start=None, end=None, **extra):
        start = start or NOW.replace(hour=10)
        return {
            "resource_id": (resource or self.room).id,
            "start_at": epoch(start),
            "end_at": epoch(end or start + timedelta(hours=1)),
            "booking_reason": "Prepare the laboratory assignment",
            **extra,
        }

    def raw(self, owner=None, resource=None, start=None, end=None, **extra):
        start = start or NOW.replace(hour=10)
        return Booking.objects.create(
            owner=owner or self.student,
            resource=resource or self.room,
            start_at=start,
            end_at=end or start + timedelta(hours=1),
            reason="Private booking reason",
            status=extra.pop("status", "CONFIRMED"),
            **extra,
        )


class APIClient:
    def __init__(self):
        self.native = Client(enforce_csrf_checks=True, HTTP_HOST="localhost")
        self.csrf = None

    def request(self, method, path, data=None, *, key=None, csrf=True, **headers):
        import json

        body = b"" if data is None else json.dumps(data).encode()
        if csrf and self.csrf:
            headers["HTTP_X_CSRF_TOKEN"] = self.csrf
        if key is not False and method not in {"GET", "HEAD"} and "/auth/" not in path:
            headers["HTTP_IDEMPOTENCY_KEY"] = key or uuid4().hex
        response = self.native.generic(method, path, body, content_type="application/json", **headers)
        if response.headers.get("Content-Type", "").startswith("application/json"):
            content = response.json().get("data")
            if isinstance(content, dict) and "csrf_token" in content:
                self.csrf = content["csrf_token"]
        return response

    def login(self, user, password=PASSWORD):
        self.request("GET", "/api/auth/csrf")
        return self.request("POST", "/api/auth/login", {"identifier": user.username, "password": password})
