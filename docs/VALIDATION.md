# Validation Results

This report records the checks that were actually executed; requirements tables, configuration files, and unexecuted tests are not treated as passed results. Acceptance date: 2026-12-03 (user's local date); raw load-test records use UTC.

## Final Regression

After applying uniform code formatting, the full test suite was re-run with the following results:

| Check | Actual Result |
| --- | --- |
| PostgreSQL 16.2 + Redis 6.2.14 | 117 / 117 passed, 0 skipped, 9.897 s |
| SQLite | 117 collected: 111 passed, 6 real-concurrency / Redis integration tests skipped, 8.067 s |
| Ruff F/I static analysis | Passed; no unused imports, undefined names, or import-order issues |
| Ruff format check | All applicable source files conform to uniform formatting (110-character target line length) |
| `makemigrations --check --dry-run` | No ungenerated model changes |
| `manage.py check` | No issues |
| Python bytecode compilation check | Passed |

The test environment ran Linux, Python 3.12.16, and Django 5.2.20. The results above reflect this cloud environment and were not executed on the user's Windows machine or original project database. Windows startup commands and relative interpreter paths are provided to avoid relying on an outdated absolute virtual environment path from an earlier build.

## Business & Security Coverage

- Resource / role / department permission matrix: students can book common spaces and all Computer Labs, specialist equipment is restricted to its owning department, classrooms are restricted to Teachers, and special overrides cannot bypass hard eligibility rules.
- 15-minute grid, 09:00–21:00 UTC opening hours, 2-hour maximum per booking, 7-day usage window, 3 bookings per user per resource per day, and Teacher daily academic support duration limits plus special overrides.
- `Pending` slot holding and quota accounting, approvals/rejections, deferred settlement for same-day cancellations, handling late approvals against the original check-in window, and expiration/release of unapproved pending requests.
- Owner-only ID card check-in, inclusive ±15-minute boundaries, check-out, unique no-show counting, quota-free slot takeovers with fresh check-in, and blocking users from taking over their own released bookings.
- True rolling 30-day penalty window, `00:00 UTC` on the same calendar day of the next month, month-end/leap-year handling, expiration reset, revocation of erroneous no-shows, and non-restoration of cancelled bookings.
- Out-of-order no-show settlement across different resources, late cancellation approvals inserting earlier events, and revoking a trigger event when another valid no-show pair still exists: penalties are recomputed strictly by event timestamp rather than missed due to processing order.
- Valid/invalid sign-ins, salted password hashing and encryption at rest, non-disclosure of passwords/card credentials, admin permissions, cross-user object authorisation, calendar privacy, and attachment access controls.
- CSRF protection, `Origin` validation, session rotation, malformed JSON / wrong field types / oversized IDs, SQL-injection-style inputs, rejection of corrupted ciphertext fields, and fail-closed behaviour when shared rate limiting is unavailable.
- Case-sensitive idempotent payload hashing, atomic rollback of idempotency receipts alongside failed business writes, optimistic version conflicts, and re-authorisation after admin privilege changes.
- Admin CRUD operations, notification privacy, empty query results, resource and user count analytics, zero-count reporting for unused resources, and constant SQL query counts independent of list length.

These tests verify regressions against the finalised specification and do not imply that all 42 of Team Member B's original items passed verbatim; see `RULES.md` for overridden or adapted items.

## Real Concurrency & Load Testing

Transactional race-condition tests were executed using real independent PostgreSQL connections, covering concurrent contention for the same resource, cross-resource overlaps by the same user, concurrent daily quotas, stale-version updates, and same-key request deduplication. Redis concurrent counter tests ran against a live Redis service rather than an in-memory stub.

A ~20-second mixed-workload test via Gunicorn with 8 signed-in users processed 1,594 requests (~79.36 requests/s) with an overall P95 latency of 58.36 ms; all 316 booking creation requests returned `201` (creation P95: 67.77 ms), and all 1,278 read requests returned `200`, with zero `5xx` responses.

For raw counts, exact latency percentiles, and environment details, see [PERFORMANCE.md](PERFORMANCE.md) and [load-results.json](load-results.json). Immediately afterwards, 8 users competed concurrently for the exact same slot: only 1 succeeded while 7 received `409`, leaving a single booking in the database. Resource list queries executed 3 SQL statements for both 10-item and 100-item pages. Tests ran with sessions, CSRF, field encryption, and Redis rate limiting enabled over local loopback HTTP; these figures exclude TLS overhead and external network latency and do not represent maximum production capacity.

## HTTPS, Restarts, and Recovery

A live HTTPS server was started and verified by a client performing full certificate-chain and hostname validation against the generated CA (without disabling verification), negotiating TLS 1.3. Checks verified `Secure` session cookies, CSRF sign-in, resource reads, booking creation and idempotent retries with the same key, session persistence across server restarts, and session invalidation upon sign-out. Reproducible script: `python scripts/verify_https.py` (requires `requirements-dev.txt`).

Both SQLite and PostgreSQL operational test cases passed. Encrypted backups were created using `pg_dump`, authenticated and structurally verified, and restored into a fresh PostgreSQL database followed by `startup_check` and verification of data and passwords. Incorrect keys refused to create a target database, existing target names were protected from overwriting, and corrupted ciphertexts left targets untouched. SQLite tests verified restoration to a new file, protection of existing files, `MAINTENANCE_MODE` enforcement, and WAL sidecar file protection.

Live key rotation was executed across encrypted fields in `User`, `Booking`, `Evidence` (including binary payloads), `NoShow`, `Notification`, and `IdempotencyRecord`, followed by removing the old key, reading back and verifying all records, and successfully backing up and restoring with the new key. No test keys, test databases, or local certificates were included in the delivery package.

## Explicit Boundaries of Deployment Checks

Under production settings, `manage.py check --deploy` emits 4 warnings, which are documented transparently below:

| Django Warning | Project Context |
| --- | --- |
| `security.W002` | Custom API middleware uniformly sets `X-Frame-Options: DENY`; Django's check inspects only built-in middleware class names |
| `security.W003` | `SafeCsrfMiddleware` subclasses Django's `CsrfViewMiddleware` and preserves CSRF validation (verified via real-client and forced-CSRF tests); Django's check inspects only the built-in module path |
| `security.W005` | `SECURE_HSTS_INCLUDE_SUBDOMAINS` is not forced; operators should enable this once all subdomains are confirmed to serve HTTPS |
| `security.W021` | `SECURE_HSTS_PRELOAD` is not enabled; operators should decide based on domain ownership and deployment procedures |

Docker was not available in this environment, so the Compose images were not executed; the configured PostgreSQL 17 and Redis 7.4 images differ from the native versions tested here and require post-deployment acceptance verification. Multi-hour soak tests, large historical database capacity benchmarks, real institutional SSO / physical card-reader integrations, third-party penetration testing, and legacy user data migrations have not yet been performed.