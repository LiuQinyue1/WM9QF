-- WM9QF Campus Learning Resource Management System
-- SQLite 原生版本；UTF-8。需要 SQLite 3.38+（STRICT 表及 unixepoch）。
-- 首次建库脚本：在一个新的空 .sqlite 文件中执行整份脚本。
-- 不包含 DROP 或覆盖操作；已有表时停止执行，必要时 ROLLBACK。
--
-- 每个连接都必须在事务开始前启用 PRAGMA foreign_keys = ON。
-- SQLite 同时只允许一个写事务；多语句预约操作使用 BEGIN IMMEDIATE，
-- 并处理 SQLITE_BUSY：回滚后重试整个事务，不能把锁错误当作成功。
-- 本脚本的冲突检查位于写入触发器中，不依赖先查询空闲后再插入。
--
-- 所有 *_at 字段统一保存 UTC Unix 时间戳，单位为整数秒。
-- SQL 示例：unixepoch('2035-01-01 09:00:00')；显示用 datetime(start_at,'unixepoch')。
-- 签到/签退必须在同一条 UPDATE 中同时设置状态和实际时间：
-- UPDATE booking_resource_info SET booking_status='CHECKED_IN',
--     checkin_at=unixepoch(), updated_at=unixepoch() WHERE booking_id=?;
-- UPDATE booking_resource_info SET booking_status='COMPLETED',
--     checkout_at=unixepoch(), updated_at=unixepoch() WHERE booking_id=?;
-- updated_at 由执行更新的应用/SQL 显式维护，不自动填充。
--
-- 两层资源：ROOM / COMPUTER_LAB -> COMPUTER_SEAT。
-- 整间与桌位相互排斥，不同桌位可同时预订。移动设备不使用 parent_resource_id。
-- 一条预约对应一个具体资源；多名额服务、重复课表、审批未加入本版本。
-- 签到宽限、自动 NO_SHOW、每月爽约冻结、15 分钟粒度仍待确认，不自动执行。
--
-- IS_ADMIN 与 DEPARTMENT_MANAGER 保存业务权限，不提供 SQLite 用户级访问控制。
-- 应用必须验证可信登录身份；两张视图包含全部用户记录，不自动筛选本人。
-- PASSWORD_HASH 只保存应用计算的密码哈希；没有预置登录密码。
-- 请使用普通 INSERT/UPDATE；保护性触发器阻止对预约及结构资源进行 REPLACE 覆盖。

PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;
BEGIN IMMEDIATE;

CREATE TABLE role_info (
    role_id INTEGER PRIMARY KEY AUTOINCREMENT CHECK (role_id > 0),
    role_code TEXT NOT NULL UNIQUE CHECK (role_code IN ('STUDENT','TEACHER','OTHER')),
    role_name TEXT NOT NULL CHECK (trim(role_name) <> '')
) STRICT;

CREATE TABLE programme_info (
    programme_id INTEGER PRIMARY KEY AUTOINCREMENT CHECK (programme_id > 0),
    programme_code TEXT NOT NULL UNIQUE CHECK (trim(programme_code) <> ''),
    programme_name TEXT NOT NULL CHECK (trim(programme_name) <> '')
) STRICT;

CREATE TABLE user_info (
    user_id INTEGER PRIMARY KEY AUTOINCREMENT CHECK (user_id > 0),
    school_id TEXT NOT NULL UNIQUE CHECK (trim(school_id) <> ''),
    user_name TEXT NOT NULL CHECK (trim(user_name) <> ''),
    email_address TEXT NOT NULL CHECK (trim(email_address) <> ''),
    password_hash TEXT NOT NULL CHECK (trim(password_hash) <> ''),
    role_id INTEGER NOT NULL REFERENCES role_info(role_id) ON DELETE RESTRICT,
    programme_id INTEGER NOT NULL REFERENCES programme_info(programme_id) ON DELETE RESTRICT,
    is_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0,1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
    created_at INTEGER NOT NULL DEFAULT (unixepoch())
        CHECK (created_at BETWEEN 0 AND 253402300799)
) STRICT;
CREATE UNIQUE INDEX user_email_unique ON user_info (lower(trim(email_address)));

CREATE TABLE resource_department_info (
    resource_department_id INTEGER PRIMARY KEY AUTOINCREMENT CHECK (resource_department_id > 0),
    department_code TEXT NOT NULL UNIQUE CHECK (trim(department_code) <> ''),
    resource_department_name TEXT NOT NULL CHECK (trim(resource_department_name) <> '')
) STRICT;

CREATE TABLE department_manager (
    user_id INTEGER NOT NULL REFERENCES user_info(user_id) ON DELETE RESTRICT,
    resource_department_id INTEGER NOT NULL
        REFERENCES resource_department_info(resource_department_id) ON DELETE RESTRICT,
    PRIMARY KEY (user_id, resource_department_id)
) STRICT;

CREATE TABLE resource_type_info (
    resource_type_id INTEGER PRIMARY KEY AUTOINCREMENT CHECK (resource_type_id > 0),
    type_code TEXT NOT NULL UNIQUE CHECK (type_code IN (
        'ROOM','COMPUTER_LAB','COMPUTER_SEAT','EQUIPMENT','ACADEMIC_SUPPORT','GROUP_SPACE'
    )),
    type_name TEXT NOT NULL CHECK (trim(type_name) <> '')
) STRICT;

CREATE TABLE resource_info (
    resource_id INTEGER PRIMARY KEY AUTOINCREMENT CHECK (resource_id > 0),
    resource_code TEXT NOT NULL UNIQUE CHECK (trim(resource_code) <> ''),
    resource_name TEXT NOT NULL CHECK (trim(resource_name) <> ''),
    resource_type_id INTEGER NOT NULL REFERENCES resource_type_info(resource_type_id) ON DELETE RESTRICT,
    resource_department_id INTEGER NOT NULL
        REFERENCES resource_department_info(resource_department_id) ON DELETE RESTRICT,
    parent_resource_id INTEGER REFERENCES resource_info(resource_id) ON DELETE RESTRICT,
    resource_status TEXT NOT NULL DEFAULT 'ACTIVE'
        CHECK (resource_status IN ('ACTIVE','MAINTENANCE','DISABLED')),
    location TEXT,
    CHECK (parent_resource_id IS NULL OR parent_resource_id <> resource_id)
) STRICT;
CREATE INDEX resource_parent_idx ON resource_info (parent_resource_id);
CREATE INDEX resource_department_idx ON resource_info (resource_department_id);

CREATE TABLE course_info (
    course_id INTEGER PRIMARY KEY AUTOINCREMENT CHECK (course_id > 0),
    course_code TEXT NOT NULL UNIQUE CHECK (trim(course_code) <> ''),
    course_name TEXT NOT NULL CHECK (trim(course_name) <> '')
) STRICT;

CREATE TABLE course_session (
    course_session_id INTEGER PRIMARY KEY AUTOINCREMENT CHECK (course_session_id > 0),
    course_id INTEGER NOT NULL REFERENCES course_info(course_id) ON DELETE RESTRICT,
    resource_id INTEGER NOT NULL REFERENCES resource_info(resource_id) ON DELETE RESTRICT,
    start_at INTEGER NOT NULL,
    end_at INTEGER NOT NULL,
    session_status TEXT NOT NULL DEFAULT 'SCHEDULED'
        CHECK (session_status IN ('SCHEDULED','CANCELLED')),
    created_at INTEGER NOT NULL DEFAULT (unixepoch()),
    updated_at INTEGER NOT NULL DEFAULT (unixepoch()),
    CONSTRAINT course_session_positive_interval CHECK (end_at > start_at),
    CONSTRAINT course_session_valid_timestamps CHECK (
        start_at BETWEEN 0 AND 253402300799 AND end_at BETWEEN 0 AND 253402300799
        AND created_at BETWEEN 0 AND 253402300799 AND updated_at BETWEEN 0 AND 253402300799
    )
) STRICT;

CREATE TABLE booking_resource_info (
    booking_id INTEGER PRIMARY KEY AUTOINCREMENT CHECK (booking_id > 0),
    user_id INTEGER NOT NULL REFERENCES user_info(user_id) ON DELETE RESTRICT,
    resource_id INTEGER NOT NULL REFERENCES resource_info(resource_id) ON DELETE RESTRICT,
    start_at INTEGER NOT NULL,
    end_at INTEGER NOT NULL,
    booking_status TEXT NOT NULL DEFAULT 'BOOKED'
        CHECK (booking_status IN ('BOOKED','CHECKED_IN','COMPLETED','CANCELLED','NO_SHOW')),
    checkin_at INTEGER,
    checkout_at INTEGER,
    course_id INTEGER REFERENCES course_info(course_id) ON DELETE RESTRICT,
    booking_reason TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL DEFAULT (unixepoch()),
    updated_at INTEGER NOT NULL DEFAULT (unixepoch()),
    CONSTRAINT booking_positive_interval CHECK (end_at > start_at),
    CONSTRAINT booking_valid_timestamps CHECK (
        start_at BETWEEN 0 AND 253402300799 AND end_at BETWEEN 0 AND 253402300799
        AND (checkin_at IS NULL OR checkin_at BETWEEN 0 AND 253402300799)
        AND (checkout_at IS NULL OR checkout_at BETWEEN 0 AND 253402300799)
        AND created_at BETWEEN 0 AND 253402300799 AND updated_at BETWEEN 0 AND 253402300799
    ),
    CONSTRAINT booking_checkout_after_checkin CHECK (
        checkout_at IS NULL OR checkout_at >= checkin_at
    ),
    CONSTRAINT booking_attendance_matches_status CHECK (
        (booking_status IN ('BOOKED','CANCELLED','NO_SHOW')
            AND checkin_at IS NULL AND checkout_at IS NULL)
        OR (booking_status='CHECKED_IN' AND checkin_at IS NOT NULL AND checkout_at IS NULL)
        OR (booking_status='COMPLETED' AND checkin_at IS NOT NULL AND checkout_at IS NOT NULL)
    )
) STRICT;

CREATE INDEX booking_user_history_idx
    ON booking_resource_info (user_id, booking_status, start_at DESC);
CREATE INDEX booking_active_resource_time_idx
    ON booking_resource_info (resource_id, start_at, end_at)
    WHERE booking_status IN ('BOOKED','CHECKED_IN');
CREATE INDEX course_active_resource_time_idx
    ON course_session (resource_id, start_at, end_at) WHERE session_status='SCHEDULED';

INSERT INTO role_info(role_code,role_name) VALUES
    ('STUDENT','Student'),('TEACHER','Teacher'),('OTHER','Other');
INSERT INTO resource_type_info(type_code,type_name) VALUES
    ('ROOM','Study room'),('COMPUTER_LAB','Computer lab'),
    ('COMPUTER_SEAT','Fixed computer seat'),('EQUIPMENT','Specialist equipment'),
    ('ACADEMIC_SUPPORT','Academic support appointment'),('GROUP_SPACE','Group-work space');

-- 资源类型代码参与层级规则，创建后不可改写；禁止 REPLACE 绕过 UPDATE 检查。
CREATE TRIGGER resource_type_before_insert
BEFORE INSERT ON resource_type_info
BEGIN
    SELECT RAISE(ABORT,'DUPLICATE_RESOURCE_TYPE')
    WHERE EXISTS (SELECT 1 FROM resource_type_info
                  WHERE resource_type_id=NEW.resource_type_id OR type_code=NEW.type_code);
END;
CREATE TRIGGER resource_type_before_update
BEFORE UPDATE ON resource_type_info
BEGIN
    SELECT RAISE(ABORT,'RESOURCE_TYPE_CODE_IMMUTABLE')
    WHERE NEW.resource_type_id IS NOT OLD.resource_type_id OR NEW.type_code IS NOT OLD.type_code;
END;

-- 只允许两层固定电脑桌位归属，不把便携设备的存放位置作为互斥关系。
CREATE TRIGGER resource_before_insert
BEFORE INSERT ON resource_info
BEGIN
    SELECT RAISE(ABORT,'DUPLICATE_RESOURCE')
    WHERE EXISTS (SELECT 1 FROM resource_info
                  WHERE resource_id=NEW.resource_id OR resource_code=NEW.resource_code);
    SELECT RAISE(ABORT,'INVALID_RESOURCE_HIERARCHY')
    WHERE NEW.parent_resource_id IS NULL
      AND (SELECT type_code FROM resource_type_info WHERE resource_type_id=NEW.resource_type_id)='COMPUTER_SEAT';
    SELECT RAISE(ABORT,'PARENT_RESOURCE_NOT_FOUND')
    WHERE NEW.parent_resource_id IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM resource_info WHERE resource_id=NEW.parent_resource_id);
    SELECT RAISE(ABORT,'INVALID_RESOURCE_HIERARCHY')
    WHERE NEW.parent_resource_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM resource_info p
        JOIN resource_type_info pt ON pt.resource_type_id=p.resource_type_id
        JOIN resource_type_info ct ON ct.resource_type_id=NEW.resource_type_id
        WHERE p.resource_id=NEW.parent_resource_id
          AND ct.type_code='COMPUTER_SEAT'
          AND pt.type_code IN ('ROOM','COMPUTER_LAB') AND p.parent_resource_id IS NULL
    );
END;
CREATE TRIGGER resource_before_update
BEFORE UPDATE ON resource_info
BEGIN
    SELECT RAISE(ABORT,'RESOURCE_STRUCTURE_IMMUTABLE')
    WHERE NEW.resource_id IS NOT OLD.resource_id
       OR NEW.resource_type_id IS NOT OLD.resource_type_id
       OR NEW.parent_resource_id IS NOT OLD.parent_resource_id;
    SELECT RAISE(ABORT,'DUPLICATE_RESOURCE')
    WHERE EXISTS (SELECT 1 FROM resource_info
                  WHERE resource_code=NEW.resource_code AND resource_id<>OLD.resource_id);
END;

-- 时间冲突统一采用 existing_start < new_end AND existing_end > new_start。
-- 当前预约 BOOKED/CHECKED_IN 才占用未来时段；签退后可重订剩余时段。

CREATE TRIGGER booking_before_insert
BEFORE INSERT ON booking_resource_info
BEGIN
    SELECT RAISE(ABORT,'DUPLICATE_BOOKING_ID')
    WHERE EXISTS (SELECT 1 FROM booking_resource_info WHERE booking_id=NEW.booking_id);
    SELECT RAISE(ABORT,'NEW_BOOKING_MUST_BE_BOOKED') WHERE NEW.booking_status<>'BOOKED';

    SELECT RAISE(ABORT,'USER_NOT_FOUND')
    WHERE NEW.booking_status IN ('BOOKED','CHECKED_IN') AND NOT EXISTS (SELECT 1 FROM user_info WHERE user_id=NEW.user_id);
    SELECT RAISE(ABORT,'USER_INACTIVE')
    WHERE NEW.booking_status IN ('BOOKED','CHECKED_IN') AND EXISTS (SELECT 1 FROM user_info WHERE user_id=NEW.user_id AND is_active=0);

    SELECT RAISE(ABORT,'RESOURCE_NOT_FOUND')
    WHERE NEW.booking_status IN ('BOOKED','CHECKED_IN') AND NOT EXISTS (
        SELECT 1 FROM resource_info WHERE resource_id=NEW.resource_id
    );
    SELECT RAISE(ABORT,'RESOURCE_UNAVAILABLE')
    WHERE NEW.booking_status IN ('BOOKED','CHECKED_IN') AND EXISTS (
        SELECT 1 FROM resource_info r
        LEFT JOIN resource_info p ON p.resource_id=r.parent_resource_id
        WHERE r.resource_id=NEW.resource_id
          AND (r.resource_status<>'ACTIVE' OR (p.resource_id IS NOT NULL AND p.resource_status<>'ACTIVE'))
    );

    SELECT RAISE(ABORT,'BOOKING_CONFLICT')
    WHERE NEW.booking_status IN ('BOOKED','CHECKED_IN') AND EXISTS (
        SELECT 1 FROM booking_resource_info b
        JOIN resource_info existing_resource ON existing_resource.resource_id=b.resource_id
        JOIN resource_info requested_resource ON requested_resource.resource_id=NEW.resource_id
        WHERE b.booking_status IN ('BOOKED','CHECKED_IN')
          
          AND b.start_at<NEW.end_at AND b.end_at>NEW.start_at
          AND (b.resource_id=NEW.resource_id
               OR existing_resource.parent_resource_id=NEW.resource_id
               OR requested_resource.parent_resource_id=b.resource_id)
    );
    SELECT RAISE(ABORT,'COURSE_CONFLICT')
    WHERE NEW.booking_status IN ('BOOKED','CHECKED_IN') AND EXISTS (
        SELECT 1 FROM course_session s
        JOIN resource_info existing_resource ON existing_resource.resource_id=s.resource_id
        JOIN resource_info requested_resource ON requested_resource.resource_id=NEW.resource_id
        WHERE s.session_status='SCHEDULED'
          
          AND s.start_at<NEW.end_at AND s.end_at>NEW.start_at
          AND (s.resource_id=NEW.resource_id
               OR existing_resource.parent_resource_id=NEW.resource_id
               OR requested_resource.parent_resource_id=s.resource_id)
    );

END;

CREATE TRIGGER booking_before_update
BEFORE UPDATE ON booking_resource_info
BEGIN
    SELECT RAISE(ABORT,'HISTORY_IMMUTABLE')
    WHERE OLD.booking_status IN ('COMPLETED','CANCELLED','NO_SHOW');
    SELECT RAISE(ABORT,'BOOKING_IDENTITY_IMMUTABLE')
    WHERE NEW.booking_id IS NOT OLD.booking_id OR NEW.created_at IS NOT OLD.created_at;
    SELECT RAISE(ABORT,'INVALID_BOOKING_TRANSITION')
    WHERE NOT (
        (OLD.booking_status='BOOKED' AND NEW.booking_status IN ('BOOKED','CHECKED_IN','CANCELLED','NO_SHOW'))
        OR (OLD.booking_status='CHECKED_IN' AND NEW.booking_status IN ('CHECKED_IN','COMPLETED'))
    );
    SELECT RAISE(ABORT,'BOOKING_TRANSITION_DETAILS_IMMUTABLE')
    WHERE OLD.booking_status='BOOKED' AND NEW.booking_status<>'BOOKED' AND (
        NEW.user_id IS NOT OLD.user_id OR NEW.resource_id IS NOT OLD.resource_id
        OR NEW.start_at IS NOT OLD.start_at OR NEW.end_at IS NOT OLD.end_at
        OR NEW.course_id IS NOT OLD.course_id OR NEW.booking_reason IS NOT OLD.booking_reason
    );
    SELECT RAISE(ABORT,'CHECKED_IN_BOOKING_IMMUTABLE')
    WHERE OLD.booking_status='CHECKED_IN' AND (
        NEW.user_id IS NOT OLD.user_id OR NEW.resource_id IS NOT OLD.resource_id
        OR NEW.start_at IS NOT OLD.start_at OR NEW.end_at IS NOT OLD.end_at
        OR NEW.course_id IS NOT OLD.course_id OR NEW.checkin_at IS NOT OLD.checkin_at
    );

    SELECT RAISE(ABORT,'USER_NOT_FOUND')
    WHERE NEW.booking_status IN ('BOOKED','CHECKED_IN') AND NOT EXISTS (SELECT 1 FROM user_info WHERE user_id=NEW.user_id);
    SELECT RAISE(ABORT,'USER_INACTIVE')
    WHERE NEW.booking_status IN ('BOOKED','CHECKED_IN') AND EXISTS (SELECT 1 FROM user_info WHERE user_id=NEW.user_id AND is_active=0);

    SELECT RAISE(ABORT,'RESOURCE_NOT_FOUND')
    WHERE NEW.booking_status IN ('BOOKED','CHECKED_IN') AND NOT EXISTS (
        SELECT 1 FROM resource_info WHERE resource_id=NEW.resource_id
    );
    SELECT RAISE(ABORT,'RESOURCE_UNAVAILABLE')
    WHERE NEW.booking_status IN ('BOOKED','CHECKED_IN') AND EXISTS (
        SELECT 1 FROM resource_info r
        LEFT JOIN resource_info p ON p.resource_id=r.parent_resource_id
        WHERE r.resource_id=NEW.resource_id
          AND (r.resource_status<>'ACTIVE' OR (p.resource_id IS NOT NULL AND p.resource_status<>'ACTIVE'))
    );

    SELECT RAISE(ABORT,'BOOKING_CONFLICT')
    WHERE NEW.booking_status IN ('BOOKED','CHECKED_IN') AND EXISTS (
        SELECT 1 FROM booking_resource_info b
        JOIN resource_info existing_resource ON existing_resource.resource_id=b.resource_id
        JOIN resource_info requested_resource ON requested_resource.resource_id=NEW.resource_id
        WHERE b.booking_status IN ('BOOKED','CHECKED_IN')
          AND b.booking_id<>NEW.booking_id
          AND b.start_at<NEW.end_at AND b.end_at>NEW.start_at
          AND (b.resource_id=NEW.resource_id
               OR existing_resource.parent_resource_id=NEW.resource_id
               OR requested_resource.parent_resource_id=b.resource_id)
    );
    SELECT RAISE(ABORT,'COURSE_CONFLICT')
    WHERE NEW.booking_status IN ('BOOKED','CHECKED_IN') AND EXISTS (
        SELECT 1 FROM course_session s
        JOIN resource_info existing_resource ON existing_resource.resource_id=s.resource_id
        JOIN resource_info requested_resource ON requested_resource.resource_id=NEW.resource_id
        WHERE s.session_status='SCHEDULED'
          
          AND s.start_at<NEW.end_at AND s.end_at>NEW.start_at
          AND (s.resource_id=NEW.resource_id
               OR existing_resource.parent_resource_id=NEW.resource_id
               OR requested_resource.parent_resource_id=s.resource_id)
    );

END;
CREATE TRIGGER booking_before_delete
BEFORE DELETE ON booking_resource_info
BEGIN
    SELECT RAISE(ABORT,'BOOKING_DELETE_FORBIDDEN') WHERE OLD.booking_status<>'BOOKED';
END;

-- 正常教学占用与个人预约双向检查，插入及修改课表都不能覆盖现有预约。
CREATE TRIGGER course_session_before_insert
BEFORE INSERT ON course_session
BEGIN
    SELECT RAISE(ABORT,'DUPLICATE_COURSE_SESSION_ID')
    WHERE EXISTS (SELECT 1 FROM course_session WHERE course_session_id=NEW.course_session_id);

    SELECT RAISE(ABORT,'RESOURCE_NOT_FOUND')
    WHERE NEW.session_status='SCHEDULED' AND NOT EXISTS (
        SELECT 1 FROM resource_info WHERE resource_id=NEW.resource_id
    );
    SELECT RAISE(ABORT,'RESOURCE_UNAVAILABLE')
    WHERE NEW.session_status='SCHEDULED' AND EXISTS (
        SELECT 1 FROM resource_info r
        LEFT JOIN resource_info p ON p.resource_id=r.parent_resource_id
        WHERE r.resource_id=NEW.resource_id
          AND (r.resource_status<>'ACTIVE' OR (p.resource_id IS NOT NULL AND p.resource_status<>'ACTIVE'))
    );

    SELECT RAISE(ABORT,'BOOKING_CONFLICT')
    WHERE NEW.session_status='SCHEDULED' AND EXISTS (
        SELECT 1 FROM booking_resource_info b
        JOIN resource_info existing_resource ON existing_resource.resource_id=b.resource_id
        JOIN resource_info requested_resource ON requested_resource.resource_id=NEW.resource_id
        WHERE b.booking_status IN ('BOOKED','CHECKED_IN')
          
          AND b.start_at<NEW.end_at AND b.end_at>NEW.start_at
          AND (b.resource_id=NEW.resource_id
               OR existing_resource.parent_resource_id=NEW.resource_id
               OR requested_resource.parent_resource_id=b.resource_id)
    );
    SELECT RAISE(ABORT,'COURSE_CONFLICT')
    WHERE NEW.session_status='SCHEDULED' AND EXISTS (
        SELECT 1 FROM course_session s
        JOIN resource_info existing_resource ON existing_resource.resource_id=s.resource_id
        JOIN resource_info requested_resource ON requested_resource.resource_id=NEW.resource_id
        WHERE s.session_status='SCHEDULED'
          
          AND s.start_at<NEW.end_at AND s.end_at>NEW.start_at
          AND (s.resource_id=NEW.resource_id
               OR existing_resource.parent_resource_id=NEW.resource_id
               OR requested_resource.parent_resource_id=s.resource_id)
    );

END;
CREATE TRIGGER course_session_before_update
BEFORE UPDATE ON course_session
BEGIN
    SELECT RAISE(ABORT,'COURSE_SESSION_IDENTITY_IMMUTABLE')
    WHERE NEW.course_session_id IS NOT OLD.course_session_id OR NEW.created_at IS NOT OLD.created_at;

    SELECT RAISE(ABORT,'RESOURCE_NOT_FOUND')
    WHERE NEW.session_status='SCHEDULED' AND NOT EXISTS (
        SELECT 1 FROM resource_info WHERE resource_id=NEW.resource_id
    );
    SELECT RAISE(ABORT,'RESOURCE_UNAVAILABLE')
    WHERE NEW.session_status='SCHEDULED' AND EXISTS (
        SELECT 1 FROM resource_info r
        LEFT JOIN resource_info p ON p.resource_id=r.parent_resource_id
        WHERE r.resource_id=NEW.resource_id
          AND (r.resource_status<>'ACTIVE' OR (p.resource_id IS NOT NULL AND p.resource_status<>'ACTIVE'))
    );

    SELECT RAISE(ABORT,'BOOKING_CONFLICT')
    WHERE NEW.session_status='SCHEDULED' AND EXISTS (
        SELECT 1 FROM booking_resource_info b
        JOIN resource_info existing_resource ON existing_resource.resource_id=b.resource_id
        JOIN resource_info requested_resource ON requested_resource.resource_id=NEW.resource_id
        WHERE b.booking_status IN ('BOOKED','CHECKED_IN')
          
          AND b.start_at<NEW.end_at AND b.end_at>NEW.start_at
          AND (b.resource_id=NEW.resource_id
               OR existing_resource.parent_resource_id=NEW.resource_id
               OR requested_resource.parent_resource_id=b.resource_id)
    );
    SELECT RAISE(ABORT,'COURSE_CONFLICT')
    WHERE NEW.session_status='SCHEDULED' AND EXISTS (
        SELECT 1 FROM course_session s
        JOIN resource_info existing_resource ON existing_resource.resource_id=s.resource_id
        JOIN resource_info requested_resource ON requested_resource.resource_id=NEW.resource_id
        WHERE s.session_status='SCHEDULED'
          AND s.course_session_id<>NEW.course_session_id
          AND s.start_at<NEW.end_at AND s.end_at>NEW.start_at
          AND (s.resource_id=NEW.resource_id
               OR existing_resource.parent_resource_id=NEW.resource_id
               OR requested_resource.parent_resource_id=s.resource_id)
    );

END;

-- 视图只根据状态分类。查看本人记录须额外 WHERE user_id = ?。
CREATE VIEW current_bookings AS
SELECT * FROM booking_resource_info WHERE booking_status IN ('BOOKED','CHECKED_IN');

CREATE VIEW booking_history AS
SELECT * FROM booking_resource_info WHERE booking_status IN ('COMPLETED','CANCELLED','NO_SHOW');

COMMIT;

