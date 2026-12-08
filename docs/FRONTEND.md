# Campus Booking V2 Frontend Setup & User Guide

This implementation integrates directly with the existing Django V2 backend. The UI is in English, while code comments and documentation were originally written in Chinese. The homepage, static assets, and API are all served by the same Django instance; once started, access the application at `https://localhost:8443/`.

The current runnable working copy is located at:

```text
C:\Users\Thunderobot\Documents\Codex\2026-12-03\new-chat-13\CampusBookingV2_Frontend
```

The development base is located at:

```text
C:\Users\Thunderobot\Music\Desktop\新建文件夹 (3)\WM9QF\assignment\group assignment\CampusBooking_Django_V2_Backend\CampusBookingV2
```

The initial frontend version was built on top of the backend copy above, and the latest updates directly modified the existing codebase inside `CampusBookingV2_Frontend`. This directory already contains the complete frontend and backend; once team members receive the full codebase, they can configure and run it directly without manually merging the frontend. For upgrading an existing database, see [UPDATE_2026-12.md](UPDATE_2026-12.md).

## 1. How to Run

The frontend uses vanilla HTML, CSS, and JavaScript ES modules—no React, Vue, Node.js, npm installation, or frontend build step is required. The browser must open the app through the Django server URL; do not double-click `frontend/index.html` to open it via `file://`.

### If You Can Already Run the V2 Backend

After updating the full codebase, follow the update guide to run migrations and load the course catalogue, then start the server from the project root using your existing interpreter:

```powershell
.\.venv\Scripts\python.exe manage.py runhttps
```

Open:

```text
https://localhost:8443/
```

The terminal may still print `/api/health`, which is the preserved backend health-check endpoint; the frontend entry point is `/` on the same host. When using HTTPS, follow [OPERATIONS.md](OPERATIONS.md) to trust the local certificate.

### First-Time Setup on a Fresh Copy

Run the following commands in PowerShell:

```powershell
Set-Location -LiteralPath 'C:\Users\Thunderobot\Documents\Codex\2026-12-03\new-chat-13\CampusBookingV2_Frontend'
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
```

Initialize demo data **only** if this is an empty development database:

```powershell
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py load_course_catalogue --assign-demo-users
```

Skip `seed_demo` if the database already contains data—do not delete an existing database just to run the frontend. That command will refuse to re-initialise; existing databases must still run `migrate` and `load_course_catalogue --assign-demo-users`. Course loading assigns sample programmes only to explicitly matched demo students and will not guess programmes for real students.

Next, run:

```powershell
.\.venv\Scripts\python.exe manage.py startup_check
.\.venv\Scripts\python.exe manage.py create_local_cert
.\.venv\Scripts\python.exe manage.py runhttps
```

If a local certificate already exists, reuse it according to the original backend instructions. In PyCharm, set the interpreter to `.venv\Scripts\python.exe` inside the project and the working directory to the project root containing `manage.py`. If Python 3.12 is not installed, install a compatible interpreter before creating the virtual environment.

Open a separate terminal to run the existing no-show settlement worker so expired bookings are processed periodically even when no page requests are made:

```powershell
.\.venv\Scripts\python.exe manage.py sweep_bookings --watch --interval 5
```

## 2. Demo Accounts

The following accounts are created by `seed_demo` and are not hardcoded login backdoors in the frontend. They exist only in development databases initialised with demo data.

| Role | Example University ID | Password | Simulated Check-in Card Number |
| --- | --- | --- | --- |
| Student | `student-chem`, `student-cs`, `student-wmg` | `DemoCampus!2026` | `CARD-student-chem`, etc. |
| Teacher | `teacher-chem`, `teacher-cs`, `teacher-wmg` | `DemoCampus!2026` | `CARD-teacher-chem`, etc. |
| Admin | `admin` | `DemoCampus!2026` | Admin role does not automatically grant regular booking eligibility |
| Other | `other` | `DemoCampus!2026` | Booking restricted according to backend role rules |

You can sign in as an admin to inspect maintenance features, then sign out and test resource booking permissions with student or teacher accounts. To view all bookings as an admin, select `All users` under `Scope` on the bookings page.

## 3. Pages and Actions

| Page / Feature | Purpose |
| --- | --- |
| Sign in | Sign in with University ID or email (supports `u5839963`); first-time login with an admin-set password requires changing password first |
| Explore spaces | Filter by resource type, department, or name/code; view resource details and the UTC weekly calendar |
| Book a resource | Enter date, start/end time, reason, and optional course; submit a standard booking or special override request |
| Take over this slot | Take over a released slot provided by the backend; locks the original quoted time slot and takeover ID |
| My bookings | View active bookings; edit, cancel, check in, or check out according to actions permitted by the backend |
| Booking history | View completed, cancelled, and rejected records along with reasons |
| Notifications | Read personal in-app notifications and mark them as read |
| My account | View role, department, programme, suspension status, and no-show records; change your own password |
| Approval requests | Admin view to handle special override requests and legacy cancellation requests predating the upgrade; same-day cancellation requests are no longer created |
| Manage resources | Admin view to create, edit, deactivate/retire, or delete resources |
| People | Admin view to manage accounts, roles, departments, programmes, card numbers, and temporary passwords |
| Course catalogue | Students see only courses in their programme; admins manage courses and their associated programmes |
| Reports | Admin view for booking, attendance, resource demand, and time-slot statistics within a selected UTC date range |
| Attendance | Admin view to inspect no-show records and revoke erroneous entries with a reason |
| Activity log | Admin paginated view of audit events |

Calendar colours distinguish available, booked, in-use, pending-approval, and past slots, accompanied by a text legend. For the current day, only a `Today`/date badge is shown in the date header rather than highlighting the entire column in reserved purple; remaining future slots on the current day are still selectable. A resource's `can_book` flag indicates only that the user's role and the resource status allow booking—it does not guarantee the chosen slot is still free; conflicts, quotas, suspensions, and eligibility are re-validated by the backend upon submission.

Booking actions rely on the backend's `actions` metadata to determine button visibility. Check-in is permitted only for the booking owner and requires entering the simulated card number linked to the account; the time window is evaluated against the server's request receipt time. Admins can manage other users' bookings but cannot check in or check out on another user's behalf.

Under `My account → Change password`, enter the current password, new password, and confirmation. New passwords must be 8–32 characters long; passphrases are permitted and character-class mixing is not enforced, while common passwords, all-numeric strings, whitespace-only strings, values too similar to personal details, and the current password are rejected. Users signing in for the first time after admin account creation, password reset, or CSV import must complete this step and sign in again afterwards. There is no public self-registration for regular accounts; for bulk creation, see [COURSE_SOURCES.md](COURSE_SOURCES.md).

## 4. Time and Business Rules

- All UI displays, calendar calculations, and request submissions are fixed to **UTC+0** and do not follow Windows time zones, browser time zones, or British Summer Time (BST).
- Standard bookings are allowed for today plus the next 6 UTC dates (7 usable calendar days in total), rather than a rolling 168-hour window from the current timestamp.
- Opening hours are 09:00–21:00 UTC daily; start and end times align to 15-minute intervals, with each booking lasting between 15 minutes and 2 hours within the same UTC date.
- Remaining slots on the current day can be booked (e.g., if it is currently 14:12, the earliest selectable start time is 14:15); past slots cannot be selected.
- Bookings outside the standard date window, during a suspension, or utilising a teacher tutoring duration exception require selecting special override approval and providing at least one form of evidence: text, an HTTP/HTTPS link, or an attachment. Overrides cannot bypass role, department, resource status, hard opening hours, quota count, or slot-conflict limits.
- Supported attachments are PDF, PNG, and JPEG files between 1 byte and 2 MiB; the backend still validates file signatures. Evidence is displayed as plain text or downloaded—never executed inline.
- Cancellations are permitted only before the UTC booking date (up to 23:59:59 on the preceding day, and disallowed from 00:00 on the booking date itself—not a 24-hour advance rule). For same-day bookings that have not yet started, only the reason may be edited; the time, resource, and course are locked for both regular users and admins.
- Check-in remains open from 15 minutes before to 15 minutes after the start time. Check-out requires prior check-in, opens at `max(start_time, end_time - 30 minutes)`, and allows late check-out after the booking ends.
- Students can view and associate only active courses within their own programme; students without an assigned programme may submit bookings without a course. Courses provide context for a booking and do not reserve class timetables. Capacity is descriptive metadata—each booking reserves the entire room or resource.

For the full role matrix, quotas, check-in boundaries, no-show suspensions, and override rules, see [RULES.md](RULES.md). Frontend hints do not replace server-side validation.

## 5. Code Structure & Interface Contracts

| File | Responsibility |
| --- | --- |
| `frontend/index.html` | HTML entry point, main container, and module imports |
| `frontend/views.py` | Homepage and static asset allowlist, supporting `DEBUG=False` |
| `frontend/static/core.js` | API client, CSRF handling, idempotent retries, text-node helpers, and UTC formatting |
| `frontend/static/app.js` | Sign-in, navigation, resource filtering, weekly calendar, and shared dialogs |
| `frontend/static/bookings.js` | Bookings, evidence uploads, slot takeovers, check-in/check-out, history, notifications, and profile |
| `frontend/static/admin.js` | Approvals, user management, resources, courses, no-show revocations, reports, and audit logs |
| `frontend/static/styles.css` | English UI styling, weekly calendar, and mobile layout |
| `config/urls.py` | Registers `/` and `/assets/` routes ahead of existing API routes |
| `booking/middleware.py` | Configures same-origin script/style CSP exclusively for trusted HTML entry points while preserving existing API restrictions |
| `tests/test_frontend.py` | Tests for homepage, static assets, access boundaries, and real API session flows |
| `tests/frontend_core.test.mjs` | Tests for API client retries, CSRF, version handling, and UTC formatting |

`ApiClient` sends requests exclusively to same-origin `/api/` paths using session cookies. It fetches a CSRF token prior to sign-in, updates the rotated token after sign-in, and attaches `X-CSRF-Token` to write operations. This update adds the password-change endpoint, programme fields, and booking action restriction metadata; see [API.md](API.md).

Write requests include an `Idempotency-Key`. Within the same page session, verbatim retries after network errors or transient service failures preserve the original idempotency key, request payload, and version number; duplicate requests triggered by double-clicks share the in-flight promise. If the outcome remains unconfirmed, the UI displays an error rather than claiming success. Pending operations are tracked in current-page memory and are cleared on page refresh; in that event, check the bookings or admin list to verify the state before resubmitting.

Updates, cancellations, approvals, and check-in/check-out operations pass the read `version`. Upon receiving `409 STALE_VERSION`, the UI closes the form and refreshes the list so the user can review the latest data before retrying; the frontend never automatically overwrites using the newer version. Resource edits submit only modified fields so that renaming a resource does not trigger backend occupancy checks due to unchanged type, status, or department fields.

Resource names, reasons, evidence, and audit entries are inserted into the DOM via text nodes rather than parsed as HTML. Admin navigation items are hidden for regular users, while true access control is enforced by every backend endpoint.

## 6. Full Code Delivery & Existing Database Upgrade

Deliver the entire frontend-and-backend codebase directory; team members recreate their own `.venv` with no frontend build or Git steps required. Existing deployments must retain their original database, secret keys, and certificates—do not replace them with a blank database or run `seed_demo`.

This release includes database migrations for programme associations and account security fields. Stop both the web server and the sweep worker, run `migrate`, `load_course_catalogue --assign-demo-users`, and `startup_check` in the directory containing `manage.py`, and then restart both processes; see [UPDATE_2026-12.md](UPDATE_2026-12.md) for copy-pasteable commands. Real students' programmes should be configured by an admin under `People`.

Open the homepage and sign in with an existing account; press `Ctrl+F5` if the browser still serves cached assets. Legacy instructions that involved copying only frontend files without running migrations do not apply to this update.

## 7. Validation Scope & Current Boundaries

New automated checks cover homepage and static asset hosting, CSP distinctions between HTML and API responses, static path allowlisting, real-session login/booking/check-in/check-out/history/logout flows, and API client retry/versioning behaviour. These verify defined boundaries and do not replace full manual click-through and visual acceptance testing in a real browser.

This update adds tests for programme permissions, account password changes, booking date boundaries, check-out windows, and calendar states. For historical frontend validation records, see [FRONTEND_VALIDATION.md](FRONTEND_VALIDATION.md) (older test counts there do not reflect the current totals). Automated tests do not constitute official W3C validation, screen reader testing, or full browser visual acceptance; actual execution results should be taken from the current version's test output.

Existing backend capability boundaries still apply: university accounts are managed by admins without Warwick SSO integration; check-in card numbers simulate card-reader input without physical hardware; notifications are stored in-app without sending real emails. Local SQLite is suitable for course demonstrations; for production deployment requirements and PostgreSQL/Redis configuration, see [OPERATIONS.md](OPERATIONS.md). Resource metrics in reports represent booking counts and must not be interpreted as physical space occupancy percentages.

## 8. HTML Semantics & Accessibility Checks

The UI was built using standard HTML elements and accessibility semantics, and the relevant source code was reviewed; this does not equate to W3C certification or a completed site-wide WCAG compliance audit.

| Implemented / Checked Item | Details |
| --- | --- |
| Document foundation | HTML5 doctype, `lang="en"`, UTF-8, viewport meta tag, and page title |
| Form labels | Shared `field()` helper generates unique IDs for labelable controls and links them explicitly via `<label for>`; search and filter inputs have accessible names |
| Standard interactive elements | Actions use native `<button>`, links, forms, `<select>`, and `<dialog>` elements rather than styled plain text |
| Admin tables | Use `<caption>`, `<thead>`, `<tbody>`, and `<th scope="col">`; horizontal scroll containers are keyboard-focusable and named |
| Heading hierarchy | Every standard admin page starts with `h1`; report sections use `h2`; empty states use emphasised text instead of skipping to `h3` for styling |
| Loading & feedback | Pagination status uses `role="status"` / `aria-live`; active requests set `aria-busy`; errors provide text descriptions and retry actions |
| Status representation | Status badges contain explicit text rather than relying solely on colour; report bars show both labels and exact counts, and `<meter>` elements have accessible names |
| Dialogs | Use native `<dialog>` elements with named close/cancel/submit buttons and attempt to return focus to the trigger control on close; duplicate submissions are blocked while in flight |
| User content | Data is rendered as plain text; evidence links are restricted to HTTP/HTTPS; attachments use download links |

JavaScript files in this module have passed syntax checks. Automated tests for page hosting and API flows verify security and request behaviour, not every dynamic DOM state, screen reader announcement, or visual contrast ratio. W3C markup validation, step-by-step keyboard navigation, focus visibility, zoom/narrow-screen layouts, per-state colour contrast, and assistive technology experiences must be verified separately against the running pages. Uncompleted checks must not be reported as "full WCAG 2.2 AA compliance" or "fully W3C validated."