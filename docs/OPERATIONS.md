# 运行、传输加密与恢复

本后端使用 Django 5.2。所有业务时刻以 UTC 处理，JSON 时间为整数 Unix 秒；服务器以自己的时钟判定预约、签到和停权。先使用新数据库，不要把 V2 的 Django migration 直接套在旧版 SQLite 表上。

## 本机 HTTPS

在项目根目录执行，Python 3.11 或更新版本：

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe manage.py migrate
.venv/Scripts/python.exe manage.py seed_demo
.venv/Scripts/python.exe manage.py load_course_catalogue --assign-demo-users
.venv/Scripts/python.exe manage.py startup_check
.venv/Scripts/python.exe manage.py create_local_cert
.venv/Scripts/python.exe manage.py runhttps
```

Linux/macOS 将解释器替换为 `.venv/bin/python`。默认健康检查地址为 `https://localhost:8443/api/health`。`runhttps` 只绑定本机地址，最少使用 TLS 1.2；它强制 Secure 会话 Cookie，并限制为最多 16 个并发工作线程。它用于本机演示，压力测试与部署应使用 PostgreSQL、Redis 和 Gunicorn。

本地证书位于 `data/tls/`。只有 `ca.crt` 是供本机信任的证书，`ca.key` 和 `localhost.key` 是私钥。可用下列命令验证，不要使用 `-k` 或关闭证书校验：

```powershell
curl.exe --cacert data/tls/ca.crt https://localhost:8443/api/health
```

在 Windows 浏览器中信任本地 CA 时，手动导入 `ca.crt` 到当前用户的“受信任的根证书颁发机构”。这属于设备信任配置；后端不会自动修改信任列表。本地叶证书有效 30 天，CA 有效 365 天。命令拒绝覆盖已有证书；需要重建时使用新的 `--directory` 并重新配置证书路径和信任。公网服务器应使用组织 PKI 或可信 CA 签发的证书。

`manage.py runserver` 仍保留为 Django 自带的 HTTP 调试入口，不应作为安全演示或部署入口。开发模式的默认配置允许 HTTP，`runhttps` 在启动时切换为 HTTPS 和 Secure Cookie；生产配置缺少 HTTPS 强制选项时拒绝启动。

## 配置与密钥

| 配置 | 说明 |
| --- | --- |
| `APP_PRODUCTION=true` | 强制 PostgreSQL、Redis、显式密钥、HTTPS 与关闭 DEBUG |
| `DATABASE_URL` | `postgresql://user:password@host:5432/database`；省略时使用本地 SQLite |
| `REDIS_URL` | 共享原子限流；生产不可省略，故障时接口按安全策略拒绝服务 |
| `RATE_LIMITS_ENABLED` | 默认 true；生产禁止关闭限流 |
| `DJANGO_SECRET_KEY` | 至少 32 字符的独立随机签名密钥 |
| `FIELD_ENCRYPTION_KEYS` | 逗号分隔的 URL-safe Base64 32 字节密钥；第一把写入，其余用于历史解密 |
| `INDEX_KEY` | 独立的 32 字节索引密钥，不能与字段密钥相同 |
| `DJANGO_ALLOWED_HOSTS` | 明确的主机名单；生产禁止 `*` |
| `DJANGO_SECURE_COOKIES`、`DJANGO_HTTPS_ONLY` | 生产必须为 true |
| `TRUST_PROXY_HEADERS`、`TRUSTED_PROXY_IPS` | 仅用于受控反向代理；直接服务时保持关闭 |
| `CAMPUS_DATA_DIR`、`SQLITE_PATH` | 本地数据目录及 SQLite 路径 |
| `MAINTENANCE_MODE=true` | 离线恢复／密钥轮换的显式维护条件；还必须先停止 Web 和扫描进程 |

开发密钥首次生成于 `data/.local_keys.json`，以独占原子发布和 0600 文件权限保存，重启继续使用。生产不要依赖该文件：密钥由受控环境或 secret manager 提供，并与数据库及备份分开保存。应用不会自动读取 `.env`；Docker Compose 会读取 `deploy/.env`，本机命令需在操作系统环境中配置。

密码先由 Django Argon2 进行带盐哈希，再通过加密字段落盘。姓名、邮箱、预约原因、证据、附件、审批说明和幂等响应等使用 AES-256-GCM 认证加密；邮箱和卡号的匹配索引使用独立 HMAC 密钥。资源类型、时间、角色、关联编号等查询元数据不做字段加密。**字段加密和加密备份不等于整块磁盘或数据库卷已加密**；真实部署还需要在宿主机启用 BitLocker／LUKS 或云平台磁盘加密，限制数据库与临时目录权限，并保护虚拟机与容器数据卷。

## PostgreSQL、Redis 和反向代理

`deploy/compose.yaml` 提供 PostgreSQL 17、Redis 7.4、Gunicorn 和 Caddy 配置；仅向本机公开 TLS 8443，数据库、Redis 与 HTTP 后端不发布宿主端口。镜像使用版本系列标签，部署前应按组织流程更新到该系列安全补丁并锁定已验证的镜像 digest。此次环境没有 Docker，Compose 文件提供的是可复现部署配置，不声称已在 Docker 中运行验收。

实际数据库并发与备份恢复验收使用本机 PostgreSQL 16.2、Redis 6.2.14 测试进程；它们与 Compose 镜像版本不同，因此不能替代部署后的版本验收。

```powershell
python scripts/operational/generate_secrets.py | Set-Content -Encoding ascii deploy/.env
docker compose --env-file deploy/.env -f deploy/compose.yaml up --build -d
docker compose --env-file deploy/.env -f deploy/compose.yaml run --rm web python manage.py createsuperuser
```

上面的 PowerShell 命令明确使用 ASCII 写入，避免旧版 Windows PowerShell 的默认 UTF-16 重定向导致 Compose 无法读取。Linux/macOS 可用 `python scripts/operational/generate_secrets.py > deploy/.env`。

生成的 `.env` 含真实密钥，不应提交、发送给组员或出现在截图中。数据库和 Redis 密码应使用 URL-safe 随机字符。Caddy 的本地 CA 与前面的 Python 本机 CA 相互独立：从 Caddy 容器导出其 CA 公钥证书并在本机信任后再访问；不要关闭浏览器或 HTTP 客户端验证。

```powershell
docker compose --env-file deploy/.env -f deploy/compose.yaml cp tls:/data/caddy/pki/authorities/local/root.crt ./caddy-local-ca.crt
```

迁移服务先完成 schema，随后 Web 启动时检查迁移、冲突约束和存储时段规则，再启动 Gunicorn。扫描进程每 5 秒处理最多 100 条；可增加扫描进程，但需观测数据库锁等待与吞吐。生产使用独立迁移权限账号与受限运行账号更合适；示例 Compose 为本地集成简化为数据库所有者账号，并没有实现机构级凭据管理或高可用集群。

## 初始化与维护

`seed_demo` 仅限空开发数据库，生成 40 项资源和 16 个虚构账号。它不会在正常启动时自动写数据。已有数据或生产模式会拒绝演示初始化。已有部署本次升级只执行 `migrate` 和 `load_course_catalogue --assign-demo-users`，不要重新执行 `seed_demo`；停止／重启步骤见 [UPDATE_2026-12.md](UPDATE_2026-12.md)。

课程目录包含七个院系各一个示例专业、每专业三门示例课程。`--assign-demo-users` 只为学校编号、院系和演示邮箱匹配的七个演示学生、且尚无专业时赋值；真实学生需要在 `People` 中设置专业。没有专业的学生仍可登录和预约，但没有可关联课程。官网来源见 [COURSE_SOURCES.md](COURSE_SOURCES.md)。

管理员批量创建学生：复制 `scripts/students.example.csv` 为自己的 CSV，填写实际学生信息，再在项目根目录执行：

```powershell
.\.venv\Scripts\python.exe manage.py import_students scripts/students.csv --dry-run
.\.venv\Scripts\python.exe manage.py import_students scripts/students.csv --credentials-output data/student-credentials-20261204.csv
```

表头为 `school_id,user_name,email_address,department_code,programme_code`，`card_id` 可选。先通过预检再执行第二条；导入不会覆盖已有用户，任一行有误则不写入整批。一次最多 10,000 人／10 MiB。输出目录须已存在，凭据文件必须使用未存在的新名称；临时密码仅写入当前操作系统用户可访问的文件，不打印到终端。逐人私下交付对应凭据，首次登录强制改密，不公开共享整份凭据文件。

学生自助改密位于 `My account → Change password`。新密码要求 8–32 字符，拒绝常见、纯数字、纯空白、与个人信息过于相似及与当前相同的密码，不要求固定字符组合；成功后重新登录。管理员在 `People` 重设密码也会要求本人下次登录改密。

```powershell
python manage.py startup_check
python manage.py startup_check --repair
python manage.py sweep_bookings --watch --interval 5 --batch 100
python manage.py cleanup_state
```

启动检查验证连接、迁移、SQLite 完整性／外键、两条防重复预约的触发器或 PostgreSQL 排斥约束，以及已存预约的时间网格。它还读取一个加密密码字段，以尽早发现密钥配置错误；不输出密码。`--repair` 只结算一批已到期的业务状态，不删除可疑记录。扫描器遇到临时数据库忙会在下一轮重试。

SQLite 后续若通过 migration 重建 `booking_booking` 表，触发器也可能被移除；该次 migration 必须在重建后重新安装 `0002_booking_overlap_guards` 中的约束逻辑。启动检查会拒绝缺少防冲突约束的数据库，不应绕过此检查继续服务。PostgreSQL 使用原生范围类型的 GiST 排斥约束，不需要额外的 `btree_gist` 扩展。

`cleanup_state` 只删除过期会话和超过 7 天的幂等回执。7 天是重试去重的保留期；客户端不得在该期限后重用旧请求键来代表新请求。业务预约、缺席和审计历史不自动删除。

## 备份、验证与恢复

```powershell
python manage.py backup_db backups/campus-20261203.cbk
python manage.py restore_db backups/campus-20261203.cbk
python manage.py restore_db backups/campus-20261203.cbk --target data/recovered.sqlite3
```

容器根文件系统为只读；在容器内执行备份时须显式挂载可写的备份目录／卷，并确保 UID 10001 有权限，例如以 Compose 的临时运行命令挂载目录后将输出写到该目录。不要写入容器的只读项目路径。

不带 `--target` 的恢复命令只验证，完全不写恢复目标。SQLite 使用在线 backup API 建立一致快照，PostgreSQL 使用 `pg_dump` 的一致快照与自定义格式。最终备份使用独立用途派生密钥的流式 AES-GCM 加密；文件头元数据也受认证保护。备份名称已存在时拒绝覆盖。文件损坏或密钥不匹配会在恢复前失败。

PostgreSQL 主机需要安装与服务器相同或更新版本的 `pg_dump`、`pg_restore` 客户端，或设置 `POSTGRES_BIN`。PostgreSQL 恢复目标必须是一个尚不存在的新数据库名；整个导入使用单事务，失败后移除此次新建目标，不覆盖正在运行的库。

```powershell
python manage.py restore_db backups/campus-20261203.cbk --target campus_recovered
```

SQLite 已有文件仅在 `--replace` 和 `MAINTENANCE_MODE=true` 同时指定时允许替换。**先停止所有 Web、扫描和其他数据库写入进程**；出现 WAL、SHM 或 journal 边文件时拒绝替换。先恢复到新文件并验证，再切换应用配置更易审计。临时快照与恢复暂存文件使用私有目录，可能包含未做字段加密的查询元数据；宿主的临时目录和备份工作目录也应位于加密磁盘，Docker 配置的 `/tmp` 是 tmpfs。

恢复后使用目标配置执行 `startup_check`、接口回归和样本业务核对，确认通过后切换服务。备份文件与解密密钥必须分开保存；丢失密钥无法恢复。恢复数据库备份也会恢复当时的会话表，安全事件恢复后应删除全部会话并更换 Django 签名密钥，使旧会话失效。

## 字段密钥轮换

1. 先制作并验证加密备份，安全保留旧字段密钥与原 `INDEX_KEY`。
2. 停止 Web／扫描进程；把新随机字段密钥放在 `FIELD_ENCRYPTION_KEYS` 第一位，旧密钥放在后面。
3. 设置 `MAINTENANCE_MODE=true`，运行 `python manage.py rotate_encryption`。
4. 执行 `startup_check` 与回归测试，再恢复服务。保留旧密钥直至所有旧备份过期。

轮换按批次事务提交，中断后可安全重跑。不要直接更换 `INDEX_KEY`，否则既有邮箱／卡号盲索引不能匹配；索引密钥轮换需要有原始卡信息的受控重新登记流程。本版本没有提供自动索引密钥轮换。

## 可复现的 HTTPS 验证

```powershell
python -m pip install -r requirements-dev.txt
python scripts/verify_https.py
```

该脚本使用临时数据库和临时 CA，保留证书链与主机名验证，实际启动 HTTPS 服务。它检查 TLS 协议、Secure Cookie、CSRF 登录、预约重试去重、重启后的会话、退出登录，以及加密备份恢复和恢复后启动检查；结束后清理测试数据。它不会修改现有业务数据库。
