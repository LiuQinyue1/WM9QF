# API Integration Guide

Endpoints do not use trailing slashes, JSON uses UTF-8 encoding, and all timestamps are UTC Unix integer seconds. Cross-origin write requests from browsers are disallowed; the frontend and API must share the same origin. In this project, Django serves the English frontend at `/` and allowlisted static files at `/assets/`, while pages connect to the endpoints below via `/api/`. When using a reverse proxy, preserve the same-origin relationship across these three paths. This project does not use Django Admin HTML pages; all administrative interfaces are implemented via the JSON API. For runtime, page, and merge instructions, see [FRONTEND.md](FRONTEND.md).

## Request and Response Conventions

Success: `{"data": ...}`; failure: `{"error":{"code":"...","message":"..."}}`. List endpoints return `data.items` and `data.next_offset` (default limit: 50, maximum: 100); pass `offset=next_offset` to fetch subsequent pages. Empty queries return an empty list.

All business write operations must include `Content-Type: application/json`, the session cookie, `X-CSRF-Token`, and `Idempotency-Key`. Sign-in, sign-out, and self password-change endpoints do not require an idempotency key, though they still require a CSRF token. An idempotency key must be 8–128 visible ASCII characters (UUIDs are recommended); each new operation by the same user must use a fresh key. Retrying with the same key, path, and identical payload returns the original response along with the header `Idempotency-Replayed: true`; sending a different payload with the same key returns `409`. JSON key ordering does not affect payload equality checks, whereas string casing and whitespace are preserved as significant.

Updating an existing record requires `version`. The client must submit the version it read; submitting a stale version returns `409 STALE_VERSION`, in which case the client should re-fetch the record and let the user resolve the conflict rather than automatically overwriting it. Idempotent retries must reuse the original payload and original version rather than updating to a newer version. For idempotency receipt retention periods and cleanup, see `OPERATIONS.md`; do not treat old keys as permanent unique identifiers beyond the retention window.

## Typical Flow

The browser JavaScript below demonstrates API calls only and does not render any UI. Run this on a same-origin frontend page:

```javascript
let csrf = (await (await fetch('/api/auth/csrf', {
  credentials: 'same-origin'
})).json()).data.csrf_token;

const login = await fetch('/api/auth/login', {
  method: 'POST', credentials: 'same-origin',
  headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
  body: JSON.stringify({ identifier: 'student-chem', password: 'DemoCampus!2026' })
});
const session = await login.json();
if (!login.ok) throw new Error(session.error.message);
csrf = session.data.csrf_token; // Sign-in rotates the session and CSRF token; must update.

const createKey = crypto.randomUUID();
const tomorrow = new Date();
tomorrow.setUTCDate(tomorrow.getUTCDate() + 1);
tomorrow.setUTCHours(10, 0, 0, 0);
const payload = {
  resource_id: 1,
  start_at: Math.floor(tomorrow.getTime() / 1000),
  end_at: Math.floor(tomorrow.getTime() / 1000) + 3600,
  booking_reason: 'Individual study for the group assignment'
};
const response = await fetch('/api/bookings', {
  method: 'POST', credentials: 'same-origin',
  headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf,
             'Idempotency-Key': createKey },
  body: JSON.stringify(payload)
});
const result = await response.json();
if (!response.ok) throw new Error(result.error.message);
// Retain result.data.booking_id and version; retry with the original createKey/payload on network failure.
```

Resource IDs must be fetched from `/api/resources`; the sample ID `1` applies only to an empty database initialised with demo data. `crypto.randomUUID()` requires a secure context—use HTTPS.

## Routes

| Method & Path | Permissions / Purpose |
| --- | --- |
| GET `/api/health` | Basic database connectivity check; does not expose version info or secrets |
| GET `/api/public-config` | Public constants including UTC settings, grid intervals, and windows |
| GET `/api/auth/csrf` | Initialises a session and retrieves a CSRF token |
| POST `/api/auth/login` | `{identifier,password}`; `identifier` is a university ID or email address |
| GET `/api/auth/me` | Current account details, active CSRF token, and suspension timestamp |
| POST `/api/auth/logout` | Signs out of the current session |
| POST `/api/auth/change-password` | Self-service password change `{current_password,new_password,confirm_password}`; requires re-authentication on success |
| GET `/api/catalog` | Departments, roles, resource types, and currently visible `programmes` |
| GET `/api/resources[/{id}]` | Signed-in users view resources; students cannot see teaching-only resources |
| POST/PATCH/DELETE `/api/resources[/{id}]` | Admin create/update/delete; resources with historical references cannot be hard-deleted |
| GET `/api/bookings[/{id}]` | User's own booking details/list; admins can query all bookings |
| POST `/api/bookings` | User's own standard booking, special override request, or slot takeover |
| PATCH `/api/bookings/{id}` | Edit an editable upcoming booking |
| DELETE `/api/bookings/{id}` | Equivalent to the cancel action |
| POST `/api/bookings/{id}/cancel` | `{version}`; permitted only before the UTC booking date; rejected on the booking date itself and no longer routed for approval |
| POST `/api/bookings/{id}/check-in` | `{version,card_id}`; booking owner only; evaluated against server time |
| POST `/api/bookings/{id}/check-out` | `{version}`; checked-in booking owner only; opens from `max(start_at,end_at−1800)` |
| GET `/api/approvals` | Admin pending approvals list |
| POST `/api/bookings/{id}/decision` | Admin `{version,decision,reason}`, where `decision` is `APPROVE` or `REJECT` |
| GET `/api/no-shows` | User's own no-show records; admins see all |
| POST `/api/no-shows/{id}/revoke` | Admin `{reason}`; revokes an erroneous no-show record; idempotent on repeat calls; does not restore the old booking |
| GET `/api/notifications` | User's own in-app notifications only |
| POST `/api/notifications/{id}/read` | `{version}` marks the user's own notification as read |
| POST `/api/evidence` | Uploads the user's own evidence attachment and returns `evidence_id` |
| GET `/api/evidence/{id}` | Downloadable only by the attachment owner or an admin; inline execution is prohibited |
| GET/POST/PATCH/DELETE `/api/users[/{id}]` | Admin user CRUD; cannot delete oneself or remove the last active admin |
| GET/POST/PATCH/DELETE `/api/courses[/{id}]` | Students read courses in their programme; teachers read by programme/department; admins read/write all |
| GET `/api/calendar` | Resource occupancy and takeover slots; other users' reasons and identities are omitted |
| GET `/api/analytics` | Admin totals for users/resources, booking counts, underutilised resources, peak hours, and daily statistics |
| GET `/api/audit` | Admin paginated audit log |
| Any `/api/course-sessions[/{id}]` | Returns `410`; timetable occupancy has been removed |

Square brackets in paths indicate list vs. detail routes and are not literal URL characters. Use the list path for `POST` creation and the detail path for `PATCH`/`DELETE`. Unsupported HTTP methods return `405`.

University IDs are strings supporting formats like `u5839963` as well as existing demo usernames—not solely numeric student numbers. User objects now include `programme_id,programme_code,programme_name,must_change_password`, with programme fields set to `null` when unassigned. Accounts created/reset by an admin or imported via CSV must change their password first; while `must_change_password=true`, standard business endpoints return `403 PASSWORD_CHANGE_REQUIRED`.

New passwords must be 8–32 characters long; common passwords, all-numeric strings, whitespace-only strings, values too similar to personal details, and the current password are rejected, while character-class mixing is not enforced. On success, the endpoint returns `{"data":{"password_changed":true,"reauthenticate":true}}`; the current and any other active sessions are invalidated, and the frontend should return to the sign-in page and fetch a new CSRF token. Failed attempts must not clear the user's current session.

## Booking Fields, Queries, and Statuses

Required fields for creation: `resource_id`, `start_at`, `end_at`, and `booking_reason`; optional fields: `course_id`, `is_special`, `evidence_text`, `evidence_url`, `evidence_id`, and `takeover_of`. Special override requests (`is_special=true`) require at least one form of evidence; `booking_reason` may be up to 1,000 characters, `evidence_text` up to 4,000 characters, and `evidence_url` up to 2,048 characters. Only HTTP/HTTPS URLs are accepted, and the server does not fetch external URLs.

Prior to the UTC booking date, standard upcoming bookings may `PATCH` `resource_id/start_at/end_at/booking_reason/course_id` along with `version`. Once the UTC booking date arrives (and before the booking starts), only `version` and `booking_reason` may be submitted; do not re-submit unchanged time, resource, or course fields. The resource and time slot of an approved special booking cannot be edited directly; cancelling and re-submitting remains subject to the cancellation deadline. Takeover bookings cannot be edited. Any modification re-validates eligibility, resource status, time slots, quotas, and conflicts.

When creating or editing a booking, `course_id` must belong to the active courses within the booking owner's programme; admins editing another user's booking are validated against the booking owner's programme as well. Students without an assigned programme may omit `course_id` but cannot submit a course ID belonging to another programme. Standard bookings still support remaining future slots on the current day (e.g., at 14:12, the earliest selectable slot is 14:15); clients cannot submit a custom current timestamp to bypass server checks.

| Query | Parameters |
| --- | --- |
| resources | `q,type_code,department_id,status,limit,offset` |
| bookings | `history=0/1,scope=mine/all,status,limit,offset`; `all` is Admin-only |
| users | `q` (university ID prefix), `limit,offset`; fuzzy search is not performed on encrypted emails |
| calendar | Required: `resource_id,start_at,end_at` (maximum range: 31 days) |
| analytics | Optional: `start_at,end_at` (defaults to the last 30 days; maximum range: 366 days) |
| Other lists | `limit,offset` |

Booking responses include `booking_status`, `version`, `checkin_at`, `checkout_at`, `quota_charged`, `is_special`, `is_takeover`, `cancel_reason`, approval reason, and frontend reference hints under `actions`. Newly added fields include `checkout_available_at` (UTC Unix seconds), `time_editable`, and `reason_only_edit`. On the booking date itself, `cancel` is omitted from `actions`; if the booking has not yet started and reason edits are allowed, `edit` is still returned with `time_editable=false` and `reason_only_edit=true`; the check-out action appears only once checked in and once the check-out window has opened. Final actionability is always enforced by real-time server checks.

| Status | Occupies Booking Slot | Meaning |
| --- | --- | --- |
| PENDING | Yes | Special override booking awaiting approval |
| CONFIRMED | Yes | Confirmed and awaiting check-in |
| CHECKED_IN | Yes | Checked in and awaiting check-out |
| CANCEL_PENDING | Yes | Legacy cancellation request predating the upgrade; preserved for approval and no-show deferral, no longer newly created |
| COMPLETED | No | Checked out and moved to history |
| CANCELLED | No | Voluntarily cancelled, cancellation approved, no-show, or cancelled due to suspension |
| REJECTED | No | Special override booking rejected |

A resource's `denial_reason` explains why the current role/department or resource status blocks booking; `can_book` is not a real-time guarantee for a specific time slot, as suspensions, quotas, and conflicts are still checked upon submission.

The calendar endpoint returns occupied events; the frontend computes free slots across the 15-minute UTC grid from 09:00 to 21:00. Other users' bookings expose only time and status—never the owner, reason, or evidence; `occupied_now` indicates an active check-in that has not yet checked out and may extend past the original end time.

`data.takeover_offers` lists available takeover intervals, each containing `takeover_of,start_at,end_at,requires_special` without revealing the original booker. To take over a slot, submit a new booking passing the offer's exact `takeover_of`, `start_at`, `end_at`, and `resource_id` along with your own reason; if `requires_special=true`, special approval and evidence are also required. Offers are aligned to the next 15-minute boundary from the server's current time and may expire before submission—re-fetch the calendar if a conflict occurs. Users cannot take over their own no-show or cancelled bookings to bypass quota limits.

## Admin Writes & Evidence

User creation fields: `school_id,user_name,email_address,password,role,department_id,programme_id,card_id,is_active`. The first five fields are required; `STUDENT` and `TEACHER` accounts also require a department, and newly created `STUDENT` accounts must specify a valid programme within that department. University IDs may contain only ASCII letters, digits, dots, underscores, and hyphens, starting with a letter or digit; they are stored in lowercase and cannot be changed after creation. Valid API role values are `STUDENT`, `TEACHER`, `OTHER`, and `ADMIN`. Updates require `version`; setting a new password via admin forces the user to change their password on next login and cannot be bypassed by passing `must_change_password=false`. Passwords, hashes, and card digests are never returned.

Resource creation fields: `resource_code,resource_name,type_code,resource_status,department_id,capacity,location`. `code`, `name`, and `type` are required; `SPECIALIST_EQUIPMENT` must be bound to a department. Valid `type_code` values correspond to the API constants in `RULES.md`; valid `resource_status` values are `ACTIVE`, `MAINTENANCE`, and `RETIRED`. A resource's type, department, or availability status cannot be changed while active bookings exist—handle active bookings first; historical records are preserved.

Course fields: `course_code,course_name,is_active,programme_ids`, where programme associations use an array of IDs. Responses include `programme_ids` and `programme_names`. Student list and detail permissions are equally constrained by programme; requesting detail for a hidden course returns `404`. Deleting a user, resource, or course with protected historical references returns `409`; deactivate users, retire resources, or deactivate courses instead.

Bulk student imports are performed via a local management command rather than a public registration endpoint; see [COURSE_SOURCES.md](COURSE_SOURCES.md) for CSV columns and CLI usage.

Evidence upload payload: `{"filename":"proof.pdf","content_base64":"..."}`. Supported formats are PDF, PNG, and JPEG with matching file extensions and magic-byte signatures, and decoded sizes between 1 byte and 2 MiB. Attachments are stored and downloaded only—never executed, rendered, or fetched externally. Magic-byte validation is not a substitute for antivirus scanning; production deployments must integrate malware scanning and quarantine workflows.

## Common Errors

| HTTP | Example `code` | Frontend Handling |
| --- | --- | --- |
| 401 | `AUTH_REQUIRED`, `INVALID_CREDENTIALS` | Sign in or re-authenticate; do not reveal whether an account exists |
| 403 | `CSRF_FAILED` | Re-fetch CSRF token; adopt the rotated token after sign-in |
| 403 | `PASSWORD_CHANGE_REQUIRED`, `CURRENT_PASSWORD_INCORRECT` | Complete self password change first, or correct the current password |
| 403 | `RESOURCE_ACCESS_DENIED`, `DAILY_RESOURCE_LIMIT` | Explain hard policy rules; special overrides cannot bypass these |
| 403 | `BOOKING_SUSPENDED`, `OUTSIDE_BOOKING_WINDOW`, `SPECIAL_APPROVAL_REQUIRED` | Allow submitting a special override reason and evidence if all other hard rules pass |
| 404 | `NOT_FOUND` | Resource does not exist or is invisible to the current user; avoid enumerating others' objects |
| 409 | `STALE_VERSION`, `IDEMPOTENCY_CONFLICT`, `RESOURCE_CONFLICT`, `PERSONAL_CONFLICT` | Re-fetch latest data and resolve conflicts; never force-overwrite |
| 409 | `CANCELLATION_DEADLINE_PASSED`, `SAME_DAY_CHANGE_FORBIDDEN` | Cannot cancel or edit time/resource/course on the booking date; only reason edits are allowed before start |
| 409 | `CHECKOUT_WINDOW_CLOSED` | Wait until `checkout_available_at` before checking out |
| 422 | `INVALID_PASSWORD`, `PASSWORD_UNCHANGED`, `PASSWORD_CONFIRMATION_MISMATCH` | Re-enter according to password policy and ensure both new password entries match |
| 413 / 415 / 422 | `BODY_TOO_LARGE`, `JSON_REQUIRED`, `INVALID_INPUT`, etc. | Fix payload size, content type, required fields, or time slot values |
| 429 | `RATE_LIMITED` | Pause requests and retry according to `Retry-After` and error guidance |
| 503 | `DATABASE_BUSY`, `RATE_LIMIT_UNAVAILABLE` | Use exponential backoff; preserve the original idempotency key and payload on business retries |

`500` indicates an unexpected server error and returns only a generic message while recording controlled logs on the server. Clients never receive SQL statements, internal paths, secrets, passwords, or stack traces. For actual test results, see `VALIDATION.md`.