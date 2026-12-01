# CampusBooking Django 后端

本版本把校园资源预约项目的 HTTP 后端迁移到 Django。Django 负责 URL 路由、请求与响应、中间件、持久会话、CSRF 和管理命令；原有 `CampusService`、OOP 资源类型、参数化 SQL、SQLite 表、索引和触发器继续负责业务规则。业务数据库没有改写为 Django ORM 模型，Django ORM 用于框架会话表。

这是后端交付，API 保留原有 `/api/...` 地址和 JSON 字段。后端替换包不包含前端；已有 `web` 目录可以直接通过配置接入。代码注释与说明为中文，API 错误消息为英文。

## 安装与启动

使用 Python 3.11 或更新版本；本机验证环境为 Python 3.14。依赖使用 Django 5.2 系列、Argon2 和 Windows 时区数据。在本文件所在目录打开 PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

`run.py` 会初始化独立演示业务库、迁移 Django 会话表，并启动真正的 Django 开发服务器。默认地址为 [http://127.0.0.1:8000](http://127.0.0.1:8000)。纯后端可先访问 [健康检查](http://127.0.0.1:8000/api/health)。需要更换端口时加 `--port 8001`。

也可以使用标准 Django 命令：

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py init_campus --demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

PyCharm 中选择新建虚拟环境的 `.venv\Scripts\python.exe`，以项目根目录为工作目录运行 `run.py`；无需启动旧的 WSGI 服务器。

| 演示身份 | 登录邮箱 | 演示密码 |
| --- | --- | --- |
| 管理员 | `admin@campus.demo` | `DemoCampus!2026` |
| 学生 | `student@campus.demo` | `DemoCampus!2026` |
| 教师 | `teacher@campus.demo` | `DemoCampus!2026` |

演示账号是虚构数据，仅在演示模式公开。显式选择业务数据库会默认关闭演示数据写入。

## 接入原项目数据库与前端

首次迁移先复制原数据库，在副本上验证。下面两个路径应替换为本机实际位置：

```powershell
$env:CAMPUS_WEB_ROOT = 'C:\path\to\original-project\web'
.\.venv\Scripts\python.exe run.py --database 'C:\path\to\database-copy.sqlite'
```

`CAMPUS_WEB_ROOT` 只是让 Django 提供原有静态文件，不生成或修改前端。前端通过相对 `/api/...` 地址与后端同源通信，不需要改成跨域请求。未配置时，默认查找当前项目的 `web` 目录；该目录不存在时仍可使用 API。将 `CAMPUS_WEB_ROOT` 设为空可明确禁用前端文件服务。

业务库仍使用原来的 `user_info`、资源、预约、课程等表。初始化仅在空库建立结构，并检查兼容表和补充应用扩展，不对已有业务表执行重建。现有账号密码的 Argon2id / scrypt 格式继续可用，SQL 示例中的占位密码不能用于登录。

空业务库创建第一位管理员：

```powershell
.\.venv\Scripts\python.exe run.py --database 'C:\path\to\new-business.sqlite' --create-admin
```

也可以先设置 `$env:CAMPUS_DATABASE_PATH`，再执行 `manage.py init_campus` 和 `manage.py create_campus_admin`。已有有效管理员时，初始化命令会拒绝重复创建；后续用户由原项目的 Users API 管理。本版本没有额外的 Django `/admin/` 或 `auth_user` 账号体系。

部门、课程及专业参考数据见 [SETUP_REFERENCE_DATA.sql](docs/SETUP_REFERENCE_DATA.sql)。

## 两个数据库与配置

| 配置 | 默认值／作用 |
| --- | --- |
| `CAMPUS_DATABASE_PATH` | `data/demo.sqlite`，存原有业务数据；显式指定时默认关闭演示模式 |
| `CAMPUS_DEMO` | 无显式业务库时为 true；业务库指定后默认 false |
| `DJANGO_DATABASE_PATH` | `data/django.sqlite`，仅存 Django 迁移记录和会话；必须与业务库不同 |
| `CAMPUS_WEB_ROOT` | 可选的原项目 `web` 目录 |
| `DJANGO_SECRET_KEY` | 可由环境变量设置；本地 DEBUG 模式缺省时生成一次并保存到 `data/.django-secret-key` |
| `DJANGO_DEBUG` | 本地默认 true；关闭时必须显式配置 `DJANGO_SECRET_KEY` |
| `DJANGO_ALLOWED_HOSTS` | 默认仅本机地址 |
| `DJANGO_SECURE_COOKIES` | 非 DEBUG 默认 true，需要 HTTPS |

`.env.example` 是配置参考；应用读取操作系统环境变量，不会自动加载 `.env`。不要提交业务数据库、会话库或本地密钥。

会话由 Django 保存到数据库，默认 8 小时到期；保留会话库与密钥时，普通服务重启不会强制退出。每次认证重新读取账号权限与状态，并核对密码指纹；停用、删除或改密码后旧会话不能继续访问。Cookie 使用 HttpOnly、SameSite=Strict，写操作继续使用 `X-CSRF-Token`。

## 未到场处理与测试

业务请求会刷新未到场状态。需要没有访问时也定期处理，可在另一个终端、使用相同配置运行：

```powershell
.\.venv\Scripts\python.exe manage.py sweep_no_shows --watch --interval 30
```

不带 `--watch` 时只执行一次。Django Web 进程不再暗中创建周期线程；旧 `--no-sweeper` 参数只为兼容启动方式保留。

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py test tests
```

测试使用临时业务库与 Django 测试会话库，覆盖权限、预约冲突、签到签退、冻结、持久会话、CSRF 和接口契约。实际执行结果见 [VALIDATION.md](docs/VALIDATION.md)；旧浏览器检查记录不代表新后端已经完成浏览器验收。

本项目面向本地课程演示。`runserver` 是开发服务器，登录限流使用进程内缓存；多进程或公网部署还需要部署服务器、共享限流、HTTPS 和相应运行配置。

## 代码与说明

| 位置 | 内容 |
| --- | --- |
| `config/` | Django settings、根 URL、WSGI 与 ASGI |
| `booking_api/` | Django 视图、路由、认证、中间件和管理命令 |
| `campus_booking/` | 原有领域服务、OOP 模型、SQL 仓储和密码适配器 |
| `SQL/` | 原有 SQLite 结构、触发器、查询及应用扩展 |
| [API_CONTRACT.md](docs/API_CONTRACT.md) | 所有 API 地址、参数和返回字段 |
| [DESIGN.md](docs/DESIGN.md) | 分层、状态、事务和权限 |
| [USER_GUIDE.md](docs/USER_GUIDE.md) | 连接原前端后的业务操作说明 |
| [REQUIREMENTS_TRACEABILITY.md](docs/REQUIREMENTS_TRACEABILITY.md) | 需求与实现对应 |

Django 用法依据：[5.2 发布说明](https://docs.djangoproject.com/en/5.2/releases/5.2/)、[会话框架](https://docs.djangoproject.com/en/5.2/topics/http/sessions/)、[CSRF](https://docs.djangoproject.com/en/5.2/ref/csrf/)。
