"""PostgreSQL involves contention among independent connections; SQLite should not be mischaracterized as suitable for concurrent deployments."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest import skipUnless
from uuid import uuid4

from django.conf import settings
from django.db import close_old_connections, connection, connections
from django.test import TransactionTestCase, override_settings

from booking import middleware, services
from booking.errors import AppError
from booking.models import Booking, Department, Resource, User
from tests.helpers import NOW, APIClient, epoch, make_user


@skipUnless(connection.vendor == "postgresql", "Requires real PostgreSQL row locks and exclusion constraints")
@override_settings(RATE_LIMITS_ENABLED=False, SECURE_SSL_REDIRECT=False)
class PostgreSQLConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        department = Department.objects.create(code="CHEM", name="Chemistry")
        self.first = make_user("race-a", department=department)
        self.second = make_user("race-b", department=department)
        self.room = Resource.objects.create(code="RACE-1", name="Race room", type_code="STUDY_ROOM")
        self.room2 = Resource.objects.create(code="RACE-2", name="Other room", type_code="STUDY_ROOM")

    def data(self, resource=None, hour=10):
        start = NOW.replace(hour=hour)
        return {
            "resource_id": (resource or self.room).id,
            "start_at": epoch(start),
            "end_at": epoch(start + timedelta(hours=1)),
            "booking_reason": "Concurrent test",
        }

    def race(self, operations):
        barrier = threading.Barrier(len(operations))

        def worker(operation):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                result = operation()
                return ("ok", result.id)
            except AppError as error:
                return ("error", error.status)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            return list(pool.map(worker, operations))

    def test_same_resource_same_slot_has_only_one_winner(self):
        results = self.race(
            [
                lambda: services.create_booking(User.objects.get(pk=self.first.id), self.data(), now=NOW),
                lambda: services.create_booking(User.objects.get(pk=self.second.id), self.data(), now=NOW),
            ]
        )
        self.assertEqual(sorted(kind for kind, _ in results), ["error", "ok"])
        self.assertIn(("error", 409), results)
        self.assertEqual(Booking.objects.count(), 1)

    def test_same_owner_two_resources_cannot_overlap(self):
        results = self.race(
            [
                lambda: services.create_booking(User.objects.get(pk=self.first.id), self.data(), now=NOW),
                lambda: services.create_booking(
                    User.objects.get(pk=self.first.id), self.data(self.room2), now=NOW
                ),
            ]
        )
        self.assertEqual(sorted(kind for kind, _ in results), ["error", "ok"])
        self.assertEqual(Booking.objects.count(), 1)

    def test_quota_check_is_serialized_with_insert(self):
        for hour in (9, 10):
            services.create_booking(self.first, self.data(hour=hour), now=NOW)
        results = self.race(
            [
                lambda: services.create_booking(
                    User.objects.get(pk=self.first.id), self.data(hour=11), now=NOW
                ),
                lambda: services.create_booking(
                    User.objects.get(pk=self.first.id), self.data(hour=12), now=NOW
                ),
            ]
        )
        self.assertEqual(sorted(kind for kind, _ in results), ["error", "ok"])
        self.assertEqual(Booking.objects.filter(owner=self.first).count(), 3)

    def test_stale_version_race_cannot_overwrite_winning_update(self):
        booking = services.create_booking(self.first, self.data(), now=NOW)
        version = booking.version
        results = self.race(
            [
                lambda: services.update_booking(
                    User.objects.get(pk=self.first.id),
                    booking.id,
                    {"version": version, "booking_reason": "First update"},
                    now=NOW,
                ),
                lambda: services.update_booking(
                    User.objects.get(pk=self.first.id),
                    booking.id,
                    {"version": version, "booking_reason": "Second update"},
                    now=NOW,
                ),
            ]
        )
        self.assertEqual(sorted(kind for kind, _ in results), ["error", "ok"])
        self.assertIn(("error", 409), results)
        booking.refresh_from_db()
        self.assertEqual(booking.version, version + 1)
        self.assertIn(booking.reason, ("First update", "Second update"))

    def test_simultaneous_same_idempotency_key_returns_single_booking(self):
        from unittest.mock import patch

        barrier = threading.Barrier(2)
        data = self.data()

        def worker(_):
            close_old_connections()
            try:
                client = APIClient()
                response = client.login(User.objects.get(pk=self.first.id))
                self.assertEqual(response.status_code, 200, response.content)
                barrier.wait(timeout=10)
                response = client.request("POST", "/api/bookings", data, key="parallel-same-key")
                return response.status_code, response.json()
            finally:
                connections.close_all()

        with patch("booking.clock.now", return_value=NOW), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(worker, range(2)))
        self.assertEqual([status for status, _ in results], [201, 201], results)
        self.assertEqual(results[0][1], results[1][1])
        self.assertEqual(Booking.objects.count(), 1)

    @skipUnless(settings.REDIS_URL, "Requires a real shared Redis service")
    @override_settings(RATE_LIMITS_ENABLED=True)
    def test_shared_redis_rate_counter_is_atomic(self):
        key = "race-limit-" + uuid4().hex
        barrier = threading.Barrier(5)

        def attempt(_):
            barrier.wait(timeout=10)
            try:
                middleware.limit(key, 2, 30)
                return 200
            except AppError as error:
                return error.status

        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(attempt, range(5)))
        self.assertEqual(sorted(results), [200, 200, 429, 429, 429])
