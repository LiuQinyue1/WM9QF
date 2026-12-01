"""资源多态：不同资源说明各自预约单位和能力，共用一致的排期规则。"""
from dataclasses import dataclass
from typing import ClassVar


@dataclass
class Resource:
    record: dict
    booking_hint: ClassVar[str] = 'Reserve this resource for your selected time.'
    capabilities: ClassVar[tuple] = ('exclusive_booking',)

    @classmethod
    def from_row(cls, row):
        data = dict(row)
        concrete = RESOURCE_CLASSES.get(data.get('type_code'), cls)
        return concrete(data)

    def as_dict(self):
        return {**self.record, 'booking_hint': self.booking_hint, 'capabilities': list(self.capabilities)}


class StudyRoom(Resource):
    booking_hint = 'Reserve the whole study room; fixed seats in this room become unavailable.'
    capabilities = ('exclusive_booking', 'whole_room', 'quiet_study')


class ComputerLab(Resource):
    booking_hint = 'Reserve the whole lab, or choose an individual computer seat.'
    capabilities = ('exclusive_booking', 'whole_room', 'contains_computer_seats')


class ComputerSeat(Resource):
    booking_hint = 'Reserve one fixed computer seat. Unavailable when its room is booked or occupied by teaching.'
    capabilities = ('exclusive_booking', 'individual_seat', 'requires_parent_room')


class SpecialistEquipment(Resource):
    booking_hint = 'Reserve this specific equipment unit; check local training requirements before use.'
    capabilities = ('exclusive_booking', 'equipment_unit')


class AcademicSupportSession(Resource):
    booking_hint = 'Reserve one exclusive academic-support appointment; this prototype does not manage group capacity.'
    capabilities = ('exclusive_booking', 'support_appointment')


class GroupWorkSpace(Resource):
    booking_hint = 'Reserve the whole group-work space for your team.'
    capabilities = ('exclusive_booking', 'collaborative_space')


RESOURCE_CLASSES = dict(ROOM=StudyRoom, COMPUTER_LAB=ComputerLab, COMPUTER_SEAT=ComputerSeat,
                       EQUIPMENT=SpecialistEquipment, ACADEMIC_SUPPORT=AcademicSupportSession,
                       GROUP_SPACE=GroupWorkSpace)
