# Campus Booking V2 — Django 后端与英文前端

资源预约、权限、审批、签到签退、缺席停权和管理统计的 JSON API，现已接入同源英文前端。界面和接口错误为英文，代码注释与说明为中文。业务规则已经按用户 > 组员 A > 组员 B 定稿，详见 [规则及冲突表](docs/RULES.md)。

当前 `CampusBookingV2_Frontend` 已包含完整前后端，可直接交给组员运行，不需要另外合并前端。已有数据的项目升级时，按 [本次更新步骤](docs/UPDATE_2026-12.md) 执行迁移和课程目录加载；不要重新初始化数据库。

## 本机运行（Windows PowerShell / PyCharm）

Python 3.12，先进入包含 `manage.py` 的项目根目录（本次工作副本为 `CampusBookingV2_Frontend`）。以下命令使用相对路径，不依赖上一次失效的虚拟环境地址。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py load_course_catalogue --assign-demo-users
.\.venv\Scripts\python.exe manage.py startup_check
.\.venv\Scripts\python.exe manage.py create_local_cert
.\.venv\Scripts\python.exe manage.py runhttps
```

如果 `py -3.12` 不存在，先安装 Python 3.12，或使用已经安装的兼容 Python 解释器创建 `.venv`。PyCharm 解释器选择项目内 `.venv\Scripts\python.exe`。Linux/macOS 对应使用 `.venv/bin/python`。

前端首页为 **`https://localhost:8443/`**，健康检查仍为 `https://localhost:8443/api/health`。本地证书需要按 [操作说明](docs/OPERATIONS.md) 信任，否则浏览器会提示证书不受信任；不要通过关闭证书校验来当作 TLS 测试成功。前端由同一个 Django 服务提供，不需要启动 Node.js、安装 npm 包或另开前端开发服务器。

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

## 前端功能

普通用户可以搜索与筛选资源、查看 UTC 周日历、提交预约或特批、上传证据、接手释放时段、查看当前与历史预约、签到签退及阅读站内通知。管理员还有审批、资源／账号／课程维护、全部用户预约查询、缺席撤销、统计与审计页面。

学校编号是字符串，支持 `u5839963`，也可使用邮箱登录。账号由管理员在 `People` 创建，批量学生账号使用 CSV 导入，见 [课程来源及导入说明](docs/COURSE_SOURCES.md)。学生只能查看、关联自己专业的课程；每个院系预置一个示例专业，WMG 使用 Applied Artificial Intelligence MSc。

学生在 `My account → Change password` 自助改密：新密码 8–32 字符，拒绝常见、纯数字、与个人信息过于相似或与当前相同的密码，不强制大小写及特殊字符组合。管理员创建、重置或批量导入后的临时密码须在首次登录后更换；改密后重新登录。

当天未来时段仍可预约，例如 14:12 最早选 14:15；日历只在当天表头标记 `Today`，不再将整列染成预约紫色。签到保持开始前后各 15 分钟；签退最早为开始时间与结束前 30 分钟两者中的较晚者。取消须在使用日前完成（UTC 日期，不是提前 24 小时）；当天开始前只允许修改预约理由。

界面采用浏览器原生 JavaScript ES modules 和 CSS，通过 `/api/` 使用真实后端数据；不依赖模拟 API。资源资格、停权、预约冲突和可执行操作由后端最终判断。普通预约窗口为今天及之后 6 个 **UTC 日期**，不是任意向后 168 小时。页面结构、操作流程、升级步骤和验证范围见 [FRONTEND.md](docs/FRONTEND.md)。

## 接口接入

先 `GET /api/auth/csrf` 获取会话和令牌，再带 `X-CSRF-Token` 登录。成功登录返回新的令牌，后续写操作携带该令牌。业务写操作还必须携带唯一 `Idempotency-Key`；更新、取消、审批和签到签退带当前 `version`。完整请求示例、接口及错误结构见 [API.md](docs/API.md)。

所有时间均为 UTC Unix 整数秒。现有前端固定按 UTC 显示和提交，不随浏览器时区或英国夏令时变化。原因、名称和证据文字通过文本节点显示，不直接插入 HTML。

本次前端已对接 V2 的状态、角色、资源类型、分页、CSRF、版本号及幂等头。它不保证兼容旧 `project code` 项目的 API。旧 `course-sessions` 返回 410；课程目录保留，课表不占用资源。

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
frontend/index.html        前端 HTML 入口
frontend/views.py          入口及白名单静态资源托管
frontend/static/           英文界面、预约模块、管理模块、API 客户端及样式
config/                    Django 配置
scripts/                   运维与压测入口
tests/                     规则、API、安全和真实并发测试
deploy/                    PostgreSQL + Redis + Gunicorn + Caddy 配置
```

本机 SQLite 适合演示与功能测试；生产模式要求 PostgreSQL、Redis、显式密钥和 HTTPS。写入在事务内持有用户／资源锁，数据库同时拒绝资源及责任人的重叠预约；相同请求回执与业务写入一起提交，旧版本修改返回 409。数据库忙或保护服务不可用返回 503，不确认未完成的写入。

密码先做带盐 Argon2 哈希，再加密存储；姓名、邮箱、原因、证据、通知与回执等敏感字段及备份采用认证加密。账号编号、时间、资源和关系字段仍用于查询；这不等于整个磁盘已经加密。生产还需配置卷加密与密钥管理，详见 [SECURITY.md](docs/SECURITY.md)。

服务端默认在 `data/logs` 写入访问、业务审计、应用及错误 JSON Lines 日志，带 UTC 时间和 `X-Request-ID` 关联，按大小轮转并排除凭证与个人输入。Docker 使用容器日志驱动保存。查看命令、配置、字段及留存边界见 [服务端日志说明](docs/SERVER_LOGGING.md)；无需新增依赖或数据库迁移。

## 测试、部署与迁移

在项目根目录运行一键测试。覆盖率采集使用 Python 开发依赖和 Node.js 24 自带的测试运行器。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe run_tests.py
```

每次运行会在 `test-reports/` 下新建一个带时间戳的目录，保存 `report.md`、测试日志和两份覆盖率明细。脚本会优先从所用虚拟环境的 `test-services` 目录查找 PostgreSQL 和 Redis，也可以通过 `--services-dir` 指定便携版工具目录。找到工具时使用临时服务，否则使用临时 SQLite，并在报告中列出跳过项。

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test tests
```

前端新增的页面托管／会话流程测试可单独执行 `python manage.py test tests.test_frontend`。若电脑已有 Node.js，还可运行 `node --test tests/frontend_core.test.mjs` 验证 API 客户端的重试、CSRF、幂等和 UTC 格式化；Node.js 只用于该项开发测试，不是运行网站的依赖。

SQLite 会明确跳过需要 PostgreSQL 的并发测试。配置 `DATABASE_URL` 与 `REDIS_URL` 后再运行同一测试命令，测试账号需要创建测试数据库的权限。测试数据库使用 `test_` 前缀，禁止连接真实生产数据执行测试。

额外的 HTTPS 验收与格式检查先安装 `requirements-dev.txt`，再执行 `python scripts/verify_https.py`、`python -m ruff check .` 和 `python -m ruff format --check .`。

实际检查结果见 [VALIDATION.md](docs/VALIDATION.md)，性能测量及复现见 [PERFORMANCE.md](docs/PERFORMANCE.md)。部署、TLS、加密备份、恢复及密钥保管见 [OPERATIONS.md](docs/OPERATIONS.md)。

旧版数据需先导出、映射旧角色／资源／状态、补齐原因及院系，然后用经过校验的导入脚本写入新库。本包没有猜测旧表结构的自动导入器。旧账号建议迁移哈希或执行密码重置，不能从哈希恢复原密码。完成核对后再切换前端及服务地址。

大学凭据目前是管理员维护的学校编号／邮箱账号，尚未接入真实大学 SSO；刷卡接口为读卡器模拟接入，尚未对接实体卡硬件。通知保存在系统内，不发送真实邮件。
