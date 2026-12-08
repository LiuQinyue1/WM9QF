# Campus Booking V2 — Django Backend with English Frontend

A JSON API for resource booking, permissions, approvals, check-in/check-out, absence suspension, and administrative reporting, integrated with a same-origin English frontend.

The user interface and API error messages are in English. Business rules have been finalised according to the agreed specification. See docs/RULES.md for the detailed rule and conflict matrix.

The current CampusBookingV2_Frontend package contains both backend and frontend components and can be run directly without additional integration. For existing deployments, follow docs/UPDATE_2026-12.md to perform migrations and load the course catalogue. Do not reinitialise the database.

## Local Setup (Windows PowerShell / PyCharm)

Requires Python 3.12.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py load_course_catalogue --assign-demo-users
.\.venv\Scripts\python.exe manage.py startup_check
.\.venv\Scripts\python.exe manage.py create_local_cert
.\.venv\Scripts\python.exe manage.py runhttps
```

If `py -3.12` is unavailable, install Python 3.12 or use another compatible interpreter. For PyCharm select `.venv\Scripts\python.exe` as the interpreter. Linux/macOS users should use `.venv/bin/python`.

Frontend URL: https://localhost:8443/

Health endpoint: https://localhost:8443/api/health

Trust the locally generated certificate according to docs/OPERATIONS.md. Do not disable certificate validation when testing TLS.

Start the absence-processing worker in another terminal:

```powershell
.\.venv\Scripts\python.exe manage.py sweep_bookings --watch --interval 5
```

## Demo Data

`seed_demo` is intended only for an empty development database.

| Item | Quantity / Example |
|------|------|
| Study Rooms / Computer Labs | 12 / 6 |
| Specialist Equipment | 8 (2 each for CHEM, PHYS, ENG and WMG) |
| Academic Support / Group-work / Classroom | 4 / 6 / 4 |
| Administrator / Other Role | admin / other |
| Students / Staff | student-chem, teacher-chem and examples for cs, eng, math, phys, wmg and business |
| Demo Password | DemoCampus!2026 |
| Demo ID Cards | CARD-student-chem etc. | means CARD-<username>

## Frontend Features

Standard users can search and filter resources, view the UTC weekly calendar, submit bookings and special requests, upload evidence, take over released slots, view current and historical bookings, check in/out, and read notifications.

Administrators can approve requests, manage resources, accounts and courses, view all bookings, revoke absence penalties, and access reporting and audit pages.

Users may log in with either a university identifier or email address. Accounts are created in the People section. Bulk student creation is supported through CSV import.

Passwords are changed through My Account → Change Password. Passwords must be 8-32 characters and cannot be common, numeric-only, too similar to personal information, or the same as the current password.

## API Integration

Obtain a session and token via `GET /api/auth/csrf`, then send `X-CSRF-Token` when logging in. Successful login returns a new token. All write operations require a unique `Idempotency-Key`. Updates, cancellations, approvals, check-ins and check-outs must include the current version.

All timestamps are UTC Unix epoch seconds. The frontend always displays and submits UTC values.

## Project Structure

- booking/models.py - data models, constraints and indexes
- booking/policy.py - UTC booking rules and eligibility
- booking/services.py - booking, approval, attendance and penalty workflows
- booking/service_helpers.py - transactional validation and locking
- booking/api.py - JSON APIs, administration, calendars and reports
- booking/middleware.py - CSRF, rate limiting and security responses
- booking/idempotency.py - idempotent transaction receipts
- booking/crypto.py - encryption and searchable digests
- booking/management/ - scheduled jobs, startup checks and utilities
- frontend/index.html - frontend entry point
- frontend/views.py - frontend routing and static assets
- frontend/static/ - UI modules, admin modules, API client and styling
- config/ - Django configuration
- scripts/ - operations and performance testing tools
- tests/ - business rule, API, security and concurrency tests
- deploy/ - PostgreSQL, Redis, Gunicorn and Caddy deployment configuration

## Testing

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe run_tests.py
```

Additional checks:

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test tests
```

SQLite skips PostgreSQL-specific concurrency tests. Configure DATABASE_URL and REDIS_URL to run the full test suite.

## Deployment and Migration

Production requires PostgreSQL, Redis, explicit encryption keys and HTTPS. Sensitive fields are encrypted and passwords are protected with salted Argon2 hashes.

See:
- docs/SECURITY.md
- docs/OPERATIONS.md
- docs/SERVER_LOGGING.md
- docs/VALIDATION.md
- docs/PERFORMANCE.md

Legacy data should be exported, mapped to the new schema, validated and imported using dedicated migration scripts. Password hashes may be migrated, but original passwords cannot be recovered from hashes.

University SSO and physical card-reader integration are not yet implemented. Notifications are stored within the system and are not delivered as real emails.
