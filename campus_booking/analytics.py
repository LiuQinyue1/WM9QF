"""聚合统计：预约次数、预订时长和实际使用时长分别计算，不称为利用率。"""

from collections import Counter
from datetime import datetime, timedelta

from .errors import AppError


class AnalyticsService:
    """只返回汇总结果；不输出用户姓名、邮箱、预约原因或个人 ID。"""

    def __init__(self, db, clock, policy):
        self.db = db
        self.clock = clock
        self.policy = policy

    @staticmethod
    def _timestamp(params, key, default):
        if key not in params:
            return default
        value = params[key]
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise AppError(422, "INVALID_PERIOD", f"{key} must be an integer UTC timestamp.")
        if isinstance(value, str):
            value = value.strip()
            if not value.isascii() or not value.isdigit():
                raise AppError(422, "INVALID_PERIOD", f"{key} must be an integer UTC timestamp.")
            value = int(value)
        if not 0 <= value <= 253402300799:
            raise AppError(422, "INVALID_PERIOD", f"{key} is outside the supported date range.")
        return value

    def _period(self, params):
        now = int(self.clock())
        end = self._timestamp(params, "end_at", now)
        start = self._timestamp(params, "start_at", max(0, end - 30 * 86400))
        if start >= end:
            raise AppError(422, "INVALID_PERIOD", "The report end must be after its start.")
        if end - start > 366 * 86400:
            raise AppError(422, "INVALID_PERIOD", "Choose a report period of at most 366 days.")
        return start, end

    def _day_counts(self, start, end, counts):
        """补齐范围中的零预约日期；按校园本地日期分组，而非服务器时区。"""
        first = datetime.fromtimestamp(start, self.policy.timezone).date()
        last = datetime.fromtimestamp(end - 1, self.policy.timezone).date()
        result = []
        day = first
        while day <= last:
            key = day.isoformat()
            result.append({"date": key, "count": counts[key]})
            if day == last:
                break
            day += timedelta(days=1)
        return result

    def _add_hourly(self, hours, start, end):
        """London 的整点与 UTC 整点一致；逐实际小时分段也正确处理夏令时重复小时。"""
        cursor = start
        while cursor < end:
            next_hour = min(end, (cursor // 3600 + 1) * 3600)
            hour = datetime.fromtimestamp(cursor, self.policy.timezone).hour
            hours[hour] += (next_hour - cursor) / 3600
            cursor = next_hour

    def analytics(self, actor, params):
        if not actor or not actor.get("user_id"):
            raise AppError(401, "AUTH_REQUIRED", "Please sign in to view analytics.")
        if not actor.get("is_active", True):
            raise AppError(403, "ACCOUNT_INACTIVE", "This account is inactive.")
        params = params or {}
        start, end = self._period(params)
        with self.db.connection() as conn:
            resources = conn.execute(
                "SELECT r.resource_id,r.resource_name,t.type_code "
                "FROM resource_info r JOIN resource_type_info t USING(resource_type_id) "
                "ORDER BY r.resource_id"
            ).fetchall()
            programmes = conn.execute(
                "SELECT programme_id,programme_name FROM programme_info ORDER BY programme_name"
            ).fetchall()
            # 三类范围不同：次数按预约开始时刻；小时图按预订区间；实际时长按签到区间。
            rows = conn.execute(
                "SELECT b.booking_status,b.resource_id,b.start_at,b.end_at,b.checkin_at,b.checkout_at,"
                "u.programme_id FROM booking_resource_info b "
                "JOIN user_info u USING(user_id) "
                "WHERE (b.start_at>=? AND b.start_at<?) "
                "OR (b.booking_status IN ('BOOKED','CHECKED_IN','COMPLETED') "
                "    AND b.start_at<? AND b.end_at>?) "
                "OR (b.booking_status='COMPLETED' AND b.checkin_at<? AND b.checkout_at>?)",
                (start, end, end, start, end, start),
            ).fetchall()

        summary = {"total_bookings": 0, "cancelled": 0, "no_shows": 0, "completed": 0,
                   "actual_hours": 0.0}
        by_resource = {
            row["resource_id"]: {"resource_id": row["resource_id"],
                                 "resource_name": row["resource_name"],
                                 "type_code": row["type_code"],
                                 "booking_count": 0, "actual_hours": 0.0}
            for row in resources
        }
        days = Counter()
        programme_counts = Counter()
        hours = [0.0] * 24
        status_keys = {"CANCELLED": "cancelled", "NO_SHOW": "no_shows", "COMPLETED": "completed"}
        for row in rows:
            resource = by_resource[row["resource_id"]]
            status = row["booking_status"]
            if start <= row["start_at"] < end:
                summary["total_bookings"] += 1
                resource["booking_count"] += 1
                programme_counts[row["programme_id"]] += 1
                local_day = datetime.fromtimestamp(row["start_at"], self.policy.timezone).date().isoformat()
                days[local_day] += 1
                if status in status_keys:
                    summary[status_keys[status]] += 1

            if status == "COMPLETED" and row["checkin_at"] is not None and row["checkout_at"] is not None:
                actual = max(0, min(end, row["checkout_at"]) - max(start, row["checkin_at"])) / 3600
                summary["actual_hours"] += actual
                resource["actual_hours"] += actual

            if status in ("BOOKED", "CHECKED_IN", "COMPLETED"):
                clipped_start, clipped_end = max(start, row["start_at"]), min(end, row["end_at"])
                if clipped_start < clipped_end:
                    self._add_hourly(hours, clipped_start, clipped_end)

        summary["actual_hours"] = round(summary["actual_hours"], 6)
        for resource in by_resource.values():
            resource["actual_hours"] = round(resource["actual_hours"], 6)
        return {
            "summary": summary,
            "by_resource": sorted(by_resource.values(),
                                  key=lambda item: (-item["booking_count"], item["resource_name"].casefold(),
                                                    item["resource_id"])),
            "by_day": self._day_counts(start, end, days),
            "by_hour": [{"hour": hour, "booked_hours": round(value, 6)} for hour, value in enumerate(hours)],
            "by_programme": [{"programme_name": row["programme_name"], "count": programme_counts[row["programme_id"]]}
                             for row in programmes],
            "period": {"start_at": start, "end_at": end, "timezone": "Europe/London"},
        }
