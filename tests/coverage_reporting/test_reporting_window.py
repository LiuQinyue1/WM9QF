"""Match the booking report's date range to its UTC and demand rules."""

from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase

from tests.helpers import NOW, APIClient, Fixtures, epoch


class ReportingWindowTests(Fixtures, TestCase):
    def test_analytics_uses_an_exclusive_end_and_excludes_cancelled_reservations_from_demand(self):
        start = NOW.replace(hour=10)
        end = start + timedelta(days=1)
        self.raw(start=start)
        self.raw(owner=self.second, resource=self.room2, start=start, status="CANCELLED")
        self.raw(owner=self.second, resource=self.room2, start=end)
        client = APIClient()
        self.assertEqual(client.login(self.admin).status_code, 200)
        with patch("booking.clock.now", return_value=NOW):
            response = client.request("GET", f"/api/analytics?start_at={epoch(start)}&end_at={epoch(end)}")
            empty_range = client.request("GET", f"/api/analytics?start_at={epoch(end)}&end_at={epoch(end)}")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual(data["period"], {"start_at": epoch(start), "end_at": epoch(end), "timezone": "UTC"})
        self.assertEqual(data["summary"]["total_bookings"], 2)
        self.assertEqual(data["summary"]["cancelled"], 1)
        self.assertEqual(data["by_hour"], [{"hour": 10, "booking_count": 1}])
        self.assertEqual(data["by_day"], [{"date": start.date().isoformat(), "booking_count": 1}])
        resource_counts = {row["resource_id"]: row["booking_count"] for row in data["by_resource"]}
        self.assertEqual((resource_counts[self.room.pk], resource_counts[self.room2.pk]), (1, 0))
        self.assertEqual(empty_range.status_code, 422, empty_range.content)
        self.assertEqual(empty_range.json()["error"]["code"], "INVALID_PERIOD")
