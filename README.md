# Campus Booking V2 — Django 后端

资源预约、权限、审批、签到签退、缺席停权和管理统计的 JSON API。代码、接口错误为英文，注释与说明为中文；不包含前端页面。业务规则已经按用户 > 组员 A > 组员 B 定稿，详见 [规则及冲突表](docs/RULES.md)。

这是可独立运行的新版本。当前环境没有旧 Windows Django 项目的源代码与数据库，因此未对旧目录原地修改，也未执行旧数据迁移。请解压到新目录，避免直接覆盖旧数据库。数据库及前端适配事项见下文。

## 本机运行（Windows PowerShell / PyCharm）

Python 3.12，先进入解压后的 `CampusBookingV2` 目录。以下命令使用相对路径，不依赖上一次失效的虚拟环境地址。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py startup_check
.\.venv\Scripts\python.exe manage.py create_local_cert
.\.venv\Scripts\python.exe manage.py runhttps
```

如果 `py -3.12` 不存在，先安装 Python 3.12，或使用已经安装的兼容 Python 解释器创建 `.venv`。PyCharm 解释器选择项目内 `.venv\Scripts\python.exe`。Linux/macOS 对应使用 `.venv/bin/python`。

默认访问 `https://localhost:8443/api/health`。本地证书需要按 [操作说明](docs/OPERATIONS.md) 信任，否则浏览器会提示证书不受信任；不要通过关闭证书校验来当作 TLS 测试成功。JSON API 没有首页 UI。

另开一个终端启动缺席结算进程：

```powershell
.\.venv\Scripts\python.exe manage.py sweep_bookings --watch --interval 5
```

`seed_demo` 只适用于空的开发库，重复执行会拒绝；生产模式禁用。它创建 40 项虚构资源、7 个院系及 16 个测试账号：

| 内容 | 数量／示例 |
| --- | --- |
| Study Room / Computer Lab | 12 / 6 |
| Specialist Equipment | 8，CHEM / PHYS / ENG / WMG 各 2 |
| Academic Support / Group-work / Classroom | 4 / 6 / 4 |
| 管理员／其他角色 | `admin` / `other` |
| 学生／教师 | `student-chem` / `teacher-chem`；也有 cs、eng、math、phys、wmg、business |
| 演示密码 | `DemoCampus!2026` |
| 模拟 ID card | `CARD-student-chem` 等，即 `CARD-<username>` |

## 接口接入

先 `GET /api/auth/csrf` 获取会话和令牌，再带 `X-CSRF-Token` 登录。成功登录返回新的令牌，后续写操作携带该令牌。业务写操作还必须携带唯一 `Idempotency-Key`；更新、取消、审批和签到签退带当前 `version`。完整请求示例、接口及错误结构见 [API.md](docs/API.md)。

所有时间均为 UTC Unix 整数秒。前端显示时也应固定 UTC，避免浏览器把时间自动转换为英国夏令时或用户本地时区。页面把原因、名称和证据文字作为文本显示，不得直接插入 HTML。

此版需要前端对接新的状态、角色、资源类型、分页、CSRF、版本号及幂等头。它不保证与旧前端无修改兼容。旧 `course-sessions` 返回 410；课程目录保留，课表不占用资源。

## 结构与可靠性

```text
booking/models.py          数据、约束、索引
booking/policy.py          固定 UTC 规则与资源资格
booking/services.py        预约／审批／签到／处罚状态变化
booking/service_helpers.py 事务内校验与锁
booking/api.py             JSON 接口、管理功能、日历及统计
booking/middleware.py      CSRF、限流、安全错误与响应头
booking/idempotency.py     幂等事务回执
booking/crypto.py          字段加密与不可逆查询摘要
booking/management/        定时结算、启动检查、备份恢复和演示命令
config/                    Django 配置
scripts/                   运维与压测入口
tests/                     规则、API、安全和真实并发测试
deploy/                    PostgreSQL + Redis + Gunicorn + Caddy 配置
```

本机 SQLite 适合演示与功能测试；生产模式要求 PostgreSQL、Redis、显式密钥和 HTTPS。写入在事务内持有用户／资源锁，数据库同时拒绝资源及责任人的重叠预约；相同请求回执与业务写入一起提交，旧版本修改返回 409。数据库忙或保护服务不可用返回 503，不确认未完成的写入。

密码先做带盐 Argon2 哈希，再加密存储；姓名、邮箱、原因、证据、通知与回执等敏感字段及备份采用认证加密。账号编号、时间、资源和关系字段仍用于查询；这不等于整个磁盘已经加密。生产还需配置卷加密与密钥管理，详见 [SECURITY.md](docs/SECURITY.md)。

## 测试、部署与迁移

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test tests
```

SQLite 会明确跳过需要 PostgreSQL 的并发测试。配置 `DATABASE_URL` 与 `REDIS_URL` 后再运行同一测试命令，测试账号需要创建测试数据库的权限。测试数据库使用 `test_` 前缀，禁止连接真实生产数据执行测试。

额外的 HTTPS 验收与格式检查先安装 `requirements-dev.txt`，再执行 `python scripts/verify_https.py`、`python -m ruff check .` 和 `python -m ruff format --check .`。

实际检查结果见 [VALIDATION.md](docs/VALIDATION.md)，性能测量及复现见 [PERFORMANCE.md](docs/PERFORMANCE.md)。部署、TLS、加密备份、恢复及密钥保管见 [OPERATIONS.md](docs/OPERATIONS.md)。

旧版数据需先导出、映射旧角色／资源／状态、补齐原因及院系，然后用经过校验的导入脚本写入新库。本包没有猜测旧表结构的自动导入器。旧账号建议迁移哈希或执行密码重置，不能从哈希恢复原密码。完成核对后再切换前端及服务地址。

大学凭据目前是管理员维护的学校编号／邮箱账号，尚未接入真实大学 SSO；刷卡接口为读卡器模拟接入，尚未对接实体卡硬件。通知保存在系统内，不发送真实邮件。
