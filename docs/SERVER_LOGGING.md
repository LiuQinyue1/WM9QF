# 服务端日志

日志功能随 Django 启动，无需新增依赖或数据库迁移。本地运行默认同时写入控制台和项目的 `data/logs`；文件在对应类别首次出现事件时创建。

格式为 UTF-8 JSON Lines：每行一个 JSON 对象，时间使用带 `Z` 的 UTC RFC 3339 时间戳。设计参考 OWASP Logging Cheat Sheet，并提供可映射至 OpenTelemetry 的时间、严重程度、资源和属性字段。**这是项目自己的版本化日志格式，不是 OTLP 导出实现或标准认证。**

## 在哪里查看

在 PyCharm Terminal 中进入包含 `manage.py` 的项目目录，正常启动服务后执行：

```powershell
# 另开终端实时查看访问记录；先在浏览器打开一次页面。
Get-Content -LiteralPath .\data\logs\access.jsonl -Encoding UTF8 -Tail 50 -Wait

# 查看最近异常；尚未发生 ERROR 时该文件可能不存在。
Get-Content -LiteralPath .\data\logs\error.jsonl -Encoding UTF8 -Tail 50
```

| 文件 | 用途 |
| --- | --- |
| `application.jsonl` | 应用异常、数据库不可用、后台结算及管理命令生命周期 |
| `access.jsonl` | HTTP 方法、路由模板、状态码、响应耗时及请求编号 |
| `audit.jsonl` | 登录成功／失败、退出、改密失败、安全拒绝，以及提交成功的业务审计 |
| `error.jsonl` | 上述各类别的 ERROR／CRITICAL 汇总，便于集中排错 |

同一异常可能同时出现在所属类别文件和 `error.jsonl`，这是有意的分类与汇总。`.lock` 文件用于跨进程协调，服务运行时不要删除。日志不能通过网站的 `/assets/` 或 `/data/` 下载。

## 如何定位一次请求

打开浏览器开发者工具的 **Network**，选择失败的请求，在响应头中找到 `X-Request-ID`。编号由服务端新生成，不采用浏览器传入的同名请求头，也不是登录令牌。

复制编号后在项目目录执行：

```powershell
$requestId = '把响应中的32位编号粘贴到这里'
Get-ChildItem -LiteralPath .\data\logs -File |
    Where-Object { $_.Name -match '\.jsonl(\.\d+)?$' } |
    ForEach-Object { Get-Content -LiteralPath $_.FullName -Encoding UTF8 } |
    ForEach-Object { $_ | ConvertFrom-Json } |
    Where-Object { $_.attributes.request_id -eq $requestId } |
    Select-Object timestamp, severity_text, event_name, attributes
```

命令会搜索当前及轮转后的文件。审计的 `actor_id`、`target_id`、`audit_id` 是数据库内部编号；需要时可由有权限的管理员与业务记录核对。命令任务没有 HTTP 请求，因此通常没有 `request_id`。

## 事件与字段

例如一条访问记录如下；以下编号和数值仅作格式示例：

```json
{"schema_version":1,"timestamp":"2026-12-05T00:00:00.000Z","severity_text":"INFO","severity_number":9,"event_name":"http.request","body":"http.request","resource":{"service.name":"campus-booking","deployment.environment":"local"},"attributes":{"request_id":"0123456789abcdef0123456789abcdef","method":"GET","route":"api/resources/<int:identifier>","status_code":200,"duration_ms":12.4,"outcome":"success","category":"access","logger":"campus.access","process_id":1234}}
```

| 字段 | 说明 |
| --- | --- |
| `schema_version` | 当前为 `1`，供后续分析工具识别结构版本 |
| `timestamp` | 事件生成时间，UTC，毫秒精度；不依赖业务测试时钟 |
| `severity_text` / `severity_number` | DEBUG=5、INFO=9、WARNING=13、ERROR=17、CRITICAL=21；按 OpenTelemetry 严重程度区间映射 |
| `event_name` / `body` | 程序定义的事件代码，例如 `http.request`、`auth.login`、`audit.committed`；不拼接用户输入 |
| `resource` | 服务名与运行环境 `local`／`production` |
| `attributes` | 允许字段中的请求信息、状态、计数、内部编号、进程号及安全异常位置 |

主要覆盖范围：

- HTTP 请求、4xx／5xx、CSRF 拒绝、越权和限流；早期拒绝可能只有 `unmatched` 路由，流式响应耗时只到响应对象生成，不包含完整下载传输。
- 登录成功／凭证失败、退出和改密失败。改密成功及已有预约创建、修改、取消、审批、签到签退、缺席、停权、管理员维护、学生导入等操作，从数据库 `AuditEvent` 转写。
- 审计日志在事务提交后生成，回滚不生成成功记录；延迟回调保留原请求的关联信息。只记录审计最小字段，不复制 `metadata`。
- 批量导入的校验／完成计数、结算批次计数与重试，以及管理命令开始／完成／失败／取消。覆盖导入、结算、备份、恢复、密钥轮换、状态清理、启动检查、课程目录、演示数据、本地证书及 HTTPS 服务命令；不记录命令参数。命令完成表示正常返回，不表示整个命令是一个数据库事务。
- HTTPS 本地服务另有 `server.started`／`server.stopped`；结算 watch 模式有效批次为 INFO、空轮次为 DEBUG，避免默认每五秒写一条无变化计数。

## 隐私与故障排查边界

结构化日志不采集密码、密码哈希、Cookie、会话／CSRF 令牌、Authorization、完整 URL、查询串、请求／响应正文、邮箱、学号、姓名、IP 地址、预约理由或证据内容。路由记录模板，例如 `api/resources/<int:identifier>`，不记录实际路径中的值。

异常只保留异常类型、最多 20 个栈帧的文件名／函数名／行号；不记录异常文本、源码行、完整路径或局部变量。Django 等框架的自由文本消息不会原样转发，因此排错时主要使用事件代码、状态码、错误代码和代码位置。

这条边界适用于本项目的结构化日志管道。管理命令原有的终端提示、Gunicorn／数据库／代理等组件输出并非全部采用这个 JSON 格式，也可能包含运维信息。不要把临时凭据 CSV、备份、终端完整输出或密钥文件当作日志上传给组员。

## 配置与轮转

在 PyCharm 的 **Run → Edit Configurations → Environment variables** 设置下列变量，或在启动服务的 PowerShell 中使用 `$env:变量名 = '值'`。修改后重启服务；Web 与结算进程写入同一目录时必须采用一致的大小和保留数配置。

| 环境变量 | 默认值与限制 |
| --- | --- |
| `CAMPUS_LOG_TO_FILE` | 本地 `true`；`false` 只输出控制台，Docker 配置已显式使用此值 |
| `CAMPUS_LOG_DIR` | `CAMPUS_DATA_DIR` 下的 `logs`，默认项目 `data/logs`；不要放到前端、共享或公开目录 |
| `CAMPUS_LOG_LEVEL` | `INFO`；可选 DEBUG、INFO、WARNING、ERROR、CRITICAL |
| `CAMPUS_LOG_MAX_BYTES` | `10485760`，即 10 MiB；允许 64 KiB–1 GiB |
| `CAMPUS_LOG_BACKUP_COUNT` | `5`，允许 1–100；当前文件之外的轮转备份数量 |

例如在当前终端临时增加应用诊断日志：

```powershell
$env:CAMPUS_LOG_LEVEL = 'DEBUG'
.\.venv\Scripts\python.exe manage.py runhttps
```

访问、安全与审计记录维持 INFO 起的阈值，不会因为提高应用阈值而静默关闭。框架 SQL／原始 HTTP 文本日志仍受保护，不会因为 DEBUG 而开启原始请求内容输出。

达到大小上限时轮转为 `access.jsonl.1` 至 `.5` 等，`.1` 最新；最旧备份被替换。默认四类合计约 240 MiB 的容量上界，另有少量锁文件；单条结构化记录上限为 64 KiB。**这是按容量保留，不保证保存固定天数。** 重要记录应在轮转前按项目的留存策略导出到受控位置。

Windows 使用 `msvcrt`、POSIX 使用 `fcntl` 的进程文件锁，锁覆盖轮转和追加；每次写完关闭文件，避免 Windows 重命名冲突。该实现面向同一主机的本地磁盘，不支持多主机 NFS／SMB 共享日志目录。

文件锁等待超过 0.5 秒、磁盘满或运行期间写入失败时，该条文件日志可能丢失。服务向 stderr 输出固定的 `logging.write_failed` 提示，每进程最多每 60 秒一次，不泄露原始记录，也不把已完成的业务写入改成失败。检查磁盘容量和目录权限；不要将该降级机制理解为无损日志保障。初始化时无权创建日志目录会导致启动失败，应先修正目录权限。

文件写入会 flush，但不承诺断电前的 fsync 持久性；文件日志不是防篡改审计库。数据库 `AuditEvent` 仍是事务内的业务审计来源。POSIX 新建目录／文件使用 0700／0600；Windows 的实际访问限制由 NTFS ACL 决定，应只允许服务账号及授权管理员读取。目录中的链接／重解析点会被拒绝，但这不能替代正确的目录权限。

默认 `data/` 和日志文件规则已加入 `.gitignore`。打包项目或备份时仍应检查内容，避免把实际日志、数据库及密钥一起分发。

## Docker 部署

现有容器使用只读根文件系统，因此 Web 和 scheduler 设置 `CAMPUS_LOG_TO_FILE=false`，应用 JSON 写到控制台，由 Docker 的 `local` 日志驱动保存并轮转。所有服务配置 `max-size=10m`、`max-file=5`、压缩；这些限制属于各容器，而非本地四类文件。

```powershell
docker compose --env-file deploy/.env -f deploy/compose.yaml logs --tail=100 -f web scheduler
```

不要在容器里寻找 `data/logs`。Gunicorn 原始 HTTP access log 已关闭，访问事件由应用的安全结构化日志提供；基础设施启动／错误日志仍可能是普通文本。删除或替换容器会同时失去其本地日志历史，需要长期留存时，应在替换前导出或接入有访问控制的日志采集服务。本次未搭建远程收集器、告警平台、分布式链路或 OTLP exporter。

## 验证与依据

项目根目录可运行日志专项测试：

```powershell
.\.venv\Scripts\python.exe manage.py test tests.test_logging tests.test_logging_audit
```

本次运行 223 项后端测试：215 项通过，8 项跳过。包含 36 项日志专项测试，其中 34 项通过；Windows 上验证了 3 个独立进程并发写入及轮转，180 条记录没有丢失、重复或破损。该测试结果不代表任何负载下均无损。

跳过项为 6 项 PostgreSQL 专用测试、1 项需要创建符号链接权限的测试，以及 1 项 ASGI 测试。当前环境在创建 Windows 事件循环的本地 socket 阶段阻塞，尚未进入请求处理；ASGI 测试可在支持该能力的环境设置 `$env:CAMPUS_TEST_ASGI='1'` 后执行。Docker、POSIX 文件锁、ASGI 和实际长期容量监控仍需在对应环境验收。

参考资料：

- [OWASP Logging Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html)：事件选择、关联标识、敏感信息排除及日志故障处理。
- [OpenTelemetry Logs Data Model](https://opentelemetry.io/docs/specs/otel/logs/data-model/)：严重程度、资源与属性模型；本项目仅提供字段映射。
- [Python Logging Cookbook](https://docs.python.org/3/howto/logging-cookbook.html)：标准 logging 与多进程日志的限制。
- [Django 5.2 Logging](https://docs.djangoproject.com/en/5.2/topics/logging/)：logger、handler、filter 和 formatter 配置。
- [Docker local logging driver](https://docs.docker.com/engine/logging/drivers/local/)：容器侧存储及轮转参数。
