# Frontend Validation Record

For the latest password-change modal and full frontend static review, see the [Current Audit Report](FRONTEND_AUDIT_2026-12.md). In this round, 44 frontend unit tests and 21 Django frontend/account tests passed; due to environment limitations affecting Edge startup and Nu tool downloads, real-browser testing and official validation were not completed. The totals of 33 frontend tests and 187 backend tests mentioned below belong to the validation record from an earlier version of the business rules.

This record covers the frontend and hosting changes for CampusBooking V2, validated on the current delivery date. The interface is in English, and business time is fixed to UTC.

## Executed Checks

| Check | Result |
| --- | --- |
| Django `manage.py check` | Passed |
| `manage.py test tests.test_frontend` | 7 passed |
| `node --check`: `app.js`, `core.js`, `admin.js`, `bookings.js` | Passed |
| Four `tests/frontend_*.test.mjs` files | 33 passed |
| Full Django test suite | 187 total: 181 passed, 6 PostgreSQL-specific tests skipped, 0 failed |
| `makemigrations --check --dry-run` | No missing model changes |
| Existing demo database upgrade & `startup_check` | Passed; 16 original account passwords and 40 resources preserved; 7 programmes, 21 courses, and 7 demo student programme assignments added |
| CSV sample `--dry-run` | 2 rows passed; no accounts or credential files created |
| Static HTML structure check | Passed narrow-scope checks including English language declaration, UTF-8, title, zoomable viewport, no duplicate IDs, and no inline events |

The 7 Django tests cover the homepage and five static files, correct MIME types, static file allowlisting and path traversal prevention, CSP differences between HTML and API routes, HEAD/HTTP method restrictions, end-to-end login–book–check-in–check-out–history–logout flows under real sessions, as well as CSRF protection and admin endpoint restrictions for regular users.

The 33 JavaScript tests cover network failures and 503 retries preserving idempotency keys and payloads, verbatim retries after ambiguous failures, double-click deduplication, CSRF token rotation, refusing to force-overwrite on version conflicts, login/session handling, stale-session response isolation, request URL restrictions, UTC formatting, explicit form labels and unique IDs, valid password rule structures, ARIA boolean attributes, text escaping safety, and entry metadata. Additional interactive validations were added for same-day calendar states and clock refreshes, forced password-change flows, programme selection, many-to-many course associations, same-day reason-only edits, and check-out availability windows.

The 6 skipped tests in the full suite require PostgreSQL. Windows path and file-handle issues exposed by legacy backup tests have been resolved: SQLite file URIs now properly escape `#` and spaces, database connections are explicitly closed, and Windows uses atomic renames that do not overwrite existing targets when publishing backups. All 10 dedicated backup tests passed.

New backend tests validate rejection of cross-programme course access and direct ID submissions, shared courses, unassigned programmes, consistency between account programmes and departments, old password verification, 8–32 character length boundaries, invalidation of old sessions, atomic CSV rollback and duplicate account handling, same-day cancellation cutoffs, and the 30-minute-before-end check-out boundary. The demo database was backed up prior to the upgrade; post-upgrade SQLite integrity checks and both booking-conflict triggers passed.

## W3C & Accessibility Implementation

- Uses an HTML5 doctype, semantic `main`/`nav`/`header`/`footer` elements, native form controls, and native `<dialog>` elements; avoids deprecated presentational tags.
- Visible form labels are explicitly linked via `label for` and unique `id` attributes; show-password buttons are separated from labels.
- Tables include a `<caption>` and column headers with `scope="col"`; scrollable regions have accessible names and can receive keyboard focus.
- Icon buttons have accessible names; decorative SVGs use `aria-hidden="true"`; ARIA boolean attributes use explicit string values.
- Includes a skip-to-main-content link configured to avoid conflicting with hash-based page routing; modals use native focus trapping and restore focus upon closing; error alerts use `role="alert"` and receive focus.
- Status indicators convey information using both text and colour. The calendar provides complete accessible names, time-slot buttons at least 24px tall, scrollable containers, and a standalone large-button form entry point.
- Darkened body text, secondary text, status text, and focus outlines for better contrast; respects system reduced-motion preferences while preserving zoom and responsive layouts.
- CSS and JavaScript are separated, and the page CSP disallows inline scripts, inline styles, `eval`, and cross-origin API requests.

References: [W3C Form Labels](https://www.w3.org/WAI/tutorials/forms/labels/), [ARIA Modal Dialog Pattern](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/), [WCAG 2.2](https://www.w3.org/TR/WCAG22/).

## Not Yet Verified

This round completed real Django request-chain tests and automated JavaScript interaction tests; manual click-through testing in a real browser, desktop/mobile screenshots, real screen reader testing, cross-browser testing, real HTTPS trust-chain verification, and official online W3C Nu/CSS validation have not been performed.

The implementations and automated tests above represent scoped quality checks and must not be described as "full W3C/WCAG certification." After delivery, official validation as well as keyboard and screen reader checks can be completed in the actual runtime environment, and any discovered issues fixed accordingly.

## Local Reproduction

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py test tests.test_frontend
node --test tests/frontend_core.test.mjs tests/frontend_semantics.test.mjs tests/frontend_calendar.test.mjs tests/frontend_accounts.test.mjs
.\.venv\Scripts\python.exe manage.py runhttps
```

Node is required only for development testing; end users do not need Node installed to run the frontend. Open `https://localhost:8443/` and sign in with an existing account. The merged package does not include a database, secret keys, certificates, or a virtual environment. For setup and merge details, see [FRONTEND.md](FRONTEND.md).