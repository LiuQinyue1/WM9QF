# Performance & Concurrency Validation

Bounded load tests were executed against live PostgreSQL, Redis, and Gunicorn instances. These results describe behaviour only under this specific local test load and must not be used to guarantee maximum concurrency or response times in production.

## Test Configuration

- Recorded at: `2026-12-02 18:44:38 UTC`.
- Python 3.12.16, Django 5.2.20, PostgreSQL 16.2, Redis 6.2.14, Gunicorn 23.0.0.
- Gunicorn running 2 worker processes with 4 threads each; the database, Redis, and load client ran on the same test host.
- 8 signed-in student accounts and 161 resources; each account issued 1 request every 100 ms for approximately 20 seconds.
- Request mix: 60% resource list, 20% resource calendar, 20% create booking. Real sessions, CSRF protection, Argon2 sign-in, field-level encryption, database transactions, and Redis rate limiting were all active; sign-in and database setup were excluded from the measured load window.
- Transport used local loopback HTTP. TLS handshakes, network latency, and certificate validation are excluded from these latency numbers; HTTPS is verified separately.

## Measured Results

| Request | Count | P50 | P95 | Max |
| --- | ---: | ---: | ---: | ---: |
| Resource list | 960 | 7.64 ms | 20.41 ms | 148.94 ms |
| Resource calendar | 318 | 24.11 ms | 52.27 ms | 92.50 ms |
| Create booking | 316 | 44.64 ms | 67.77 ms | 249.73 ms |
| Total | 1594 | 11.80 ms | 58.36 ms | 249.73 ms |

Actual elapsed duration was 20.09 seconds, yielding a throughput of 79.36 requests/s. All 1,278 read requests returned `200` and all 316 creation requests returned `201`, with zero `429`, `5xx`, or unexpected conflict responses during the load window. This throughput was paced by the client's request interval and **is not the measured capacity ceiling**.

Immediately afterwards, 8 distinct accounts concurrently requested the same resource and time slot: 1 succeeded with `201` and 7 were rejected with `409`, leaving exactly one confirmed booking in the database. In total, 317 bookings were created, including this contention test booking. Separate multi-connection transactional tests also verified same-user overlapping bookings, daily quotas, stale-version conflicts, and idempotent retries, while Redis atomic counter tests confirmed that 5 concurrent requests against a quota of 2 admitted exactly 2 requests.

Resource list queries executed **3 SQL statements** for both 10-item and 100-item pages, with no per-row department queries. Query counts were recorded via Django's `CaptureQueriesContext` rather than estimated from source code. Database constraints together with user-level and resource-level locks protect booking writes; creating bookings is noticeably slower than read-only list queries, so future scaling efforts should monitor write transactions and lock wait times first.

Raw metrics are stored in [load-results.json](load-results.json). These results do not cover large historical datasets, long-running soak tests, cross-machine networking, database failover, connection-pool saturation, or degraded storage I/O.

## Re-Running the Test

Run only on Linux or inside a container against a **dedicated, disposable test database**. Install `requirements.txt` and configure `DATABASE_URL` and `REDIS_URL` first. The script refuses to run in production mode or against SQLite, and writes test accounts, resources, and bookings with random prefixes; destroy the test database after running.

```bash
python scripts/load_test.py --allow-write --migrate --seconds 20 --users 8 --output load-results.json
```

The script starts a standalone Gunicorn instance and terminates it upon exit. PostgreSQL and Redis must already be running. Keep normal rate limits active during runs—do not cite performance figures obtained with security controls disabled. The script enforces hard caps of 30 seconds and 16 users as a quick regression check; formal capacity benchmarks should define separate workloads tailored to observed bottlenecks.

Follow-up investigations should proceed in order:

1. Fix dataset size, hardware, concurrency, and request mix, and record latency percentiles, HTTP status codes, and lock wait times.
2. Use PostgreSQL `EXPLAIN (ANALYZE, BUFFERS)` to inspect slow queries alongside `pg_stat_activity` to distinguish slow execution from lock contention.
3. Adjust indexes, query scopes, connection counts, or worker counts only for confirmed bottlenecks, then re-test under identical load.
4. Conduct separate tests for large historical datasets, sustained load, overload rate limiting, failure rollbacks, and backup/restore; do not treat these local figures as a production SLA.