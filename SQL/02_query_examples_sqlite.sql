-- WM9QF / SQLite 3.38+：只读查询与操作模板，UTF-8。
-- 建议直接打开同目录已初始化的 wm9qf_group.sqlite。
-- 在 Auto-commit 模式、任何 BEGIN 之前执行；每个新连接都需要开启外键。
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

-- 1. 检查数据库与外键。foreign_keys 应返回 1；integrity_check 应返回 ok。
SELECT sqlite_version() AS sqlite_version;
PRAGMA foreign_keys;
PRAGMA integrity_check;
PRAGMA foreign_key_check;

-- 2. 查看 10 张业务表（排除 SQLite 自己维护的 sqlite_sequence）。
SELECT name FROM sqlite_schema
WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name;

-- 3. 资源目录。
SELECT r.resource_id, r.resource_code, r.resource_name, t.type_code,
       r.parent_resource_id, p.resource_name AS parent_room,
       d.resource_department_name, r.resource_status
FROM resource_info r
JOIN resource_type_info t USING (resource_type_id)
JOIN resource_department_info d USING (resource_department_id)
LEFT JOIN resource_info p ON p.resource_id = r.parent_resource_id
ORDER BY coalesce(r.parent_resource_id, r.resource_id), r.resource_id;

-- 4. 从现在起一小时内可用的资源。
-- 比较使用 UTC Unix 秒；同一资源或直接父子资源冲突，兄弟桌位不冲突。
WITH requested AS (SELECT unixepoch() AS start_at, unixepoch() + 3600 AS end_at)
SELECT r.resource_id, r.resource_code, r.resource_name
FROM resource_info r
LEFT JOIN resource_info p ON p.resource_id = r.parent_resource_id
CROSS JOIN requested q
WHERE r.resource_status = 'ACTIVE'
  AND (p.resource_id IS NULL OR p.resource_status = 'ACTIVE')
  AND NOT EXISTS (
      SELECT 1 FROM booking_resource_info b
      JOIN resource_info br ON br.resource_id = b.resource_id
      WHERE b.booking_status IN ('BOOKED','CHECKED_IN')
        AND b.start_at < q.end_at AND b.end_at > q.start_at
        AND (br.resource_id = r.resource_id OR br.parent_resource_id = r.resource_id
             OR r.parent_resource_id = br.resource_id)
  )
  AND NOT EXISTS (
      SELECT 1 FROM course_session s
      JOIN resource_info sr ON sr.resource_id = s.resource_id
      WHERE s.session_status = 'SCHEDULED'
        AND s.start_at < q.end_at AND s.end_at > q.start_at
        AND (sr.resource_id = r.resource_id OR sr.parent_resource_id = r.resource_id
             OR r.parent_resource_id = sr.resource_id)
  )
ORDER BY r.resource_code;

-- 5. 资源预约统计，包含零预约资源。
-- 整间与桌位分别记录，不把整间预约复制为每个桌位的预约；这是预约统计，不是利用率。
SELECT r.resource_id, r.resource_name, t.type_code,
       count(b.booking_id) AS total_requests,
       count(b.booking_id) FILTER (WHERE b.booking_status = 'CANCELLED') AS cancelled,
       count(b.booking_id) FILTER (WHERE b.booking_status = 'NO_SHOW') AS no_show,
       count(b.booking_id) FILTER (WHERE b.booking_status = 'COMPLETED') AS completed,
       coalesce(sum((b.checkout_at - b.checkin_at) / 3600.0)
           FILTER (WHERE b.booking_status = 'COMPLETED'), 0) AS completed_actual_hours
FROM resource_info r
JOIN resource_type_info t USING (resource_type_id)
LEFT JOIN booking_resource_info b ON b.resource_id = r.resource_id
GROUP BY r.resource_id, r.resource_name, t.type_code
ORDER BY total_requests DESC, r.resource_id;

-- 6. 日期显示示例：datetime(...,'unixepoch') 返回 UTC。
SELECT booking_id, user_id, resource_id, booking_status,
       datetime(start_at,'unixepoch') AS start_utc,
       datetime(end_at,'unixepoch') AS end_utc,
       datetime(checkin_at,'unixepoch') AS checkin_utc,
       datetime(checkout_at,'unixepoch') AS checkout_utc
FROM booking_resource_info ORDER BY start_at DESC;

-- 以下操作模板默认注释，不会在整文件执行时修改数据。
-- :user_id / :resource_id / :booking_id 是绑定参数，不要拼接用户输入。
-- 用户权限必须由可信的应用验证；视图本身没有隔离用户。
/*
-- 我的当前预约与历史预约：
SELECT * FROM current_bookings WHERE user_id = :user_id ORDER BY start_at;
SELECT * FROM booking_history WHERE user_id = :user_id ORDER BY start_at DESC;

-- 创建预约：使用 Unix 秒。示例时刻明确带 +00:00，避免误认本地时区。
BEGIN IMMEDIATE;
INSERT INTO booking_resource_info(user_id,resource_id,start_at,end_at,booking_reason)
VALUES (:user_id,:resource_id,unixepoch('2035-01-15T09:00:00+00:00'),
        unixepoch('2035-01-15T10:00:00+00:00'),'Group discussion');
COMMIT;

-- 签到：状态与真实签到时刻必须在同一条 UPDATE 中写入。
UPDATE booking_resource_info
SET booking_status='CHECKED_IN', checkin_at=unixepoch(), updated_at=unixepoch()
WHERE booking_id=:booking_id AND user_id=:user_id AND booking_status='BOOKED';

-- 签退：同一记录进入历史视图。
UPDATE booking_resource_info
SET booking_status='COMPLETED', checkout_at=unixepoch(), updated_at=unixepoch()
WHERE booking_id=:booking_id AND user_id=:user_id AND booking_status='CHECKED_IN';

-- 取消：保留记录。所有 UPDATE 都应检查受影响行数，0 行不是成功。
UPDATE booking_resource_info SET booking_status='CANCELLED', updated_at=unixepoch()
WHERE booking_id=:booking_id AND user_id=:user_id AND booking_status='BOOKED';
*/
