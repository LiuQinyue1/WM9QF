"""Bulk import of students: perform a comprehensive pre-check first, followed by an atomic write operation; temporary passwords are written only to the newly created private delivery files."""

import csv
import os
import re
import secrets
import subprocess
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from booking.accounts import validate_account
from booking.audit_logging import logged_command
from booking.crypto import blind_index
from booking.errors import AppError
from booking.models import AuditEvent, Department, Programme, User
from booking.observability import capture_context, emit_event

REQUIRED_COLUMNS = {"school_id", "user_name", "email_address", "department_code", "programme_code"}
ALLOWED_COLUMNS = REQUIRED_COLUMNS | {"card_id"}
MAX_ROWS = 10000
MAX_BYTES = 10 * 1024 * 1024
ERROR_LIMIT = 30


def restrict_credentials_access(path):
    """Set the empty new file private before writing any temporary passwords."""
    if os.name != "nt":
        os.chmod(path, 0o600)
        return
    identity = subprocess.run(
        ["whoami", "/user", "/fo", "csv", "/nh"], check=True,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    sid = next(csv.reader(identity.stdout.splitlines()))[-1].strip()
    if re.fullmatch(r"S-1-(?:\d+-)+\d+", sid) is None:
        raise OSError("Unable to identify the current Windows account.")
    subprocess.run(
        ["icacls", str(path), "/inheritance:r", "/grant:r", f"*{sid}:(F)"],
        check=True, capture_output=True, timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def read_rows(filename):
    path = Path(filename).expanduser().resolve()
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise CommandError("Provide a UTF-8 CSV file no larger than 10 MiB.")
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            header = reader.fieldnames or []
            if len(header) != len(set(header)) or set(header) - ALLOWED_COLUMNS or REQUIRED_COLUMNS - set(header):
                raise CommandError(
                    "CSV headers must contain school_id,user_name,email_address,department_code,programme_code; "
                    "card_id is optional. Duplicate or unknown headers are not allowed."
                )
            rows = []
            for row in reader:
                line = reader.line_num
                if None in row or any(value is None for value in row.values()):
                    raise CommandError(f"CSV row ending at line {line} has the wrong number of columns.")
                if not any(value.strip() for value in row.values()):
                    continue
                rows.append((line, row))
                if len(rows) > MAX_ROWS:
                    raise CommandError(f"A single import is limited to {MAX_ROWS} students; split larger files.")
    except (OSError, UnicodeError, csv.Error) as error:
        raise CommandError("Unable to read the CSV; use UTF-8 with valid quoting and accessible file permissions.") from error
    if not rows:
        raise CommandError("The CSV contains no student rows.")
    return path, rows


def prepare_students(rows):
    """Perform a full validation of all rows; do not generate passwords, hash passwords, or write to the database."""
    departments = {item.code.upper(): item for item in Department.objects.all()}
    programmes = {item.code.upper(): item for item in Programme.objects.select_related("department")}
    seen_users, seen_emails, seen_cards = set(), set(), set()
    drafts, errors = [], []
    for line, row in rows:
        try:
            department = departments.get(row["department_code"].strip().upper())
            programme = programmes.get(row["programme_code"].strip().upper())
            if department is None:
                raise AppError(422, "DEPARTMENT_NOT_FOUND", "Department code does not exist.")
            if programme is None:
                raise AppError(422, "PROGRAMME_NOT_FOUND", "Programme code does not exist.")
            user = User(
                username=row["school_id"].strip(), display_name=row["user_name"].strip(),
                email=row["email_address"].strip(), role="STUDENT", department=department,
                programme=programme, is_active=True, is_staff=False, is_superuser=False,
            )
            card_id = row.get("card_id", "").strip() or f"CARD-{user.username.casefold()}"
            validate_account(
                user, card_id=card_id, require_programme=True, force_password_change=True
            )
            email_lookup = blind_index(user.email, "email")
            if user.username in seen_users:
                raise AppError(422, "DUPLICATE_USERNAME", "Duplicate university username in this CSV.")
            if email_lookup in seen_emails:
                raise AppError(422, "DUPLICATE_EMAIL", "Duplicate email address in this CSV.")
            if user.card_digest in seen_cards or User.objects.filter(card_digest=user.card_digest).exists():
                raise AppError(422, "DUPLICATE_CARD", "Card identifier is already assigned.")
            seen_users.add(user.username)
            seen_emails.add(email_lookup)
            seen_cards.add(user.card_digest)
            drafts.append((line, user, card_id))
        except AppError as error:
            errors.append(f"Line {line}: {error.message}")
    if errors:
        shown = "\n".join(errors[:ERROR_LIMIT])
        extra = f"\n{len(errors) - ERROR_LIMIT} additional invalid rows omitted." if len(errors) > ERROR_LIMIT else ""
        raise CommandError(f"Import validation failed ({len(errors)} invalid rows). No accounts were written.\n{shown}{extra}")
    return drafts


class Command(BaseCommand):
    help = "Validate/import students from UTF-8 CSV; generate separate temporary passwords and require first-login change."

    def add_arguments(self, parser):
        parser.add_argument("csv_file")
        parser.add_argument("--dry-run", action="store_true", help="Validate all rows without writing accounts or passwords.")
        parser.add_argument("--credentials-output", help="New private CSV for temporary credentials; required for a real import.")
        parser.add_argument(
            "--batch-size", type=int, default=200,
            help="Processing chunk size (1-1000); the whole import remains one database transaction.",
        )

    @logged_command("import_students")
    def handle(self, *args, **options):
        batch_size = options["batch_size"]
        if not 1 <= batch_size <= 1000:
            raise CommandError("--batch-size must be between 1 and 1000.")
        source, rows = read_rows(options["csv_file"])
        drafts = prepare_students(rows)
        if options["dry_run"]:
            emit_event(
                "students.import.validated", category="audit", command="import_students",
                count=len(drafts), outcome="success",
            )
            self.stdout.write(self.style.SUCCESS(
                f"Dry run passed: {len(drafts)} students validated. No accounts or credential files were written."
            ))
            return
        if not options["credentials_output"]:
            raise CommandError("A real import requires --credentials-output pointing to a new private CSV file.")
        destination = Path(options["credentials_output"]).expanduser().resolve()
        if destination == source or not destination.parent.is_dir():
            raise CommandError("Choose a new credentials file in an existing, access-controlled directory.")
        if destination.exists():
            raise CommandError("The credentials destination already exists; no accounts were written.")
        created_file = False
        fd = None
        try:
            # Create exclusively; never overwrite. Use POSIX 0600 permissions; on Windows, employ ACLs that restrict access to the current user.
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(destination, flags, 0o600)
            created_file = True
            restrict_credentials_access(destination)
            with transaction.atomic():
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as credentials:
                    fd = None  # Ownership has been transferred to the context manager; close the file before committing.
                    writer = csv.writer(credentials)
                    writer.writerow(["school_id", "temporary_password", "must_change_password"])
                    issued_passwords = set()
                    locked_programmes = {
                        item.pk: item for item in Programme.objects.select_for_update(of=("self",))
                        .select_related("department").filter(pk__in={user.programme_id for _, user, _ in drafts})
                    }
                    for offset in range(0, len(drafts), batch_size):
                        for line, user, card_id in drafts[offset:offset + batch_size]:
                            user.programme = locked_programmes[user.programme_id]
                            # Perform a re-check to prevent a scenario where an account with the same name is created by another process after the initial pre-check.
                            password = "Tmp-" + secrets.token_urlsafe(15)
                            while password in issued_passwords:
                                password = "Tmp-" + secrets.token_urlsafe(15)
                            issued_passwords.add(password)
                            validate_account(
                                user, password=password, card_id=card_id,
                                require_programme=True, force_password_change=True,
                            )
                            if User.objects.filter(card_digest=user.card_digest).exists():
                                raise AppError(409, "DUPLICATE_CARD", f"Card identifier became unavailable at line {line}.")
                            user.save(force_insert=True)
                            AuditEvent.objects.create(
                                action="user.import", entity="user", entity_id=str(user.pk),
                                metadata={"source": "import_students", "must_change_password": True},
                            )
                            writer.writerow([user.username, password, "true"])
                    # The file is first fully written to disk before being committed to the database; in the event of a failure, the entire batch is rolled back and the newly created file is deleted.
                    credentials.flush()
                    os.fsync(credentials.fileno())
        except BaseException as error:
            if fd is not None:
                os.close(fd)
            if created_file:
                try:
                    destination.unlink()
                except OSError:
                    raise CommandError(
                        "Import failed and accounts were rolled back, but the new credentials file could not be removed. "
                        "Securely remove that incomplete file before retrying."
                    ) from error
            if not isinstance(error, Exception):
                raise
            if isinstance(error, AppError):
                raise CommandError(f"Import rolled back: {error.message}") from error
            raise CommandError(
                "Import failed; no accounts were committed. Check destination permissions, disk space or duplicate data."
            ) from error
        log_context, imported_count = capture_context(), len(drafts)
        transaction.on_commit(lambda: emit_event(
            "students.import.completed", category="audit", command="import_students",
            count=imported_count, outcome="success", context=log_context,
        ), robust=True)
        self.stdout.write(self.style.SUCCESS(
            f"Imported {len(drafts)} students. Temporary credentials written to: {destination}. "
            "Each student must change the password at first sign-in."
        ))
