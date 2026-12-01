"""资源多态与校园时间规则的独立领域测试。"""

from datetime import datetime, timezone
import unittest

from campus_booking.models import (Resource, StudyRoom, ComputerLab, ComputerSeat,
                                   SpecialistEquipment, AcademicSupportSession, GroupWorkSpace)
from campus_booking.policy import Policy


class ResourceModelTests(unittest.TestCase):
    def test_factory_creates_six_concrete_resource_types_with_capabilities(self):
        expected = {"ROOM": StudyRoom, "COMPUTER_LAB": ComputerLab, "COMPUTER_SEAT": ComputerSeat,
                    "EQUIPMENT": SpecialistEquipment, "ACADEMIC_SUPPORT": AcademicSupportSession,
                    "GROUP_SPACE": GroupWorkSpace}
        hints = set()
        capabilities = set()
        for kind, cls in expected.items():
            with self.subTest(kind=kind):
                resource = Resource.from_row(dict(resource_id=123, resource_name="Domain test", type_code=kind,
                                                  parent_resource_id=None, resource_status="ACTIVE"))
                self.assertIsInstance(resource, cls)
                self.assertTrue(resource.booking_hint)
                self.assertIsInstance(resource.capabilities, tuple)
                hints.add(resource.booking_hint)
                capabilities.add(resource.capabilities)
        self.assertGreater(len(hints), 1)
        self.assertGreater(len(capabilities), 1)


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = Policy()

    def test_checkin_opens_fifteen_minutes_before(self):
        booking = {"start_at": 2000000000, "end_at": 2000003600}
        self.assertEqual(self.policy.checkin_opens(booking), booking["start_at"] - 900)

    def test_deadline_capped_by_short_booking_end(self):
        booking = {"start_at": 2000000000, "end_at": 2000000300}
        self.assertEqual(self.policy.deadline(booking), booking["end_at"])

    def test_calendar_month_clamps_nonleap_february(self):
        start = int(datetime(2030, 1, 31, 12, 15, tzinfo=self.policy.timezone).timestamp())
        end = datetime.fromtimestamp(self.policy.add_calendar_months(start), self.policy.timezone)
        self.assertEqual((end.year, end.month, end.day, end.hour, end.minute), (2030, 2, 28, 12, 15))

    def test_calendar_month_clamps_leap_february(self):
        start = int(datetime(2028, 1, 31, 12, 15, tzinfo=self.policy.timezone).timestamp())
        end = datetime.fromtimestamp(self.policy.add_calendar_months(start), self.policy.timezone)
        self.assertEqual((end.year, end.month, end.day), (2028, 2, 29))

    def test_calendar_month_preserves_campus_wall_clock_across_dst(self):
        start = int(datetime(2030, 3, 15, 12, 15, tzinfo=self.policy.timezone).timestamp())
        end = datetime.fromtimestamp(self.policy.add_calendar_months(start), self.policy.timezone)
        self.assertEqual((end.month, end.day, end.hour, end.minute), (4, 15, 12, 15))
        self.assertEqual(end.utcoffset().total_seconds(), 3600)


if __name__ == "__main__":
    unittest.main(verbosity=2)
