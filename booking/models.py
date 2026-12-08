"""Persistent data models; sensitive fields are transparently encrypted, while business constraints are enforced at the database level."""

import re

from django.contrib.auth.models import AbstractUser
from django.contrib.auth.models import UserManager as DjangoUserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Upper

from . import clock
from .crypto import blind_index
from .fields import EncryptedBinaryField, EncryptedTextField


class Department(models.Model):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return self.name


class Programme(models.Model):
    """Programmes are separate from departments; a course may be shared across multiple programmes."""

    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=160)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="programmes")
    is_active = models.BooleanField(default=True)
    academic_year = models.CharField(max_length=9, default="2026/27")
    source_url = models.URLField(max_length=500, blank=True, default="")

    class Meta:
        ordering = ["department__code", "code"]

    def __str__(self):
        return self.name


class UserManager(DjangoUserManager):
    def _create_user(self, username, email, password, **extra_fields):
        username = User.normalized_username(username)
        return super()._create_user(username, email, password, **extra_fields)

    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields["role"] = "ADMIN"
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    class Role(models.TextChoices):
        STUDENT = "STUDENT", "Student"
        TEACHER = "TEACHER", "Teacher"
        OTHER = "OTHER", "Other"
        ADMIN = "ADMIN", "Administrator"

    role = models.CharField(max_length=12, choices=Role.choices, default=Role.STUDENT)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, null=True, blank=True)
    programme = models.ForeignKey(Programme, on_delete=models.PROTECT, null=True, blank=True)
    must_change_password = models.BooleanField(default=False)
    display_name = EncryptedTextField(blank=True, default="")
    email = EncryptedTextField(blank=True, default="")
    email_lookup = models.CharField(max_length=64, unique=True, null=True, editable=False)
    password = EncryptedTextField()
    card_digest = models.CharField(max_length=64, blank=True, default="", editable=False)
    version = models.PositiveIntegerField(default=1)
    suspended_until = models.DateTimeField(null=True, blank=True, db_index=True)
    suspension_started_at = models.DateTimeField(null=True, blank=True)
    penalty_reset_at = models.DateTimeField(null=True, blank=True)
    objects = UserManager()

    class Meta(AbstractUser.Meta):
        constraints = [
            models.CheckConstraint(condition=Q(version__gte=1), name="user_version_positive"),
            models.UniqueConstraint(Upper("username"), name="user_username_ci_unique"),
        ]

    @staticmethod
    def normalized_username(value):
        if not isinstance(value, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,149}", value.strip(), re.ASCII
        ):
            raise ValidationError(
                "Use a university ID containing letters, digits, dots, underscores or hyphens."
            )
        return value.strip().casefold()

    def clean(self):
        super().clean()
        self.username = self.normalized_username(self.username)

    def save(self, *args, **kwargs):
        self.username = self.normalized_username(self.username)
        update_fields = kwargs.get("update_fields")
        if update_fields is None or "email" in update_fields:
            self.email = (self.email or "").strip().casefold()
            self.email_lookup = blind_index(self.email, "email") if self.email else None
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | {"email_lookup"}
        return super().save(*args, **kwargs)


class Resource(models.Model):
    class Type(models.TextChoices):
        STUDY_ROOM = "STUDY_ROOM", "Study room"
        COMPUTER_LAB = "COMPUTER_LAB", "Computer lab"
        SPECIALIST_EQUIPMENT = "SPECIALIST_EQUIPMENT", "Specialist equipment"
        ACADEMIC_SUPPORT = "ACADEMIC_SUPPORT", "Academic support session"
        GROUP_WORK = "GROUP_WORK", "Group-work space"
        CLASSROOM = "CLASSROOM", "Classroom"

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        MAINTENANCE = "MAINTENANCE", "Maintenance"
        RETIRED = "RETIRED", "Retired"

    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=160)
    type_code = models.CharField(max_length=30, choices=Type.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, null=True, blank=True)
    capacity = models.PositiveIntegerField(default=1)
    location = models.CharField(max_length=200, blank=True, default="")
    version = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["code"]
        indexes = [models.Index(fields=["type_code", "status", "department"], name="resource_catalog_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(capacity__gte=1), name="resource_capacity_positive"),
            models.CheckConstraint(condition=Q(version__gte=1), name="resource_version_positive"),
            models.CheckConstraint(
                condition=~Q(type_code="SPECIALIST_EQUIPMENT") | Q(department__isnull=False),
                name="specialist_department_required",
            ),
        ]


class Course(models.Model):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=160)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    programmes = models.ManyToManyField(Programme, related_name="courses", blank=True)
    academic_year = models.CharField(max_length=9, default="2026/27")
    source_url = models.URLField(max_length=500, blank=True, default="")

    class Meta:
        ordering = ["code"]
        constraints = [models.CheckConstraint(condition=Q(version__gte=1), name="course_version_positive")]


class Evidence(models.Model):
    owner = models.ForeignKey(User, on_delete=models.PROTECT, related_name="evidence_files")
    filename = EncryptedTextField()
    content_type = models.CharField(max_length=80)
    content = EncryptedBinaryField()
    size = models.PositiveIntegerField()
    created_at = models.DateTimeField(default=clock.now, db_index=True)


class Booking(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending approval"
        CONFIRMED = "CONFIRMED", "Confirmed"
        CHECKED_IN = "CHECKED_IN", "Checked in"
        CANCEL_PENDING = "CANCEL_PENDING", "Cancellation pending"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"
        REJECTED = "REJECTED", "Rejected"

    owner = models.ForeignKey(User, on_delete=models.PROTECT, related_name="bookings")
    resource = models.ForeignKey(Resource, on_delete=models.PROTECT, related_name="bookings")
    course = models.ForeignKey(Course, on_delete=models.PROTECT, null=True, blank=True)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.CONFIRMED)
    reason = EncryptedTextField()
    is_special = models.BooleanField(default=False)
    is_takeover = models.BooleanField(default=False)
    takeover_of = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="takeovers"
    )
    evidence_text = EncryptedTextField(blank=True, default="")
    evidence_url = EncryptedTextField(blank=True, default="")
    evidence = models.ForeignKey(Evidence, on_delete=models.PROTECT, null=True, blank=True)
    checkin_at = models.DateTimeField(null=True, blank=True)
    checkout_at = models.DateTimeField(null=True, blank=True)
    quota_charged = models.BooleanField(default=True)
    cancel_reason = models.CharField(max_length=40, blank=True, default="")
    decision_reason = EncryptedTextField(blank=True, default="")
    decided_by = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="booking_decisions"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=clock.now)
    updated_at = models.DateTimeField(default=clock.now)

    class Meta:
        ordering = ["start_at", "id"]
        indexes = [
            models.Index(
                fields=["resource", "status", "start_at", "end_at"], name="booking_resource_time_idx"
            ),
            models.Index(fields=["owner", "status", "start_at"], name="booking_owner_time_idx"),
            models.Index(fields=["owner", "resource", "start_at", "quota_charged"], name="booking_quota_idx"),
            models.Index(fields=["status", "start_at"], name="booking_sweep_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(end_at__gt=F("start_at")), name="booking_time_positive"),
            models.CheckConstraint(condition=Q(version__gte=1), name="booking_version_positive"),
            models.CheckConstraint(
                condition=Q(checkout_at__isnull=True) | Q(checkin_at__isnull=False),
                name="checkout_requires_checkin",
            ),
            models.CheckConstraint(
                condition=Q(checkout_at__isnull=True) | Q(checkout_at__gte=F("checkin_at")),
                name="checkout_after_checkin",
            ),
        ]


class NoShow(models.Model):
    booking = models.OneToOneField(Booking, on_delete=models.PROTECT, related_name="no_show")
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="no_shows")
    occurred_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="revoked_no_shows"
    )
    revocation_reason = EncryptedTextField(blank=True, default="")

    class Meta:
        indexes = [models.Index(fields=["user", "occurred_at"], name="no_show_count_idx")]


class AuditEvent(models.Model):
    actor = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="audit_events"
    )
    action = models.CharField(max_length=60)
    entity = models.CharField(max_length=40)
    entity_id = models.CharField(max_length=40)
    metadata = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=clock.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class Notification(models.Model):
    owner = models.ForeignKey(User, on_delete=models.PROTECT, related_name="notifications")
    event_key = models.CharField(max_length=100, unique=True)
    kind = models.CharField(max_length=40)
    message = EncryptedTextField()
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=clock.now)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["owner", "read_at", "created_at"], name="notification_inbox_idx")]


class IdempotencyRecord(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="idempotency_records")
    key_digest = models.CharField(max_length=64)
    request_digest = models.CharField(max_length=64)
    response = EncryptedTextField()
    status_code = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(default=clock.now, db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "key_digest"], name="idempotency_owner_key_unique")
        ]
