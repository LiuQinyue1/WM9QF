# Django 迁移验证记录

验证日期：2026-12-01。运行环境：Windows、Python 3.14.5、Django 5.2.19、SQLite 3.50.4、argon2-cffi 25.1.0。

## 实际执行结果

| 检查 | 结果 |
| --- | --- |
| `python manage.py check` | 通过，0 个问题 |
| `python manage.py test tests --verbosity 1` | 74 项全部通过，退出码 0 |
| `python manage.py makemigrations --check --dry-run` | 通过，No changes detected |
| `python -m pip check` | 通过，No broken requirements found |
| `python -m compileall -q config booking_api campus_booking tests manage.py run.py` | 通过 |
| 保留的业务源码及 SQL 比对 | 11 个业务模块、3 个 SQL 脚本与原项目逐字节一致 |
| 原前端文件比对 | `web/` 文件未修改；后端 ZIP 不包含前端 |

74 项测试包括 57 项 Django HTTP／安全／业务测试、6 项 CLI 测试、6 项领域测试和 5 项管理命令测试。HTTP 测试通过真实 Django 路由、中间件、数据库会话和 `Client(enforce_csrf_checks=True)` 执行，未调用旧 WSGI 应用。测试使用临时业务库和独立测试会话库。

覆盖：资源及预约 CRUD、房间与子座位冲突、课程冲突、签到签退、爽约及冻结边界、管理员和部门权限、他人预约隐私、密码重置与账号停用、会话过期及旋转、CSRF、来源和 Host 检查、输入大小与格式、已有数据／索引／触发器保留，以及后台扫描临时锁冲突后的恢复。

## 分轮复核与运行边界

1. 对照原前端 API 调用，保留 URL、JSON 字段、Cookie 名称与 `X-CSRF-Token` 请求头；移除旧 HTTP 入口和内存会话实现。
2. 独立审查发现并修复会话存储异常可能返回调试 HTML、周期扫描遇到临时数据库锁退出的问题，并添加回归测试。
3. 完整运行全部 74 项测试，检查依赖、Python 语法和 Django 配置。
4. 使用两个独立 Python 进程及同一临时会话库，验证登录状态跨进程保留；通过 Django 请求链读取原 HTML/JS，验证内容与原文件相同，并验证退出登录。

`run.py` 已实际完成数据库初始化、Django 会话迁移并启动开发服务器。执行环境禁止本机 TCP 连接（Windows 10013），因此未完成经真实 TCP 的请求与浏览器点击联调；这不计入上述通过项。原项目目录及原数据库未覆盖或修改。

旧前端的历史人工检查见 [BROWSER_CHECK.md](BROWSER_CHECK.md)，不作为本次 Django 浏览器验收结果。
