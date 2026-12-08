# Security Implementation & Deployment Boundaries

This project organises authentication, input validation, authorisation, and data protection around foundational OWASP practices and includes corresponding regression tests. It has not undergone third-party penetration testing or formal compliance certification; configuration files and unit tests must not be equated with a securely deployed production system.

## Authentication, Passwords, and Authorisation

- Uses Django session authentication and CSRF protection. Sign-in itself validates CSRF tokens; successful sign-in rotates the session and CSRF token; changing a password invalidates older sessions; sign-out deletes the current session. Default session lifetime is 8 hours, with `HttpOnly`, `SameSite=Strict`, and (in production) `Secure` cookies.
- Users can sign in with either their university ID or email address; university IDs are strings supporting formats such as `u5839963`. New passwords must be 8–32 characters long, rejecting common passwords, all-numeric strings, whitespace-only strings, values too similar to personal details, and the current password; spaces, Unicode characters, and passphrases are permitted, and uppercase/lowercase/symbol mixing is not enforced. Passwords are hashed using Argon2 with a random salt so identical plaintexts produce distinct hashes, and the hashes are then persisted inside an encrypted field. Admin APIs never return raw passwords or password hashes.
- Self-service password changes verify the current password and new-password confirmation, apply dedicated rate limiting, and record audit events without password values; on success, the current and any other existing sessions are invalidated and the user must sign in again. Admin account creation, password resets, and CSV imports set `must_change_password`; until the user changes their password, the backend rejects standard business endpoints rather than merely hiding frontend navigation.
- Sign-in is rate-limited per account identifier and per source IP to prevent unlimited credential stuffing across rotating IPs; general endpoints also enforce per-account and anonymous-IP rate limits. Production uses atomic Redis counters and fails closed with `503` if Redis is unavailable rather than silently disabling protection. Development in-memory rate limiting is suitable only for single-process demonstrations.
- The server enforces role permissions, resource department ownership, object ownership, account active status, and suspension/booking states. Only `Admin` users can manage accounts, resources, approvals, and penalty revocations, and admins cannot scan check-in cards on behalf of booking owners. `Classroom` resources are hidden from students.
- Student course list queries, detail views, and booking associations are consistently filtered by the student's active programme. Department and programme assignments must match, and students without an assigned programme have no eligible courses; an admin's visibility over the full catalogue does not allow bypassing course restrictions on a student's behalf.
- Write transactions lock the user account and re-read active status and admin privileges rather than authorising solely from a stale request object. Unauthorised access by resource ID, booking ID, or attachment ID is rejected, and the public calendar never exposes other users' identities, reasons, or evidence.
- University IDs are case-insensitively unique; email lookups use an independent HMAC blind index. University IDs disallow `@` to prevent ambiguity with the email sign-in namespace.

Account identities are currently managed locally within this system; real institutional SSO, MFA, and anti-cloning physical card hardware require dedicated integration and cannot be substituted by demo accounts or card ID strings. Different sign-in aliases have separate per-account rate limits while sharing per-IP rate limits; distributed abuse additionally requires gateway-level monitoring and alerting.

## Transport and Browser Boundaries

Local `runhttps` binds exclusively to loopback with a minimum of TLS 1.2; the local CA must be explicitly trusted by the user. The sample production entry point uses Caddy TLS while Django enforces HTTPS, `Secure` cookies, and HSTS. Trusted reverse proxies must overwrite forwarded headers, and `TrustedProxyMiddleware` strips proxy headers from untrusted sources ahead of security middleware.

The API serves JSON with `no-store`, `nosniff`, frame-denying headers, and a strict CSP, without rendering HTML templates. Cross-origin writes and invalid origins are rejected; the same-origin frontend must continue rendering user input as plain text and never use `innerHTML` for reasons or evidence. Evidence URLs are stored only and never fetched by the server, preventing SSRF via that field.

Production databases and Redis instances must not be exposed directly to the public Internet. The Compose example uses plaintext service connections inside an isolated container network behind a TLS client entry point; if the database or Redis spans hosts or untrusted networks, configure PostgreSQL TLS (e.g., `sslmode=verify-full` with a trusted root CA), Redis `rediss://`, or network tunnels accordingly. The sample setup does not imply that all internal links are encrypted out of the box.

## Storage Encryption, Keys, and Logs

| Data | Protection Mechanism |
| --- | --- |
| Password hashes, names, email addresses | AES-256-GCM field encryption; passwords are first hashed with Argon2 |
| Booking reasons, evidence text/URLs/files, approval/revocation reasons | AES-256-GCM authenticated encryption with random nonces |
| Notifications, idempotency responses | Stored encrypted at rest |
| Email and card identifier lookups | HMAC using an independent `INDEX_KEY`; card identifiers are never stored in plaintext |
| Idempotent request payload digests | HMAC over exact preserved content to prevent password-bearing payloads from becoming fast offline guessing vectors |
| Backups | Encrypted archive packaging with integrity verification prior to restoration |
| University IDs, relational IDs, timestamps, resources, statuses, counts, and indexes | Kept queryable; require disk/volume encryption for additional protection |

Decryption fails closed if AES-GCM authentication fails, never falling back to plaintext. `FIELD_ENCRYPTION_KEYS` is an ordered key list: the first key is used for new writes, while subsequent keys decrypt legacy data. `INDEX_KEY` must differ from field encryption keys; rotating `INDEX_KEY` requires rebuilding email, card, and idempotency digests rather than swapping it directly. Keys should be supplied via protected environment injection or a secret manager rather than stored alongside database backups.

Development mode automatically generates keys under `data/`. Databases and keys must be backed up separately—losing keys makes ciphertext irrecoverable; source archives exclude runtime data and keys. Production never auto-generates keys and refuses to start if required key settings are missing. Operators must enable BitLocker (or equivalent) on Windows and encrypted volumes or managed database encryption on servers; the codebase does not enable full-disk encryption automatically.

Field-level encryption protects database backups and static copies at rest, not against an attacker who has compromised the application process and holds the keys. The current AAD is an application-level namespace rather than bound per table row/column, meaning an attacker with direct database write access could swap valid ciphertexts; database write privileges must still be tightly restricted. Upgrading to per-record AAD binding requires an explicit migration design.

Client-facing errors never include SQL statements, stack traces, passwords, or keys. Audit records store the actor, action, target object, and essential states without duplicating booking reasons, passwords, or evidence payloads. Operational logs and database audit tables should likewise have restricted access and retention policies; never enable full logging of request bodies, `Authorization` headers, or cookies.

## Input, Transactions, and Concurrency

JSON bodies must be objects; unknown fields, wrong types, invalid enums, oversized strings, invalid Unicode, invalid timestamps, off-grid times, out-of-window intervals, and blank required fields are rejected. Timestamps originate from the server; clients cannot submit check-in timestamps. The ORM uses parameterised queries, and database maintenance commands use only fixed SQL or `psycopg` identifier composition—never string-concatenated user SQL.

Cancellation deadlines are evaluated against the server's UTC usage date: on the booking date itself, not even an admin can cancel a `Pending` or `Confirmed` booking. Same-day edits accept only `booking_reason` and reject time, resource, and course fields to prevent rescheduling a booking to a later date in order to cancel it. Check-out likewise validates server time and checked-in status on the backend rather than relying solely on frontend buttons.

Creation, updates, and approvals lock the user, resource, and bookings within a transaction to check resource conflicts, personal conflicts, quotas, and permissions, generating the success response only after transaction commit. PostgreSQL exclusion constraints prevent overlapping active booking intervals at the database layer, while SQLite uses triggers and `IMMEDIATE` write transactions as a demonstration fallback. Database busy states, deadlocks, or timeouts return `503`, and callers should retry with exponential backoff using the same idempotency key; uncommitted writes are never reported as successful.

Optimistic versioning prevents lost updates; idempotency receipts are committed atomically with business data and rolled back together on failure. Concurrent requests sharing the same idempotency key are serialised via a user-level lock. Valid idempotency receipts are retained for at least 7 days by default; once cleaned up, replay is no longer guaranteed for old keys, and clients must not reuse old operation keys for new actions. Database constraints continue preventing overlapping bookings regardless.

No-show and notification events carry unique constraints so repeated sweeps never double-count penalties. Scheduled business tasks run in a separate worker process, and `startup_check` verifies migrations, critical overlap constraints, stored time data, and key readability, with post-restart sweeps catching up on overdue items. Any future SQLite migration that rebuilds the booking table must also recreate the custom triggers, or `startup_check` will refuse to start.

## Attachments and External Components

Only PDF, PNG, and JPEG files with matching extensions and file signatures are accepted, capped at 2 MiB, with filenames sanitised against path traversal. Attachments are stored inside encrypted database fields rather than public static directories; downloads require authorisation and are served with a fixed safe filename, `application/octet-stream`, and `Content-Disposition: attachment`. Antivirus or CDR scanning is not integrated; before exposing the system to untrusted users in production, add isolated malware scanning and ensure admins inspect files in a hardened environment.

Ongoing maintenance still requires dependency vulnerability scanning, upgrade verification, log monitoring, backup/restore drills, and load/capacity planning. Performance numbers in this release apply solely to the benchmark environments noted in `VALIDATION.md` and `PERFORMANCE.md`.

## References

- Django 5.2 Deployment Checklist: [deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/)
- Django Transactions: [database transactions](https://docs.djangoproject.com/en/5.2/topics/db/transactions/)
- PostgreSQL Constraints: [Django PostgreSQL constraints](https://docs.djangoproject.com/en/5.2/ref/contrib/postgres/constraints/)
- OWASP Cheat Sheets: [Password Storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html), [Cryptographic Storage](https://cheatsheetseries.owasp.org/cheatsheets/Cryptographic_Storage_Cheat_Sheet.html), [REST Security](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html), [File Upload](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html)