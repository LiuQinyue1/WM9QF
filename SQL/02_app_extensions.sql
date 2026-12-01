-- 应用增量表：保留原始十张业务表及其触发器，不修改既有数据。
CREATE TABLE IF NOT EXISTS app_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS booking_suspension (
    user_id INTEGER NOT NULL REFERENCES user_info(user_id) ON DELETE RESTRICT,
    month_key TEXT NOT NULL,
    started_at INTEGER NOT NULL,
    ends_at INTEGER NOT NULL CHECK (ends_at > started_at),
    trigger_booking_id INTEGER NOT NULL REFERENCES booking_resource_info(booking_id) ON DELETE RESTRICT,
    PRIMARY KEY (user_id, month_key)
) STRICT;
CREATE INDEX IF NOT EXISTS booking_suspension_active_idx ON booking_suspension(user_id,ends_at);
