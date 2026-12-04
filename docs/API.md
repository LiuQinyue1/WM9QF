# API 对接说明

接口无尾斜杠，JSON 使用 UTF-8，所有时间为 UTC Unix 整数秒。接口不允许浏览器跨站写入；前端与 API 必须同源。本项目已由 Django 在 `/` 提供英文前端、在 `/assets/` 提供白名单静态文件，页面通过 `/api/` 接入下述接口。使用反向代理时，保留这三个路径的同源关系。本项目不使用 Django Admin HTML 页面，管理界面通过 JSON API 完成。运行、页面和合并说明见 [FRONTEND.md](FRONTEND.md)。

## 请求和响应约定

成功：`{"data": ...}`；失败：`{"error":{"code":"...","message":"..."}}`。列表返回 `data.items` 与 `data.next_offset`，默认 50 条，最多 100 条；继续请求时带 `offset=next_offset`。空查询返回空列表。

所有业务写操作必须带 `Content-Type: application/json`、会话 cookie、`X-CSRF-Token` 和 `Idempotency-Key`。登录、退出、本人改密不要求幂等键，但要求 CSRF。幂等键为 8–128 个可见 ASCII 字符，推荐 UUID；同一用户的新操作必须换新键。同一键、同一路径和相同有效载荷重试返回原结果，并带 `Idempotency-Replayed: true`；换载荷返回 409。JSON 字段顺序不影响相同请求的判断，字符串大小写与空格保留其含义。

更新已有记录需要 `version`。客户端用读取到的版本提交；过期版本返回 `409 STALE_VERSION`，应重新读取并由用户处理冲突，不能自动覆盖。幂等重试使用原载荷和原版本，不改成新的版本。幂等回执保留期及清理见 OPERATIONS.md；超过保留期不得把旧键当作永久唯一标识。

## 典型流程

以下浏览器 JavaScript 仅展示接口调用，没有生成界面。先在前端同源页面执行：

```javascript
let csrf = (await (await fetch('/api/auth/csrf', {
  credentials: 'same-origin'
})).json()).data.csrf_token;

const login = await fetch('/api/auth/login', {
  method: 'POST', credentials: 'same-origin',
  headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
  body: JSON.stringify({ identifier: 'student-chem', password: 'DemoCampus!2026' })
});
const session = await login.json();
if (!login.ok) throw new Error(session.error.message);
csrf = session.data.csrf_token; // 登录会轮换会话与 CSRF，必须更新。

const createKey = crypto.randomUUID();
const tomorrow = new Date();
tomorrow.setUTCDate(tomorrow.getUTCDate() + 1);
tomorrow.setUTCHours(10, 0, 0, 0);
const payload = {
  resource_id: 1,
  start_at: Math.floor(tomorrow.getTime() / 1000),
  end_at: Math.floor(tomorrow.getTime() / 1000) + 3600,
  booking_reason: 'Individual study for the group assignment'
};
const response = await fetch('/api/bookings', {
  method: 'POST', credentials: 'same-origin',
  headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf,
             'Idempotency-Key': createKey },
  body: JSON.stringify(payload)
});
const result = await response.json();
if (!response.ok) throw new Error(result.error.message);
// 保留 result.data.booking_id 和 version；网络失败时重试原 createKey/payload。
```

资源 ID 需从 `/api/resources` 获取；示例 `1` 仅对应空库演示初始化。`crypto.randomUUID()` 需要安全上下文，使用 HTTPS。

## 路由

| 方法与地址 | 权限／用途 |
| --- | --- |
| GET `/api/health` | 基础数据库连通检查，不返回版本或密钥 |
| GET `/api/public-config` | UTC、网格、窗口等公开常量 |
| GET `/api/auth/csrf` | 建立会话并获得 CSRF token |
| POST `/api/auth/login` | `{identifier,password}`；identifier 为学校编号或邮箱 |
| GET `/api/auth/me` | 当前账户、当前 CSRF token、停权时间 |
| POST `/api/auth/logout` | 退出当前会话 |
| POST `/api/auth/change-password` | 本人提交 `{current_password,new_password,confirm_password}`；成功后重新登录 |
| GET `/api/catalog` | 院系、角色、资源类型及当前可见专业 `programmes` |
| GET `/api/resources[/{id}]` | 登录用户查看资源，学生看不到课堂资源 |
| POST/PATCH/DELETE `/api/resources[/{id}]` | 管理员创建／更新／删除；有历史引用不可硬删 |
| GET `/api/bookings[/{id}]` | 本人详情／列表，管理员可查全部 |
| POST `/api/bookings` | 本人普通预约、特批申请或接手 |
| PATCH `/api/bookings/{id}` | 修改可编辑的未来预约 |
| DELETE `/api/bookings/{id}` | 与 cancel 操作相同 |
| POST `/api/bookings/{id}/cancel` | `{version}`；仅 UTC 使用日期之前可取消，当天拒绝，不再送审 |
| POST `/api/bookings/{id}/check-in` | `{version,card_id}`；仅责任人，服务器时间判定 |
| POST `/api/bookings/{id}/check-out` | `{version}`；已签到责任人，从 `max(start_at,end_at−1800)` 开放 |
| GET `/api/approvals` | 管理员待审批列表 |
| POST `/api/bookings/{id}/decision` | 管理员 `{version,decision,reason}`，decision 为 APPROVE / REJECT |
| GET `/api/no-shows` | 本人缺席记录；管理员全部 |
| POST `/api/no-shows/{id}/revoke` | 管理员 `{reason}`；撤销误记缺席，重复请求幂等，不恢复旧预约 |
| GET `/api/notifications` | 仅本人站内通知 |
| POST `/api/notifications/{id}/read` | `{version}` 标记本人通知已读 |
| POST `/api/evidence` | 上传本人证据附件，返回 evidence_id |
| GET `/api/evidence/{id}` | 仅附件本人或管理员下载，禁止内联执行 |
| GET/POST/PATCH/DELETE `/api/users[/{id}]` | 管理员账户 CRUD；不得删自己或移除最后一个有效管理员 |
| GET/POST/PATCH/DELETE `/api/courses[/{id}]` | 学生读本人专业课程，教师按专业／院系读取，管理员读写全部 |
| GET `/api/calendar` | 资源占用及可接手时段，其他人的原因／身份不公开 |
| GET `/api/analytics` | 管理员用户／资源总数、预约次数、低使用资源、小时高峰及每日统计 |
| GET `/api/audit` | 管理员分页审计日志 |
| 任意 `/api/course-sessions[/{id}]` | 410，课表占用已移除 |

路径中的方括号表示列表／详情两种路由，不是实际 URL 的字符。POST 创建使用列表地址，PATCH/DELETE 使用详情地址。不支持的 HTTP 方法返回 405。

登录编号为字符串，支持 `u5839963` 和既有演示用户名；并非仅数字学号。用户对象增加 `programme_id,programme_code,programme_name,must_change_password`，未分配专业时专业字段为 null。管理员创建／重置及批量导入的账号须先改密，`must_change_password=true` 时普通业务接口返回 `403 PASSWORD_CHANGE_REQUIRED`。

改密的新密码须为 8–32 字符，拒绝常见、纯数字、纯空白、与个人信息过于相似及与当前相同的密码，不强制字符种类组合。成功返回 `{"data":{"password_changed":true,"reauthenticate":true}}`；当前及其他旧会话失效，前端应回到登录页并重新获取 CSRF。失败不得清空用户当前会话。

## 预约字段、查询和状态

创建必填 `resource_id`、`start_at`、`end_at`、`booking_reason`；可选 `course_id`、`is_special`、`evidence_text`、`evidence_url`、`evidence_id`、`takeover_of`。特批 `is_special=true` 必须至少提供一种证据；原因最多 1000 字符、证据文字最多 4000 字符、链接最多 2048 字符。链接只接受 HTTP/HTTPS，服务端不抓取 URL。

使用日期之前，普通未来预约可 PATCH `resource_id/start_at/end_at/booking_reason/course_id` 并带 `version`。到了 UTC 使用日期、尚未开始的预约，只允许提交 `version` 与 `booking_reason`；即使原值未变，也不要重复提交时间／资源／课程字段。已批准特批的资源／时段不可直接修改；取消重提仍受取消期限约束。接手预约不可编辑。变更时资格、状态、时段、次数和冲突均重新校验。

创建／修改的 `course_id` 必须在预约责任人的专业课程范围内；管理员编辑他人预约也按责任人检查。未分配专业的学生可省略课程，但不能借其他专业的课程 ID 提交。普通预约仍支持当天未来时段，例如 14:12 最早 14:15；客户端不能提交自定义当前时间绕过判定。

| 查询 | 参数 |
| --- | --- |
| resources | `q,type_code,department_id,status,limit,offset` |
| bookings | `history=0/1,scope=mine/all,status,limit,offset`；all 仅 Admin |
| users | `q` 学校编号前缀、`limit,offset`；不对密文邮箱做模糊检索 |
| calendar | 必填 `resource_id,start_at,end_at`，范围最多 31 天 |
| analytics | 可选 `start_at,end_at`，默认近 30 天，最多 366 天 |
| 其他列表 | `limit,offset` |

预约返回 `booking_status`、`version`、`checkin_at`、`checkout_at`、`quota_charged`、`is_special`、`is_takeover`、`cancel_reason`、审批原因和前端参考 `actions` 等。新增 `checkout_available_at`（UTC Unix 秒）、`time_editable`、`reason_only_edit`。当天不返回 cancel；未开始且允许修改理由时仍返回 edit，但 `time_editable=false`、`reason_only_edit=true`；签退按钮到允许时刻且已签到才出现。可操作性最终以服务器实时检查为准。

| 状态 | 占用预约区间 | 含义 |
| --- | --- | --- |
| PENDING | 是 | 特批待审批 |
| CONFIRMED | 是 | 已确认、等待签到 |
| CHECKED_IN | 是 | 已签到、等待签退 |
| CANCEL_PENDING | 是 | 仅升级前的历史取消待审；保留审批及缺席暂缓，不再新建 |
| COMPLETED | 否 | 已签退，进入历史 |
| CANCELLED | 否 | 主动取消、批准取消、缺席或停权取消 |
| REJECTED | 否 | 预约特批拒绝 |

资源返回的 `denial_reason` 表示当前角色／院系或资源状态的拒绝原因；`can_book` 不是某个时段的实时保证，仍需提交时检查停权、额度和冲突。

日历提供的是占用事件，前端按 UTC 09:00–21:00 的 15 分钟网格计算空格。其他人的占用只返回时间／状态，不返回负责人、原因和证据；`occupied_now` 表示已签到尚未签退，可能超过原预约结束时间。

`data.takeover_offers` 是可接手区间列表，每项含 `takeover_of,start_at,end_at,requires_special`，不公开原预约人。新建预约时原样带上该项的 `takeover_of`、起止时间和资源 ID，并填写本人的原因；如果 `requires_special=true`，还需特批和证据。报价按服务器当前时间对齐到下一个 15 分钟边界，提交前可能过期，冲突时重新获取日历。不能接手自己的缺席／取消预约绕过次数限制。

## 管理员写入及证据

用户创建字段：`school_id,user_name,email_address,password,role,department_id,programme_id,card_id,is_active`。前五项必填；Student/Teacher 还必须有院系，新增 Student 必须指定该院系的有效专业。学校编号只含 ASCII 字母、数字、点、下划线、连字符，首字符为字母或数字；保存为小写，创建后不可修改。API 角色值为 STUDENT、TEACHER、OTHER、ADMIN。更新带 version；管理员设置新密码后强制本人改密，不能自行传入 `must_change_password=false` 绕过。密码、哈希、卡摘要永不返回。

资源创建字段：`resource_code,resource_name,type_code,resource_status,department_id,capacity,location`。code/name/type 必填；SPECIALIST_EQUIPMENT 必须绑定院系。type 值见 RULES.md 对应的 API 常量；status 为 ACTIVE、MAINTENANCE、RETIRED。已有有效预约时不能改变资源类型、院系或可用状态；须先处理预约，历史记录保留。

课程字段：`course_code,course_name,is_active,programme_ids`；专业关联使用 ID 数组。返回增加 `programme_ids,programme_names`。学生的列表与详情权限同样受专业约束，隐藏课程的详情返回 404。删除用户／资源／课程若有受保护历史引用返回 409，建议停用用户、退役资源、停用课程。

批量学生导入由本机管理命令完成，不新增公开注册接口，CSV 字段和命令见 [COURSE_SOURCES.md](COURSE_SOURCES.md)。

证据上传：`{"filename":"proof.pdf","content_base64":"..."}`，PDF、PNG、JPEG，后缀和头部签名匹配，解码大小 1 byte–2 MiB。只保存并下载，不执行、渲染或抓取附件。魔数检查不等于病毒扫描，正式部署需接入恶意文件扫描／隔离流程。

## 常见错误

| HTTP | code 示例 | 前端处理 |
| --- | --- | --- |
| 401 | AUTH_REQUIRED、INVALID_CREDENTIALS | 登录／重新登录；不能推断账号是否存在 |
| 403 | CSRF_FAILED | 重新获取 token；登录后采用新 token |
| 403 | PASSWORD_CHANGE_REQUIRED、CURRENT_PASSWORD_INCORRECT | 先完成本人改密，或更正当前密码 |
| 403 | RESOURCE_ACCESS_DENIED、DAILY_RESOURCE_LIMIT | 解释硬规则，特批不能绕过 |
| 403 | BOOKING_SUSPENDED、OUTSIDE_BOOKING_WINDOW、SPECIAL_APPROVAL_REQUIRED | 可在其他硬规则满足时填写特批理由和证据 |
| 404 | NOT_FOUND | 不存在或当前用户不可见，避免枚举他人对象 |
| 409 | STALE_VERSION、IDEMPOTENCY_CONFLICT、RESOURCE_CONFLICT、PERSONAL_CONFLICT | 重新获取数据、处理冲突；不得强行覆盖 |
| 409 | CANCELLATION_DEADLINE_PASSED、SAME_DAY_CHANGE_FORBIDDEN | 使用日当天不能取消或改时间／资源／课程，只允许开始前改理由 |
| 409 | CHECKOUT_WINDOW_CLOSED | 等待 `checkout_available_at` 后签退 |
| 422 | INVALID_PASSWORD、PASSWORD_UNCHANGED、PASSWORD_CONFIRMATION_MISMATCH | 按密码要求重新填写，确认两次新密码相同 |
| 413 / 415 / 422 | BODY_TOO_LARGE、JSON_REQUIRED、INVALID_INPUT 等 | 修正大小、类型、必填项与时段 |
| 429 | RATE_LIMITED | 暂停请求，按 Retry-After 与错误提示重试 |
| 503 | DATABASE_BUSY、RATE_LIMIT_UNAVAILABLE | 指数退避，业务重试保留原幂等键和原载荷 |

500 为未预期错误，仅返回通用信息，服务器保留受控日志。客户端不接收 SQL、内部路径、密钥、密码或堆栈。真实测试结果见 VALIDATION.md。
