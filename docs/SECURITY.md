# 安全实现与部署边界

本项目按 OWASP 基础实践组织认证、输入校验、权限和数据保护，并提供相应回归测试。它没有接受第三方渗透测试或合规认证，不能把配置文件、单元测试等同于线上系统已经安全部署。

## 认证、密码和权限

- 使用 Django 会话认证与 CSRF。登录本身也校验 CSRF；成功登录轮换会话及 token；密码修改使旧会话失效；退出删除当前会话。默认会话 8 小时，Cookie HttpOnly、SameSite=Strict，生产 Secure。
- 学校编号和邮箱可登录，编号是字符串，支持 `u5839963`。新密码 8–32 字符，拒绝常见、纯数字、纯空白、与个人信息过于相似及与当前相同的密码；允许空格、Unicode 和密码短语，不强制大小写／特殊字符组合。密码使用带随机盐的 Argon2；相同明文产生不同哈希。哈希随后由字段加密器加密入库。管理员 API 不返回原密码或哈希。
- 本人改密须验证当前密码与新密码确认值，使用独立限流并记录不含密码的审计事件；成功后当前及其他旧会话失效，重新登录。管理员创建、重置密码及 CSV 导入会设置 `must_change_password`；本人改密前后端拒绝普通业务接口，不仅隐藏前端入口。
- 账号维度和来源 IP 维度的登录限流，防止换 IP 无限尝试同一标识；一般接口还有账号／匿名 IP 限流。生产使用 Redis 原子计数，Redis 失效返回 503，不能静默放开保护。开发内存限流仅适合单进程演示。
- 服务端校验角色、资源所属院系、对象所有者、账户有效性和状态。只有 Admin 管理账户、资源、审批和撤销处罚。管理员也不能代替责任人刷卡。学生看不到 Classroom。
- 学生课程查询、详情与预约关联统一按本人有效专业过滤。院系／专业必须匹配，未分配专业的学生没有可关联课程；管理员查看全部目录不等于能替学生绕过课程权限。
- 写事务锁住账户后重新读取有效性和管理员权限，避免仅依据旧请求对象授权。通过资源 ID、预约 ID、附件 ID 越权访问被拒绝；公共日历不公开其他人的身份、原因或证据。
- 学校编号大小写唯一；邮箱查询用独立 HMAC 摘要。学校编号不允许 `@`，避免与邮箱登录空间产生歧义。

账号身份目前由本系统维护，真实大学 SSO、MFA 和实体卡防伪需要独立接入，不能由演示账号或卡字符串替代。不同登录别名分别计账号限流，但共享 IP 限流；分布式滥用还需网关监控与报警。

## 传输与浏览器边界

本地 `runhttps` 只绑定 loopback，最低 TLS 1.2；本地 CA 需要用户显式信任。生产入口示例使用 Caddy TLS，Django 强制 HTTPS、Secure Cookie、HSTS。受信代理必须覆盖转发头，`TrustedProxyMiddleware` 在安全中间件之前删除非受信来源的代理头。

API 使用 JSON、`no-store`、`nosniff`、禁止 iframe 的响应头和严格 CSP，不提供 HTML 模板。拒绝跨站写入和错误来源；同源前端必须继续将用户输入作为文本渲染，不可使用 `innerHTML` 输出原因／证据。证据链接仅保存，服务器不联网抓取，因此不会通过该字段发起 SSRF。

生产数据库及 Redis 不应直接暴露公网。Compose 示例在隔离的容器网络内使用明文服务连接，客户端入口有 TLS；若数据库／Redis 跨主机或不可信网络，需分别配置 PostgreSQL TLS（例如 `sslmode=verify-full` 和受信根证书）、Redis `rediss://` 或网络隧道。示例不能代表所有内部链路已经加密。

## 存储加密、密钥和日志

| 数据 | 保护方式 |
| --- | --- |
| 密码哈希、姓名、邮箱 | AES-256-GCM 字段加密；密码在此之前已经 Argon2 哈希 |
| 预约原因、证据文字／URL／文件、审批／撤销原因 | AES-256-GCM 认证加密，随机 nonce |
| 通知、幂等响应 | 加密保存 |
| 邮箱、卡标识查询 | 独立 INDEX_KEY 的 HMAC；卡标识不保存明文 |
| 幂等请求载荷摘要 | 精确保留内容的 HMAC，防止包含密码的载荷成为快速离线猜测入口 |
| 备份 | 加密封装并验证完整性后才允许恢复 |
| 学校编号、关系 ID、时间、资源、状态、计数和索引 | 保持可查询；需要磁盘／卷加密进一步保护 |

AES-GCM 验证失败时拒绝解密，不回退明文。`FIELD_ENCRYPTION_KEYS` 为密钥列表：首项用于新写入，后续项用于读取旧数据。`INDEX_KEY` 与字段加密钥必须不同；更换 INDEX_KEY 需要重建邮箱、卡与幂等摘要，不能直接替换。密钥应存于受保护的环境注入／secret manager，避免与数据库备份同存一处。

开发模式在 `data` 自动创建密钥。数据库和密钥必须分别备份，密钥丢失无法恢复密文；代码压缩包排除运行数据和密钥。生产不自动生成密钥，缺少配置时拒绝启动。部署人员需要在 Windows 使用 BitLocker 或等效方案，在服务器配置加密卷／托管数据库加密；代码没有自动开启全盘加密。

字段加密保护数据库静态副本，不防止已经控制应用进程、掌握密钥的攻击者。当前 AAD 为应用级命名空间，不做每个表行／字段的绑定；具备数据库写权限的攻击者可能交换有效密文。数据库写权限仍需严格限制。升级为按记录绑定的加密需要显式迁移设计。

客户端错误不包含 SQL、异常栈、密码和密钥。审计记录保存操作者、动作、对象和必要状态，不复制预约原因、密码和证据正文。运维日志及数据库审计也应限制访问、设置保留期；不要开启请求体／Authorization／Cookie 全量日志。

## 输入、事务和并发

JSON 必须是对象；拒绝未知字段、错误类型、非法枚举、超长文字、非法 Unicode、无效时间、非 15 分钟网格、越界时段和空必填项。时间来自服务器；客户端不能提交签到时间。ORM 进行参数绑定；数据库维护命令仅使用固定 SQL 或 psycopg 标识符组合，不拼接用户 SQL。

取消期限以服务器 UTC 使用日期为准，当天即使管理员也不能取消 Pending／Confirmed。当天只接受预约理由修改，拒绝时间、资源和课程字段，避免改期后取消。签退同样检查服务端时间及已签到状态，前端按钮不是唯一保护。

创建、更新和审批在事务中锁用户、资源及预约，检查资源冲突、个人冲突、额度及权限；成功响应在事务提交后生成。PostgreSQL 排斥约束在数据库层阻止有效预约区间重叠；SQLite 使用触发器和 IMMEDIATE 写事务作为演示后备。数据库忙、死锁或超时返回 503，调用方使用同一幂等键退避重试；不会报告未提交成功。

乐观版本防止丢失更新；幂等回执与业务数据原子提交，失败一起回滚。相同键并发由用户锁串行化。有效幂等回执默认保留至少 7 天，执行清理后旧键不再保证重放，客户端不得重复使用旧操作键。数据库约束仍持续防止重叠预约。

缺席事件、通知事件具有唯一约束，多次结算不会重复计次。业务定时任务由独立进程执行，启动检查验证迁移、关键冲突约束、时间数据及密钥可读性；重启后扫描补结算。SQLite 后续重建预约表时必须同时重建自定义触发器，否则启动检查会拒绝启动。

## 附件与外部组件

只接受 PDF、PNG、JPEG 且后缀／签名一致，限制 2 MiB，文件名不允许路径穿越。附件放在加密数据库字段内，不存到公开静态目录；下载先鉴权，固定安全下载名，`application/octet-stream` 和 attachment。未集成杀毒或 CDR；正式开放给不可信用户前应增加隔离扫描，管理员在受保护环境中查看文件。

持续维护仍需要依赖漏洞扫描、升级验证、日志监控、备份恢复演练、负载与容量规划。此版本的性能数据只代表 VALIDATION/PERFORMANCE 中注明的实测环境。

## 依据

- Django 5.2 部署检查：[deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/)
- Django 事务：[database transactions](https://docs.djangoproject.com/en/5.2/topics/db/transactions/)
- PostgreSQL 约束：[Django PostgreSQL constraints](https://docs.djangoproject.com/en/5.2/ref/contrib/postgres/constraints/)
- OWASP：[Password Storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)、[Cryptographic Storage](https://cheatsheetseries.owasp.org/cheatsheets/Cryptographic_Storage_Cheat_Sheet.html)、[REST Security](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html)、[File Upload](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html)
