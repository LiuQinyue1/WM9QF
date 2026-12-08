"""Run only during one-off test suite executions: real HTTP, PostgreSQL, Redis, and Gunicorn under bounded load."""

import argparse
import json
import math
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")


class Session:
    def __init__(self, base):
        self.base = base
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))
        self.csrf = ""

    def request(self, method, path, data=None):
        headers = {"Content-Type": "application/json", "X-CSRF-Token": self.csrf}
        if method != "GET":
            headers["Idempotency-Key"] = secrets.token_hex(16)
        request = Request(
            self.base + path, None if data is None else json.dumps(data).encode(), headers, method=method
        )
        started = time.perf_counter()
        try:
            response = self.opener.open(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            body = json.loads(response.read())
            status = response.status
        elapsed = (time.perf_counter() - started) * 1000
        if isinstance(body.get("data"), dict):
            self.csrf = body["data"].get("csrf_token", self.csrf)
        return status, body, elapsed

    def login(self, username, password):
        self.request("GET", "/api/auth/csrf")
        status, body, _ = self.request(
            "POST", "/api/auth/login", {"identifier": username, "password": password}
        )
        if status != 200:
            raise RuntimeError(f"Benchmark login failed: {status}, {body.get('error', {}).get('code')}")


def statistics(rows, seconds):
    durations = sorted(row[2] for row in rows)
    percentile = lambda fraction: round(durations[max(0, math.ceil(len(durations) * fraction) - 1)], 2)
    return (
        {
            "requests": len(rows),
            "requests_per_second": round(len(rows) / seconds, 2),
            "status_counts": dict(Counter(str(row[1]) for row in rows)),
            "latency_ms": {"p50": percentile(0.50), "p95": percentile(0.95), "max": round(max(durations), 2)},
        }
        if rows
        else {}
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--allow-write", action="store_true", help="Confirm DATABASE_URL points to a disposable test database"
    )
    parser.add_argument(
        "--migrate", action="store_true", help="Create the schema in the disposable test database"
    )
    parser.add_argument("--seconds", type=int, default=20)
    parser.add_argument("--users", type=int, default=8)
    parser.add_argument("--pace-ms", type=int, default=100)
    parser.add_argument("--output", type=Path, default=ROOT / "load-results.json")
    args = parser.parse_args()
    if not args.allow_write or not 1 <= args.seconds <= 30 or not 1 <= args.users <= 16 or args.pace_ms < 100:
        parser.error(
            "Use --allow-write with a disposable database, 1–30 seconds, 1–16 users and pace >=100 ms."
        )

    import django

    django.setup()
    import gunicorn
    import redis
    from django.conf import settings
    from django.core.management import call_command
    from django.db import connection
    from django.test import Client, override_settings
    from django.test.utils import CaptureQueriesContext

    from booking.models import Booking, Department, Resource, User

    if settings.APP_PRODUCTION or connection.vendor != "postgresql" or not settings.REDIS_URL:
        raise SystemExit(
            "Requires non-production PostgreSQL and Redis; never run against a live user database."
        )
    redis_client = redis.Redis.from_url(settings.REDIS_URL)
    redis_version = redis_client.info()["redis_version"]
    if args.migrate:
        call_command("migrate", interactive=False, verbosity=0)
    prefix = "load-" + secrets.token_hex(4)
    department = Department.objects.create(code=prefix.upper(), name="Disposable load test")
    password = secrets.token_urlsafe(24)
    users = [
        User.objects.create_user(
            username=f"{prefix}-{number}",
            password=password,
            email=f"{prefix}-{number}@example.test",
            display_name="Load test",
            role="STUDENT",
            department=department,
        )
        for number in range(args.users)
    ]
    resources = Resource.objects.bulk_create(
        [
            Resource(code=f"{prefix}-{number}", name="Load test room", type_code="STUDY_ROOM")
            for number in range(args.users * 20 + 1)
        ]
    )
    day = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    with connection.cursor() as cursor:
        cursor.execute("SHOW server_version")
        pg_version = cursor.fetchone()[0]

    query_counts = {}
    client = Client(HTTP_HOST="localhost")
    client.force_login(users[0])
    with override_settings(RATE_LIMITS_ENABLED=False, SECURE_SSL_REDIRECT=False):
        for size in (10, 100):
            with CaptureQueriesContext(connection) as captured:
                response = client.get(f"/api/resources?limit={size}")
                if response.status_code != 200:
                    raise RuntimeError("Query profile request failed")
            query_counts[str(size)] = len(captured)
    connection.close()

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    environment = dict(os.environ, DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1", RATE_LIMITS_ENABLED="1")
    with tempfile.TemporaryFile(mode="w+") as log:
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "gunicorn",
                "config.wsgi:application",
                "--bind",
                f"127.0.0.1:{port}",
                "--workers",
                "2",
                "--threads",
                "4",
                "--timeout",
                "30",
                "--log-level",
                "warning",
            ],
            cwd=ROOT,
            env=environment,
            stdout=log,
            stderr=log,
        )
        try:
            for _ in range(100):
                try:
                    if Session(base).request("GET", "/api/health")[0] == 200:
                        break
                except URLError:
                    if server.poll() is not None:
                        log.seek(0)
                        raise RuntimeError(log.read()[-3000:])
                time.sleep(0.1)
            else:
                raise RuntimeError("Gunicorn startup timed out")
            sessions = []
            for user in users:
                session = Session(base)
                session.login(user.username, password)
                sessions.append(session)
            barrier = threading.Barrier(args.users)

            def workload(number):
                session, rows, booking_number, iteration = sessions[number], [], 0, 0
                barrier.wait(timeout=10)
                until = time.perf_counter() + args.seconds
                while time.perf_counter() < until:
                    tick = time.perf_counter()
                    resource = resources[number * 20 + booking_number % 20]
                    if iteration % 5 == 4:
                        start = day + timedelta(days=booking_number // 48, minutes=(booking_number % 48) * 15)
                        payload = {
                            "resource_id": resource.pk,
                            "start_at": int(start.timestamp()),
                            "end_at": int((start + timedelta(minutes=15)).timestamp()),
                            "booking_reason": "Disposable load test",
                        }
                        kind = "create"
                        status, _, elapsed = session.request("POST", "/api/bookings", payload)
                        booking_number += 1
                    elif iteration % 5 == 3:
                        kind = "calendar"
                        status, _, elapsed = session.request(
                            "GET",
                            f"/api/calendar?resource_id={resource.pk}&start_at={int(day.timestamp())}&end_at={int((day + timedelta(hours=12)).timestamp())}",
                        )
                    else:
                        kind = "resources"
                        status, _, elapsed = session.request("GET", "/api/resources?limit=50")
                    rows.append((kind, status, elapsed))
                    iteration += 1
                    time.sleep(max(0, args.pace_ms / 1000 - (time.perf_counter() - tick)))
                return rows

            started = time.perf_counter()
            with ThreadPoolExecutor(max_workers=args.users) as pool:
                rows = [row for batch in pool.map(workload, range(args.users)) for row in batch]
            elapsed = time.perf_counter() - started
            contested_start = day.replace(hour=20) + timedelta(days=5)
            contested = {
                "resource_id": resources[-1].pk,
                "start_at": int(contested_start.timestamp()),
                "end_at": int((contested_start + timedelta(minutes=15)).timestamp()),
                "booking_reason": "Contention check",
            }

            def compete(number):
                barrier.wait(timeout=10)
                return sessions[number].request("POST", "/api/bookings", contested)[0]

            with ThreadPoolExecutor(max_workers=args.users) as pool:
                contention = list(pool.map(compete, range(args.users)))
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()

    result = {
        "measured_at_utc": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "python": sys.version.split()[0],
            "django": django.get_version(),
            "postgresql": pg_version,
            "redis": redis_version,
            "gunicorn": gunicorn.__version__,
            "workers": 2,
            "threads_per_worker": 4,
            "transport": "loopback HTTP; TLS is checked separately",
            "rate_limiting": "enabled, shared Redis",
        },
        "workload": {
            "users": args.users,
            "seconds": round(elapsed, 2),
            "pace_ms_per_user": args.pace_ms,
            "mix": "60% resource list, 20% calendar, 20% booking create",
            "resources": len(resources),
            "created_bookings": Booking.objects.filter(owner__in=users).count(),
        },
        "overall": statistics(rows, elapsed),
        "by_endpoint": {
            kind: statistics([row for row in rows if row[0] == kind], elapsed)
            for kind in ("resources", "calendar", "create")
        },
        "same_slot_contention_statuses": dict(Counter(str(status) for status in contention)),
        "resource_list_sql_queries_by_page_size": query_counts,
        "limitations": "Small paced local benchmark, not a capacity limit, soak test, distributed test or production SLA.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if (
        any(status not in {200, 201} for _, status, _ in rows)
        or contention.count(201) != 1
        or any(status not in {201, 409} for status in contention)
    ):
        raise SystemExit("Benchmark observed unexpected errors; inspect the saved result.")


if __name__ == "__main__":
    main()
