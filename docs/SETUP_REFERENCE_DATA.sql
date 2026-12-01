-- CampusBooking / SQLite：已有空业务库的参考数据准备示例。
-- 先使用 run.py --database PATH 初始化结构；本文件不负责创建表。
-- 在 DBeaver 中连接同一个 SQLite 文件后执行整个脚本。
-- 仅新增管理部门和课程字典；不创建演示用户、不改密码、不改已有记录。
-- WMG / WM9QF 是本项目使用的示例代码，请按你们实际约定修改或扩展。

PRAGMA foreign_keys = ON;
BEGIN IMMEDIATE;

INSERT INTO resource_department_info(department_code, resource_department_name)
VALUES ('WMG', 'Warwick Manufacturing Group')
ON CONFLICT(department_code) DO NOTHING;

INSERT INTO course_info(course_code, course_name)
VALUES ('WM9QF', 'Programming for Artificial Intelligence')
ON CONFLICT(course_code) DO NOTHING;

-- 首位管理员初始化已按输入创建或选择专业。
-- 若需要额外专业，先替换下面两个值，再取消注释执行；不要把示例当成真实学位名称。
-- INSERT INTO programme_info(programme_code, programme_name)
-- VALUES ('YOUR-PROGRAMME-CODE', 'Your actual programme name')
-- ON CONFLICT(programme_code) DO NOTHING;

COMMIT;

SELECT programme_id, programme_code, programme_name FROM programme_info ORDER BY programme_id;
SELECT resource_department_id, department_code, resource_department_name
FROM resource_department_info ORDER BY resource_department_id;
SELECT course_id, course_code, course_name FROM course_info ORDER BY course_id;
