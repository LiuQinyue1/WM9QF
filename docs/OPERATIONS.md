# Operations, Transport Encryption & Recovery

This backend uses Django 5.2. All business timestamps are processed in UTC, and JSON timestamps use integer Unix seconds; the server evaluates bookings, check-ins, and suspensions against its own system clock. Start with a fresh database—do not apply V2 Django migrations directly onto legacy SQLite tables.

## Local HTTPS

Run the following commands from the project root using Python 3.11 or newer:

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe manage.py migrate
.venv/Scripts/python.exe manage.py seed_demo
.venv/Scripts/python.exe manage.py load_course_catalogue --assign-demo-users
.venv/Scripts/python.exe manage.py startup_check
.venv/Scripts/python.exe manage.py create_local_cert
.venv/Scripts/python.exe manage.py runhttps
```

On Linux/macOS, replace the interpreter path with `.venv/bin/python`. The default health-check endpoint is `https://localhost:8443/api/health`. `runhttps` binds only to localhost, enforces a minimum of TLS 1.2, forces `Secure` session cookies, and limits concurrency to at most 16 worker threads. It is intended for local demonstrations; load testing and production deployments should use PostgreSQL, Redis, and Gunicorn.

Local certificates are stored under `data/tls/`. Only `ca.crt` is meant to be trusted locally; `ca.key` and `localhost.key` are private keys. Verify connectivity with the command below—never use `-k` or disable certificate validation:

```powershell
curl.exe --cacert data/tls/ca.crt https://localhost:8443/api/health
```

To trust the local CA in Windows browsers, manually import `ca.crt` into the current user's **Trusted Root Certification Authorities** store. This is a device-level trust configuration; the backend never modifies system trust stores automatically. Local leaf certificates are valid for 30 days and the CA for 365 days. The command refuses to overwrite existing certificates; to regenerate, specify a new `--directory` and update certificate paths and trust settings accordingly. Public-facing servers should use certificates issued by an institutional PKI or a trusted public CA.

`manage.py runserver` remains available as Django's built-in HTTP debugging entry point and must not be used for security demonstrations or production deployments. Default development settings permit HTTP, whereas `runhttps` switches to HTTPS and `Secure` cookies at startup; production configurations refuse to start if HTTPS enforcement options are omitted.

## Configuration and Secrets

| Setting | Description |
| --- | --- |
| `APP_PRODUCTION=true` | Enforces PostgreSQL, Redis, explicit secrets, HTTPS, and `DEBUG=False` |
| `DATABASE_URL` | `postgresql://user:password@host:5432/database`; falls back to local SQLite when omitted |
| `REDIS_URL` | Shared atomic rate limiter; mandatory in production, failing closed on outages |
| `RATE_LIMITS_ENABLED` | Defaults to `true`; disabling rate limits is forbidden in production |
| `DJANGO_SECRET_KEY` | Independent random signing key of at least 32 characters |
| `FIELD_ENCRYPTION_KEYS` | Comma-separated URL-safe Base64 32-byte keys; the first key is used for writes, and remaining keys decrypt historical data |
| `INDEX_KEY` | Independent 32-byte blind-index key; must differ from field encryption keys |
| `DJANGO_ALLOWED_HOSTS` | Explicit host allowlist; `*` is forbidden in production |
| `DJANGO_SECURE_COOKIES`, `DJANGO_HTTPS_ONLY` | Must be `true` in production |
| `TRUST_PROXY_HEADERS`, `TRUSTED_PROXY_IPS` | For use behind a controlled reverse proxy only; keep disabled when serving directly |
| `CAMPUS_DATA_DIR`, `SQLITE_PATH` | Local data directory and SQLite database path |
| `MAINTENANCE_MODE=true` | Explicit maintenance flag required for offline recovery/key rotation; web and sweep processes must also be stopped first |

Development keys are generated on first run at `data/.local_keys.json` using exclusive atomic publishing with `0600` file permissions and are reused across restarts. Do not rely on this file in production: provide secrets via a controlled environment or secret manager, stored separately from the database and backups. The application does not read `.env` files automatically; Docker Compose reads `deploy/.env`, whereas local commands require variables to be set in the OS environment.

Passwords are first salted and hashed with Django Argon2 and then persisted inside an encrypted field. Names, emails, booking reasons, evidence, attachments, approval notes, and idempotency responses use AES-256-GCM authenticated encryption, while lookup indexes for email addresses and card numbers use a separate HMAC key. Query metadata such as resource types, timestamps, roles, and foreign-key IDs are not field-encrypted. **Field-level encryption and encrypted backups do not equate to full-disk or database-volume encryption**; real deployments must also enable BitLocker/LUKS or cloud disk encryption on the host, restrict permissions on database and temporary directories, and protect VM and container data volumes.

## PostgreSQL, Redis, and Reverse Proxy

`deploy/compose.yaml` provides configurations for PostgreSQL 17, Redis 7.4, Gunicorn, and Caddy; only TLS port `8443` is exposed to localhost, while the database, Redis, and HTTP backend publish no host ports. Images use version-series tags—before deployment, update to the latest security patches in each series according to institutional procedures and pin verified image digests. Docker was not available in the current test environment, so the Compose file provides a reproducible deployment configuration rather than claiming Docker runtime verification.

Actual database concurrency and backup/restore acceptance tests were run against local PostgreSQL 16.2 and Redis 6.2.14 test instances; because these differ from the Compose image versions, they do not replace post-deployment version verification.

```powershell
python scripts/operational/generate_secrets.py | Set-Content -Encoding ascii deploy/.env
docker compose --env-file deploy/.env -f deploy/compose.yaml up --build -d
docker compose --env-file deploy/.env -f deploy/compose.yaml run --rm web python manage.py createsuperuser
```

The PowerShell command above explicitly writes ASCII output so legacy Windows PowerShell's default UTF-16 redirection does not prevent Compose from parsing `.env`. On Linux/macOS, use `python scripts/operational/generate_secrets.py > deploy/.env`.

The generated `.env` contains live secrets and must not be committed to version control, shared with team members, or shown in screenshots. Database and Redis passwords should use URL-safe random characters. Caddy's local CA is separate from the Python local CA described earlier: export Caddy's public CA certificate from the container and trust it locally before accessing the site; do not disable browser or HTTP client certificate verification.

```powershell
docker compose --env-file deploy/.env -f deploy/compose.yaml cp tls:/data/caddy/pki/authorities/local/root.crt ./caddy-local-ca.crt
```

The migration service applies the schema first; the web service then validates migrations, overlap constraints, and stored slot rules at startup before launching Gunicorn. The sweep worker processes up to 100 records every 5 seconds; additional sweep workers can be scaled out while monitoring database lock contention and throughput. Production deployments should separate a privileged migration DB role from a least-privilege runtime DB role; the sample Compose setup simplifies local integration by using the database owner role and does not implement institutional credential management or high-availability clustering.

## Initialisation and Maintenance

`seed_demo` is restricted to empty development databases and generates 40 resources and 16 fictional accounts. It never writes data automatically during normal startup, and refuses to run when data already exists or when `APP_PRODUCTION=true`. For upgrading existing deployments in this release, run only `migrate` and `load_course_catalogue --assign-demo-users`—do not re-run `seed_demo`; see [UPDATE_2026-12.md](UPDATE_2026-12.md) for stop/restart steps.

The course catalogue contains one sample programme per department across all seven departments, with three sample courses per programme. `--assign-demo-users` assigns programmes only to the seven demo students whose university ID, department, and demo email match and whose programme is currently unset; real students must have their programmes configured under `People`. Students without an assigned programme can still sign in and book resources, though no courses will be available for association. See [COURSE_SOURCES.md](COURSE_SOURCES.md) for official source URLs.

For bulk student creation by admins: copy `scripts/students.example.csv` to your own CSV file, fill in real student records, and run from the project root:

```powershell
.\.venv\Scripts\python.exe manage.py import_students scripts/students.csv --dry-run
.\.venv\Scripts\python.exe manage.py import_students scripts/students.csv --credentials-output data/student-credentials-20261204.csv
```

The CSV header is `school_id,user_name,email_address,department_code,programme_code`, with `card_id` optional. Validate with `--dry-run` before running the actual import; the import never overwrites existing users, and any invalid row aborts the entire batch. Each run is capped at 10,000 students / 10 MiB. The output directory must already exist and the credentials filename must not yet exist; temporary passwords are written solely to a file accessible only to the current OS user and are never printed to the terminal. Distribute credentials privately to each student (password change is enforced on first sign-in) and never share the full credentials file publicly.

Student self-service password change is located at `My account → Change password`. New passwords must be 8–32 characters long; common passwords, all-numeric strings, whitespace-only strings, values too similar to personal details, and the current password are rejected, without enforcing fixed character-class combinations; users must sign in again afterwards. Resetting a password via `People` also forces the user to change their password on next sign-in.

```powershell
python manage.py startup_check
python manage.py startup_check --repair
python manage.py sweep_bookings --watch --interval 5 --batch 100
python manage.py cleanup_state
```

`startup_check` verifies database connectivity, migrations, SQLite integrity/foreign keys, the two double-booking prevention triggers (or PostgreSQL exclusion constraints), and the time-slot grid alignment of stored bookings. It also reads one encrypted password field to catch key misconfigurations early without outputting any password material. `--repair` settles one batch of overdue business states without deleting suspicious records. The sweep worker retries on the next cycle if it encounters transient database locks.

If a future SQLite migration rebuilds the `booking_booking` table, its triggers may be dropped; that migration must reinstall the overlap-guard logic from `0002_booking_overlap_guards` after rebuilding the table. `startup_check` rejects any database missing overlap guards and must not be bypassed. PostgreSQL uses native range-type GiST exclusion constraints and does not require the `btree_gist` extension.

`cleanup_state` deletes only expired sessions and idempotency receipts older than 7 days. Seven days is the retry-deduplication retention window; clients must not reuse an old request key to represent a new request after that window expires. Business bookings, no-shows, and audit history are never deleted automatically.

## Backup, Verification, and Recovery

```powershell
python manage.py backup_db backups/campus-20261203.cbk
python manage.py restore_db backups/campus-20261203.cbk
python manage.py restore_db backups/campus-20261203.cbk --target data/recovered.sqlite3
```

The container root filesystem is read-only; when running backups inside a container, explicitly mount a writable backup directory/volume with write permissions for UID `10001` (for example, mounting the directory via a one-off Compose `run` command and writing output there). Do not write to read-only project paths inside the container.

Running `restore_db` without `--target` performs verification only and writes nothing to any restore destination. SQLite backups use the online backup API to capture a consistent snapshot, while PostgreSQL backups use `pg_dump` with consistent snapshots and custom format. The resulting archive is encrypted with streaming AES-GCM using a purpose-derived key, and header metadata is authenticated as well. Existing backup filenames are never overwritten. Corrupted files or mismatched keys fail validation prior to restoration.

PostgreSQL hosts must have `pg_dump` and `pg_restore` clients matching or newer than the server version installed, or have `POSTGRES_BIN` configured. The PostgreSQL restore target must be a new database name that does not already exist; the entire import executes within a single transaction, removing the newly created target on failure without overwriting a live database.

```powershell
python manage.py restore_db backups/campus-20261203.cbk --target campus_recovered
```

Overwriting an existing SQLite file is permitted only when both `--replace` and `MAINTENANCE_MODE=true` are specified. **Stop all web, sweep, and other database-writing processes first**; replacement is refused if WAL, SHM, or journal sidecar files are present. Restoring to a new file first, verifying it, and then switching the application configuration provides a cleaner audit trail. Temporary snapshots and staging files use a private directory and may contain unencrypted query metadata; host temporary and backup working directories should also reside on encrypted storage (Docker configures `/tmp` as `tmpfs`).

After restoration, run `startup_check`, API regression tests, and sample business checks against the target configuration before switching live traffic. Backup files and decryption keys must be stored separately; losing the keys makes recovery impossible. Restoring a database backup also restores the session table from that point in time—after recovering from a security incident, delete all sessions and rotate `DJANGO_SECRET_KEY` to invalidate old sessions.

## Field Encryption Key Rotation

1. Create and verify an encrypted backup first, and securely retain the old field encryption keys along with the original `INDEX_KEY`.
2. Stop the web and sweep processes; prepend the new random field encryption key to `FIELD_ENCRYPTION_KEYS`, keeping the older keys after it.
3. Set `MAINTENANCE_MODE=true` and run `python manage.py rotate_encryption`.
4. Run `startup_check` and regression tests before resuming service. Retain old keys until all older backups have expired.

Key rotation commits in batched transactions and can be safely re-run if interrupted. Do not change `INDEX_KEY` directly, as existing email and card-number blind indexes will stop matching; rotating the index key requires a controlled re-enrolment workflow using raw card identifiers. Automated index key rotation is not included in this release.

## Reproducible HTTPS Verification

```powershell
python -m pip install -r requirements-dev.txt
python scripts/verify_https.py
```

This script uses a temporary database and a temporary CA while keeping full certificate-chain and hostname verification enabled, starting a live HTTPS server. It checks TLS protocols, `Secure` cookies, CSRF sign-in, booking retry deduplication, session persistence across restarts, sign-out, encrypted backup/restore, and post-restore `startup_check`, cleaning up test artefacts upon completion. It does not modify any existing business database.