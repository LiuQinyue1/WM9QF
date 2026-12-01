# CampusBooking 设计说明

## 目标与范围

原型将原先分散的校园学习资源预约集中到关系数据库中，支持学生或教师预约资源、管理人员安排教学占用，以及以汇总数据观察需求。用户的身份、专业、管理员标志和部门管理授权分别表达。

本地后端采用 Django 5.2 与 SQLite，现有前端继续使用浏览器原生 ES modules。本次只迁移后端。重点是清楚展示数据关系、OOP、业务规则、CRUD 和测试；不引入没有实际需求的微服务、消息队列或前端框架。

## 分层与职责

```mermaid
flowchart TD
    UI["Existing browser UI"] --> HTTP["Django URLs and views"]
    HTTP --> SESSION["Django session ORM"]
    HTTP --> FAC["CampusService facade"]
    FAC --> DOMAIN["Domain services and policy"]
    DOMAIN --> MODEL["Resource subclasses"]
    DOMAIN --> REPO["Repositories"]
    REPO --> DB["SQLite constraints and triggers"]
```

浏览器负责渲染、收集输入和显示错误；Django 的视图和中间件负责路由、JSON、身份和 CSRF；业务服务决定是否允许预约和状态转换；仓储负责参数化 SQL 与数据映射；数据库负责引用完整性和最终冲突防线。

`CampusService` 是前后端之间的稳定门面，并组合较小的服务。它不应把认证、所有 SQL、渲染和每种资源行为都集中到一个巨大类。可注入时钟使签到窗口、未到场和冻结规则能够在测试中确定地重现。

| 模块 | 主要类／职责 |
| --- | --- |
| `config/`、`manage.py` | Django 配置、根路由、WSGI／ASGI 和命令入口 |
| `booking_api/views.py`、`urls.py`、`security.py`、`authentication.py` | Django 视图、JSON、持久会话认证和 CSRF |
| `booking_api/runtime.py`、`management/` | 业务服务组合、初始化和未到场任务 |
| `campus_booking/auth.py` | 保留原账号 Argon2id／scrypt 密码格式 |
| `services.py` | `CampusService` 门面和服务组合 |
| `booking_service.py` | `BookingService`：预约、动作、日历、未到场与冻结 |
| `resource_service.py` | `ResourceService`：资源、目录和教学安排 |
| `user_service.py` | `UserService`：用户及部门授权 |
| `analytics.py` | `AnalyticsService`：时间分摊和聚合 |
| `models.py`、`policy.py` | Resource 子类、工厂和可配置 `Policy` |
| `repositories.py`、`database.py` | 参数化 SQL、连接、事务和初始化 |
| `web/api.js`、`web/time.js`、`web/calendar.js`、`web/app.js` | 请求、日期转换、日历渲染与页面交互 |

| 课程原则 | 本项目中的具体应用 | 避免的误解 |
| --- | --- | --- |
| 单一职责／SoC | HTTP、领域规则、仓储和页面各自负责不同变化原因 | 不等于每个函数都必须单独建类 |
| DRY | 共享时间重叠判断、权限检查和状态规则 | UI 提示与服务端验证可以分别存在，后者是权威 |
| KISS | 本地单进程服务和 SQLite，单预约对应单资源 | 简单不等于取消外键、事务或权限校验 |
| YAGNI | 暂不做重复排课、多人名额、支付和通知 | 只把这些写入明确的未来扩展，而不伪装已完成 |
| 开闭原则 | 资源类型通过子类注册和共同接口扩展 | 子类应有实际行为差异，不能只换类名 |
| 依赖倒置的方向 | 服务通过数据库／仓储和时钟边界协作 | 原型无需为每个具体类机械地添加抽象接口 |

## Django 与原数据库的边界

Django 视图直接调用领域服务，没有把旧 WSGI 应用挂载到 Django 内部。会话使用 `django.contrib.sessions` 的 ORM 模型，存入独立 `data/django.sqlite`；业务表继续由 `campus_booking.database.Database` 和参数化 SQL 访问，默认演示业务库为 `data/demo.sqlite`。两者不可配置成同一个文件。

保留 SQL 层可继续使用现有数据库触发器、视图、索引和 `BEGIN IMMEDIATE` 冲突处理。这个版本并未将业务实体迁移为 Django ORM 的 `Model`，不能把资源领域类 `models.py` 描述为 Django ORM 表映射。

用户身份仍来自原 `user_info`，没有额外启用 `django.contrib.auth` 或 Django `/admin/`。初始化已有业务库检查兼容结构并增量补齐应用扩展；`manage.py migrate` 仅管理会话库。

未到场周期扫描是独立管理命令 `manage.py sweep_no_shows --watch --interval 30`，避免 Django 自动重载时重复启动线程。业务请求仍刷新未到场状态。
## 资源对象模型

| 类型代码 | Python 子类 | 业务含义 |
| --- | --- | --- |
| `ROOM` | `StudyRoom` | 整间自习／学习房间 |
| `COMPUTER_LAB` | `ComputerLab` | 可整体预约的计算机教室 |
| `COMPUTER_SEAT` | `ComputerSeat` | 归属于教室的固定电脑桌位 |
| `EQUIPMENT` | `SpecialistEquipment` | 独立专业设备 |
| `ACADEMIC_SUPPORT` | `AcademicSupportSession` | 独占时段的学术支持预约 |
| `GROUP_SPACE` | `GroupWorkSpace` | 小组协作空间 |

这些子类共享资源标识和安排时间的通用规则，同时提供类型相关标签、能力或预约提示。房间与桌位的排斥仍由统一规则处理，避免每个子类复制一套 SQL。

`Resource.from_row()` 根据 `type_code` 选择子类；共同的 `as_dict()` 使用该子类的 `booking_hint` 和 `capabilities`。因此类型差异体现在界面提示和能力元数据，核心时间冲突仍共享同一实现。

这里的学术支持资源是一个独占预约单位；“同场多人参加、按名额报名”需要容量模型，当前没有实现。资源的 `parent_resource_id` 表示整体与固定组成部分，不表示便携设备的存放位置。

## 核心关系与状态

```mermaid
erDiagram
    PROGRAMME_INFO ||--o{ USER_INFO : belongs_to
    ROLE_INFO ||--o{ USER_INFO : identity
    USER_INFO ||--o{ BOOKING_RESOURCE_INFO : owns
    RESOURCE_INFO ||--o{ BOOKING_RESOURCE_INFO : reserved
    RESOURCE_INFO o|--o{ RESOURCE_INFO : contains
    RESOURCE_DEPARTMENT_INFO ||--o{ RESOURCE_INFO : manages
    USER_INFO ||--o{ DEPARTMENT_MANAGER : authorised
    RESOURCE_DEPARTMENT_INFO ||--o{ DEPARTMENT_MANAGER : scope
    COURSE_INFO ||--o{ COURSE_SESSION : scheduled
    RESOURCE_INFO ||--o{ COURSE_SESSION : occupied
```

专业与某门课程分别存储。`COURSE_SESSION` 是具体日期的一次教学占用，`BOOKING_RESOURCE_INFO` 是个人预约。两者都必须检查对方的有效占用。

预约始终保留在同一张主表。`current_bookings` 与 `booking_history` 是状态筛选视图，不复制或搬移数据，也不自动实现按用户的访问限制。

```mermaid
stateDiagram-v2
    BOOKED --> CHECKED_IN: 签到
    CHECKED_IN --> COMPLETED: 签退
    BOOKED --> CANCELLED: 取消
    BOOKED --> NO_SHOW: 超过签到期限
```

`BOOKED`、`CHECKED_IN` 为当前预约；其余为历史。终态不能普通编辑或删除，防止历史统计被改写。允许删除的未开始预约与取消不同：删除不留预约历史，取消保留。

## 冲突、事务与并发

两个时间区间重叠的条件为 `existing_start < new_end AND existing_end > new_start`。同一资源或直接父子资源发生重叠时拒绝；同一房间不同桌位允许重叠。

应用的写事务使用 `BEGIN IMMEDIATE`，每个连接启用外键。数据库触发器对新建和修改预约、排课都进行冲突校验，因此不能只通过“先查空闲再写入”来避免竞争。写入失败时回滚整个事务，不能把数据库繁忙当成保存成功。

SQLite 同时只有一个写事务，适合此本地原型，不代表已验证高并发校园部署。层级限定为房间／计算机教室与固定桌位两层；类型和父节点创建后不可任意变更，以保持既有占用语义。

## 时间与可配置策略

数据库和 API 的 `*_at` 为 UTC Unix 秒。校园日历、自然月未到场次数和按小时统计使用 `Europe/London`。策略默认 15 分钟边界、开始前 15 分钟签到、开始后最多 15 分钟截止；不应在数据库结构中把英国时间固定写成 UTC+0。

应用在基础 SQL 之外增加运行所需的策略／元数据扩展，例如记录冻结期间和演示标记。基础 SQL 中“未自动实施签到期限”的说明针对单独执行 SQL；应用层额外实施策略，两者职责不同。

扩展表为 `app_metadata(key, value)` 和 `booking_suspension(user_id, month_key, started_at, ends_at, trigger_booking_id)`；后者按用户与月份记录触发来源，避免每次请求重新延长冻结。扩展 SQL 位于 `SQL/02_app_extensions.sql`。

Python 优先读取 IANA `Europe/London` 数据；本版本将 `tzdata` 列为依赖，Windows 也能获取标准时区规则。保留的旧领域代码仍有现代英国规则后备实现，但正常安装不依赖该后备。前端明确拒绝春季不存在的本地时间和秋季含糊的本地时间。

第四次未到场按该次签到截止时刻计算冻结起点，冻结一个日历月，目标月份的日期不足时取月末。规则仍是需求假设，应由访谈确认。已经签到而未签退的预约不会被系统捏造实际签退时间。

预约日历颜色按状态确定：`BOOKED` 蓝色、`CHECKED_IN` 绿色，签到后立即变化；课程是否绿色按当前时间是否处于课程时段判断。已签到事件在签退前保持绿色，但日历事件跨度和新建／改期冲突判断仍采用原预约起止时间，不自动延长；后续时段预约仍可能创建。

实际签到增加独立的当前占用防线：若同一资源或直接父子资源已有其他 `CHECKED_IN`（包括超时未签退）、当前时刻处于其他 `BOOKED` 时段或有效教学时段，返回 HTTP 409 `RESOURCE_IN_USE`，并在可操作动作中暂时省略 `check-in`。不同桌位不互斥。检查及签到更新置于同一个 `BEGIN IMMEDIATE` 事务，避免两人同时实际签到。这里依赖业务记录而非传感器；不会自动签退前一用户或处理现场超时纠纷。

## 认证、授权与隐私

- Django 将会话持久保存到独立会话库，默认 8 小时到期；Cookie 使用 HttpOnly 与 SameSite=Strict。保留会话库和稳定密钥时重启不清空会话。每次认证重新读取账号状态、权限及密码指纹，改密码使旧会话失效。
- 已登录写操作携带 `X-CSRF-Token`，由 Django CSRF 中间件校验；存在 Origin 时严格检查来源。登录兼容原前端，无预取 token 步骤，只接受 JSON，并额外校验来源和 Fetch-Metadata。
- 预约所有权由服务器从会话确认，不接受客户端随意指定本人 ID。
- 普通用户读取自己的历史；管理员才能访问全体历史和用户管理；部门管理人员按被授权部门维护资源和教学安排。
- 资源调入／调出其他部门时同时检查旧、新部门权限，避免通过改部门获得管理能力。
- 普通用户看到其他人的占用时间，个人姓名、原因和可操作预约标识被遮蔽；API 不返回密码哈希。
- 密码优先 Argon2id，未安装可选依赖时为标准库 scrypt；不得将降级运行描述成 Argon2id。

这是应用级访问控制。SQLite 文件本身没有多用户数据库账号隔离；能直接读取文件的人不受网页权限保护。原型没有提供公网 TLS、学校 SSO、完整审计或长期数据保留政策。

## 统计解释与测试证据

预约次数使用查询期间内的预约开始时间。按小时的已订时长按所覆盖的校园小时分摊，并裁剪到查询期间。实际时长来自签到和签退；不能把预约次数称为利用率，也不能未经定义直接相加房间小时与桌位小时。

测试通过可注入时钟验证截止边界、冻结和跨时段统计；临时数据库隔离测试数据。原 WSGI 版本的测试先行历史不等同于 Django 迁移的验证。迁移后的接口测试使用真实 Django 客户端和中间件。后续回归测试和人工界面检查应各自报告，不以一条测试通过代替全部功能验证。

执行命令和结果记录入口见 [README](../README.md)。最终数量和失败情况以实际运行输出为准。

另有 `node --test tests/test_time.mjs` 验证前端日期转换及夏令时边界；它不等同于完整浏览器操作测试，Node.js 也不是运行本应用的依赖。

## 仍需改进

| 当前边界 | 进一步工作的条件 |
| --- | --- |
| 单进程、本地 SQLite | 若需要多人持续访问，评估生产服务器、数据库迁移与压力测试 |
| 具体日期排课 | 有明确重复排课需求后加入教学周、停课和调课例外 |
| 独占资源 | 多人支持课需增加容量、参加者与名额占用模型 |
| 登录限流使用进程内缓存 | 多进程部署需要共享缓存与原子计数；学校统一登录需单独接入 SSO |
| 基础汇总 | 利用率需定义开放时长；公平性需引入人数、需求与可访问资源 |
| 策略为默认假设 | 访谈确认签到窗口、处罚期限、管理员纠错和审计流程 |
| 超时使用仅阻止冲突的实际签到，不自动延长预约 | 确认提醒、管理员处理及现场协调流程，不能将未签退记录等同于占用传感器 |

这些限制应在展示中说明，而不是把未来方案列为当前已完成能力。

