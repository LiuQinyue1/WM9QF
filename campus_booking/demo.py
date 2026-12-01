"""独立、可辨识的虚构演示数据；绝不向有业务数据的数据库混入示例。"""

from __future__ import annotations

from datetime import datetime, timedelta
import time

from .auth import hash_password
from .policy import Policy

DEMO_PASSWORD = "DemoCampus!2026"
_ACCOUNTS = (
    {"label": "Demo administrator", "identifier": "admin@campus.demo", "role_code": "TEACHER", "is_admin": True},
    {"label": "Demo student", "identifier": "student@campus.demo", "role_code": "STUDENT", "is_admin": False},
    {"label": "Demo teacher · WMG resource manager", "identifier": "teacher@campus.demo", "role_code": "TEACHER", "is_admin": False},
)


def demo_accounts():
    return [dict(item, password=DEMO_PASSWORD) for item in _ACCOUNTS]


def seed_demo(db, clock=None, policy=None) -> bool:
    """返回是否为已标记演示库；已有演示库保留用户操作，不重新插入。"""
    now = int((clock or time.time)())
    settings = policy or Policy()
    zone = settings.timezone
    local_now = datetime.fromtimestamp(now, zone)
    monday = local_now.date() - timedelta(days=local_now.weekday())

    def at(day, hour, minute=0):
        return int(datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone).timestamp())

    with db.transaction() as connection:
        marker = connection.execute("SELECT value FROM app_metadata WHERE key='demo_mode'").fetchone()
        if marker:
            return marker[0] == "1"
        business_tables = ("user_info", "programme_info", "resource_department_info", "resource_info",
                           "course_info", "course_session", "booking_resource_info", "department_manager")
        if any(connection.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() for table in business_tables):
            return False

        roles = {row["role_code"]: row["role_id"] for row in connection.execute("SELECT * FROM role_info")}
        types = {row["type_code"]: row["resource_type_id"] for row in connection.execute("SELECT * FROM resource_type_info")}
        programmes = {}
        for code, name in (("DEMO-AI", "Artificial Intelligence"), ("DEMO-ENG", "Engineering Management"),
                           ("DEMO-BUS", "Business Analytics")):
            programmes[code] = connection.execute(
                "INSERT INTO programme_info(programme_code,programme_name) VALUES (?,?)", (code, name)).lastrowid
        departments = {}
        for code, name in (("WMG", "WMG Learning Resources"), ("LIBRARY", "Library & Student Services"),
                           ("ENGINEERING", "Engineering Resources")):
            departments[code] = connection.execute(
                "INSERT INTO resource_department_info(department_code,resource_department_name) VALUES (?,?)", (code, name)).lastrowid

        users = {}
        people = (
            ("ADMIN-DEMO", "Morgan Admin (Demo)", "admin@campus.demo", "TEACHER", "DEMO-AI", 1),
            ("STUDENT-DEMO", "Alex Student (Demo)", "student@campus.demo", "STUDENT", "DEMO-AI", 0),
            ("TEACHER-DEMO", "Jamie Teacher (Demo)", "teacher@campus.demo", "TEACHER", "DEMO-ENG", 0),
            ("STUDENT-DEMO-2", "Sam Chen (Demo)", "sam@campus.demo", "STUDENT", "DEMO-BUS", 0),
            ("STUDENT-DEMO-3", "Riley Patel (Demo)", "riley@campus.demo", "STUDENT", "DEMO-ENG", 0),
        )
        for school_id, name, email, role, programme, admin in people:
            users[email] = connection.execute(
                "INSERT INTO user_info(school_id,user_name,email_address,password_hash,role_id,programme_id,is_admin,created_at) "
                "VALUES (?,?,?,?,?,?,?,?)", (school_id, name, email, hash_password(DEMO_PASSWORD), roles[role],
                                             programmes[programme], admin, now)).lastrowid
        connection.execute("INSERT INTO department_manager VALUES (?,?)",
                           (users["teacher@campus.demo"], departments["WMG"]))

        resources = {}

        def resource(code, name, kind, department, location, parent=None, status="ACTIVE"):
            resources[code] = connection.execute(
                "INSERT INTO resource_info(resource_code,resource_name,resource_type_id,resource_department_id,"
                "parent_resource_id,resource_status,location) VALUES (?,?,?,?,?,?,?)",
                (code, name, types[kind], departments[department], resources.get(parent), status, location)).lastrowid

        resource("SR-101", "Quiet Study Room", "ROOM", "LIBRARY", "Learning Centre · Level 1")
        resource("SR-102", "Focus Room", "ROOM", "LIBRARY", "Learning Centre · Level 1")
        resource("LAB-201", "Innovation Computer Lab", "COMPUTER_LAB", "WMG", "WMG Building · Level 2")
        for index in range(1, 5):
            resource(f"LAB-201-PC{index:02}", f"Innovation Lab · Workstation {index:02}", "COMPUTER_SEAT", "WMG",
                     "WMG Building · Level 2", parent="LAB-201")
        resource("LAB-301", "Engineering Computer Lab", "COMPUTER_LAB", "ENGINEERING", "Engineering Building · Level 3")
        for index in range(1, 3):
            resource(f"LAB-301-PC{index:02}", f"Engineering Lab · Workstation {index:02}", "COMPUTER_SEAT", "ENGINEERING",
                     "Engineering Building · Level 3", parent="LAB-301")
        resource("EQ-01", "Portable 3D Scanner", "EQUIPMENT", "ENGINEERING", "Engineering Resource Desk")
        resource("EQ-02", "VR Development Kit", "EQUIPMENT", "WMG", "WMG Resource Desk")
        resource("EQ-03", "Digital Camera Kit", "EQUIPMENT", "WMG", "WMG Resource Desk", status="MAINTENANCE")
        resource("AS-01", "Academic Writing Consultation", "ACADEMIC_SUPPORT", "LIBRARY", "Student Support · Desk 2")
        resource("GW-01", "Collaboration Studio", "GROUP_SPACE", "WMG", "WMG Building · Ground Floor")
        courses = {}
        for code, name in (("WM9QF-DEMO", "Programming for Artificial Intelligence"),
                           ("WM9QE-DEMO", "Applied Statistics for AI"), ("ENG-DEMO", "Engineering Design Workshop")):
            courses[code] = connection.execute("INSERT INTO course_info(course_code,course_name) VALUES (?,?)",
                                               (code, name)).lastrowid

        def book(email, resource_code, start, end, reason, status="BOOKED", course=None):
            record_id = connection.execute(
                "INSERT INTO booking_resource_info(user_id,resource_id,start_at,end_at,booking_reason,course_id,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?)", (users[email], resources[resource_code], start, end, reason,
                                              courses.get(course), min(now, start - 3600), now)).lastrowid
            if status in {"CHECKED_IN", "COMPLETED"}:
                connection.execute("UPDATE booking_resource_info SET booking_status='CHECKED_IN',checkin_at=? WHERE booking_id=?",
                                   (start, record_id))
            if status == "COMPLETED":
                connection.execute("UPDATE booking_resource_info SET booking_status='COMPLETED',checkout_at=? WHERE booking_id=?",
                                   (end - 300, record_id))
            elif status in {"CANCELLED", "NO_SHOW"}:
                connection.execute("UPDATE booking_resource_info SET booking_status=? WHERE booking_id=?", (status, record_id))
            return record_id

        # 历史使用量与取消数据，分布在当前日期之前四周，全部为虚构记录。
        history_resources = ("SR-101", "EQ-01", "AS-01", "GW-01", "LAB-201-PC01")
        history_users = ("student@campus.demo", "sam@campus.demo", "riley@campus.demo", "teacher@campus.demo")
        for index in range(24):
            day = local_now.date() - timedelta(days=24 - index)
            start = at(day, 9 + index % 6)
            status = "CANCELLED" if index % 7 == 0 else "COMPLETED"
            if index in {5, 16}:
                status = "NO_SHOW"
            book(history_users[index % 4], history_resources[index % 5], start, start + (1 + index % 2) * 3600,
                 "Synthetic demo · independent study" if index % 2 else "Synthetic demo · group coursework", status)

        # 当前周的课表与未来预约。课表会真实阻止相应房间和子桌位预约。
        for offset in range(5):
            day = monday + timedelta(days=offset)
            code = "LAB-201" if offset % 2 == 0 else "LAB-301"
            course = "WM9QF-DEMO" if offset % 2 == 0 else "ENG-DEMO"
            connection.execute("INSERT INTO course_session(course_id,resource_id,start_at,end_at,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                               (courses[course], resources[code], at(day, 10), at(day, 12), now, now))
            for hour, res, email, reason in (
                (9, "SR-101", "sam@campus.demo", "Synthetic demo · research reading"),
                (13, "GW-01", "student@campus.demo", "Synthetic demo · group assignment planning"),
                (15, "AS-01", "riley@campus.demo", "Synthetic demo · academic writing support"),
            ):
                start = at(day, hour)
                if start > now + 3600:
                    book(email, res, start, start + 3600, reason)

        # 保证首次启动时能演示签到与签退，采用不同的专用资源避免与课表冲突。
        next_slot = ((now + 899) // 900) * 900
        book("student@campus.demo", "SR-102", next_slot, next_slot + 3600,
             "Synthetic demo · ready to check in")
        occupied_start = (now // 900) * 900 - 900
        book("student@campus.demo", "EQ-02", occupied_start, occupied_start + 7200,
             "Synthetic demo · checked-in equipment session", "CHECKED_IN")
        # 下周另有规划记录，使周导航和趋势展示始终有可查看内容。
        for offset in (7, 8, 9):
            day = monday + timedelta(days=offset)
            book("student@campus.demo", "LAB-201-PC02", at(day, 14), at(day, 16),
                 "Synthetic demo · Python coursework", course="WM9QF-DEMO")
        connection.execute("INSERT INTO app_metadata(key,value) VALUES ('demo_mode','1')")
        connection.execute("INSERT INTO app_metadata(key,value) VALUES ('demo_seeded_at',?)", (str(now),))
    return True
