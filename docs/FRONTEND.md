# Campus Booking V2 前端运行与合并说明

本次实现直接对接现有 Django V2 后端，界面为英文，注释和说明为中文。首页、静态资源和 API 由同一个 Django 服务提供，启动后访问 `https://localhost:8443/`。

当前可运行工作副本位于：

```text
C:\Users\Thunderobot\Documents\Codex\2026-12-03\new-chat-13\CampusBookingV2_Frontend
```

开发基础为：

```text
C:\Users\Thunderobot\Music\Desktop\新建文件夹 (3)\WM9QF\assignment\group assignment\CampusBooking_Django_V2_Backend\CampusBookingV2
```

当前环境对原目录的写入受限，因此只读取其代码并在独立副本中实现；原项目文件、数据库、密钥、Git 配置和虚拟环境没有被覆盖。工作副本运行时生成的演示数据与原项目数据相互独立。

## 1. 运行方式

前端使用原生 HTML、CSS 与 JavaScript ES modules，不需要 React、Vue、Node.js、npm 安装或前端构建。浏览器必须通过 Django 的网址打开，不能双击 `frontend/index.html` 使用 `file://` 访问。

### 已经能运行 V2 后端

合并前端文件后，在项目根目录使用现有解释器执行原命令：

```powershell
.\.venv\Scripts\python.exe manage.py runhttps
```

打开：

```text
https://localhost:8443/
```

终端仍可能打印 `/api/health`，这是保留的后端健康检查地址；前端入口是同一域名的 `/`。使用 HTTPS 时按 [OPERATIONS.md](OPERATIONS.md) 处理本地证书信任。

### 在新副本首次运行

在 PowerShell 中执行：

```powershell
Set-Location -LiteralPath 'C:\Users\Thunderobot\Documents\Codex\2026-12-03\new-chat-13\CampusBookingV2_Frontend'
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
```

仅当这是空的开发数据库时，初始化演示数据：

```powershell
.\.venv\Scripts\python.exe manage.py seed_demo
```

已有数据时跳过 `seed_demo`，不要为了运行前端删除数据库。该命令会拒绝重复初始化。

随后执行：

```powershell
.\.venv\Scripts\python.exe manage.py startup_check
.\.venv\Scripts\python.exe manage.py create_local_cert
.\.venv\Scripts\python.exe manage.py runhttps
```

如果已经有本地证书，按原后端说明复用。PyCharm 将解释器设为项目内 `.venv\Scripts\python.exe`，工作目录设为包含 `manage.py` 的项目根目录。若没有 Python 3.12，安装兼容解释器后再创建虚拟环境。

另开终端运行原有缺席结算命令，让没有页面请求时也能定期处理过期预约：

```powershell
.\.venv\Scripts\python.exe manage.py sweep_bookings --watch --interval 5
```

## 2. 演示账号

以下账号由 `seed_demo` 创建，不是前端硬编码的登录后门。只有初始化过演示数据的开发库才有这些账号。

| 角色 | 学校编号示例 | 密码 | 模拟签到卡号 |
| --- | --- | --- | --- |
| 学生 | `student-chem`、`student-cs`、`student-wmg` | `DemoCampus!2026` | `CARD-student-chem` 等 |
| 教师 | `teacher-chem`、`teacher-cs`、`teacher-wmg` | `DemoCampus!2026` | `CARD-teacher-chem` 等 |
| 管理员 | `admin` | `DemoCampus!2026` | 管理员身份不自动具有普通预约资格 |
| 其他角色 | `other` | `DemoCampus!2026` | 按后端角色规则限制预约 |

可以使用管理员账号查看维护功能，再退出并用学生或教师账号检验不同资源的可预约权限。管理员查看全部预约时，在预约页的 `Scope` 中选择 `All users`。

## 3. 页面与操作

| 英文页面／功能 | 用途 |
| --- | --- |
| Sign in | 学校编号或邮箱登录；使用真实会话和 CSRF |
| Explore spaces | 按资源类型、院系、名称／编号筛选；查看资源信息及 UTC 周日历 |
| Book a resource | 填写日期、起止时间、原因及可选课程；提交普通预约或特批 |
| Take over this slot | 使用后端给出的释放时段接手预约；固定原报价的时段与接手编号 |
| My bookings | 查看有效预约，按后端允许的操作编辑、取消、签到、签退 |
| Booking history | 查看已完成、已取消、已拒绝记录及原因 |
| Notifications | 阅读本人站内通知并标记已读 |
| My account | 查看角色、院系、停权状态及缺席记录 |
| Approval requests | 管理员查看证据并批准／拒绝特批或当日取消申请 |
| Manage resources | 管理员创建、编辑、停用／退役或删除资源 |
| People | 管理员维护账号、角色、院系、卡号和密码 |
| Course catalogue | 查看课程；管理员创建、编辑、停用或删除课程 |
| Reports | 管理员查看选定 UTC 日期范围内的预约、出勤、资源需求和时段统计 |
| Attendance | 管理员查看缺席记录，并填写理由撤销误记 |
| Activity log | 管理员分页查看审计事件 |

日历颜色区分可用、已预约、正在使用、待审批／不可用等状态。某个资源的 `can_book` 仅表示角色及资源状态允许，不保证所选时段仍空闲；提交时由后端重新验证冲突、额度、停权与资格。

预约操作使用后端 `actions` 决定按钮是否出现。签到只允许预约责任人执行，需要输入与账号关联的模拟卡号；窗口由服务器接收请求的时间判定。管理员可管理他人预约，但不能代替他人完成签到签退。

## 4. 时间与业务规则

- 全部页面显示、日历计算和请求提交固定为 **UTC+0**，不跟随 Windows 时区、浏览器时区或英国夏令时变化。
- 普通预约允许今天及之后 6 个 UTC 日期，共 7 个使用日期；这不是从当前时刻起连续 168 小时。
- 开放时段为每天 09:00–21:00 UTC，起止按 15 分钟间隔，单次 15 分钟至 2 小时，且在同一天内。
- 超出普通日期窗口、停权期间或教师辅导时长例外需选择特批，并提供文字、HTTP/HTTPS 链接或附件中的至少一种证据。特批不能绕过角色、院系、资源状态、硬性时段、次数和冲突限制。
- 附件支持 PDF、PNG、JPEG，大小为 1 byte–2 MiB；后端仍校验内容签名。证据使用文本显示或下载，不内联执行。
- 当日取消通常进入 `CANCEL_PENDING`，需管理员处理；其占位和出勤规则以原后端为准。
- 课程用于说明预约背景，不产生课表占用。容量是资源说明，一次预约预订整间或整项资源。

完整角色矩阵、额度、签到边界、缺席停权和特批规则见 [RULES.md](RULES.md)。前端提示不替代服务器判定。

## 5. 代码结构与接口约定

| 文件 | 责任 |
| --- | --- |
| `frontend/index.html` | HTML 入口、主容器与模块引用 |
| `frontend/views.py` | 首页与静态资源白名单，支持 `DEBUG=False` |
| `frontend/static/core.js` | API 客户端、CSRF、幂等重试、文本节点工具与 UTC 格式化 |
| `frontend/static/app.js` | 登录、导航、资源筛选、周日历及通用对话框 |
| `frontend/static/bookings.js` | 预约、证据上传、接手、签到签退、历史、通知和个人资料 |
| `frontend/static/admin.js` | 审批、账号、资源、课程、缺席撤销、统计和审计 |
| `frontend/static/styles.css` | 英文界面样式、周日历及移动端布局 |
| `config/urls.py` | 在现有 API 之前加入 `/` 与 `/assets/` 路由 |
| `booking/middleware.py` | 仅为可信 HTML 入口配置同源脚本／样式 CSP，API 保留原有限制 |
| `tests/test_frontend.py` | 首页、静态文件、访问边界与真实 API 会话流程测试 |
| `tests/frontend_core.test.mjs` | API 客户端重试、CSRF、版本处理和 UTC 格式化测试 |

`ApiClient` 只请求同源 `/api/` 地址，使用会话 cookie。登录前获取 CSRF，登录成功后更新轮换的 token；写操作携带 `X-CSRF-Token`。API 采用的请求与字段定义保持不变，见 [API.md](API.md)。

业务写入携带 `Idempotency-Key`。同一页面中，网络故障或暂时服务失败后的原样重试保留原幂等键、请求载荷与版本号；双击中的同一请求共享在途操作。若仍无法确认结果，页面显示错误而不是宣告成功。待确认操作保存在当前页面内存中，刷新页面会丢失该客户端记录；此时应先查询预约或管理列表确认结果，再决定是否重新提交。

更新、取消、审批及签到签退使用读取到的 `version`。收到 `409 STALE_VERSION` 时，关闭表单、刷新列表、核对最新数据后重新操作，前端不会自动改用新版本强行覆盖。资源编辑只提交实际改变的字段，避免只改名称时因为重复提交类型／状态／院系而被后端的占用检查拒绝。

资源名称、原因、证据和审计内容通过文本节点插入页面，不将用户内容当作 HTML。普通用户的页面隐藏管理入口，但真正的访问控制仍由每个后端接口执行。

## 6. 合并到现有 V2 后端

先停止目标项目服务并备份目标目录。确认目标是本次使用的 `CampusBookingV2`，具有 `booking/api.py`、`booking/serializers.py` 和本文所述 V2 API。旧 `project code` 使用不同应用结构与接口时，不能直接套用这些文件。

按相对路径合并以下内容：

| 相对路径 | 合并方式 |
| --- | --- |
| `frontend/` | 新增整个目录及其文件；如果已有同名目录，先比较并备份 |
| `config/urls.py` | 用本次版本更新；如果目标已自行增加路由，手工保留后再合并 |
| `booking/middleware.py` | 合入可信首页的 CSP 分支；不同版本应比较差异，避免覆盖其他改动 |
| `tests/test_frontend.py` | 新增前端托管及会话测试 |
| `tests/frontend_core.test.mjs`、`tests/frontend_semantics.test.mjs` | 新增可选的 JavaScript 开发与结构测试 |
| `README.md`、`docs/API.md`、`docs/FRONTEND.md` | 更新运行和接口说明 |

**不要复制或覆盖 `.git/`、`.venv/`、`data/`、数据库、密钥或证书；不要把整个工作副本覆盖到旧项目。** 这些前端改动不需要新的数据库迁移，也不需要替换原有数据。若目标后端代码已经被其他组员修改，先比较 `config/urls.py` 和 `booking/middleware.py`，将新增路由及 CSP 分支合入当前版本。

完成后在目标目录执行：

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py test tests.test_frontend
.\.venv\Scripts\python.exe manage.py runhttps
```

访问首页并用目标数据库已有账号登录。如果浏览器仍显示旧页面，重新加载页面；不要重新初始化已有数据库。

## 7. 验证范围与现有边界

新增自动化检查覆盖首页与静态文件托管、HTML 与 API 的 CSP 区别、静态路径白名单、真实会话下的登录／预约／签到／签退／历史／退出，以及 API 客户端重试与版本行为。它们验证的是指定边界，不能代替真实浏览器的全部点击和视觉验收。

本次新增 7 项 Django 测试、17 项 JavaScript 测试通过。浏览器因本地端口连接超时未完成验收；官方 W3C 校验、屏幕阅读器与真实 HTTPS 信任链也未完成。完整套件还存在原有的 Windows 备份测试问题。详见 [FRONTEND_VALIDATION.md](FRONTEND_VALIDATION.md)；原后端的 VALIDATION.md 不自动等同于新前端验收。

仍沿用后端已有能力边界：学校账号由管理员维护，未接入 Warwick SSO；签到卡号是读卡器输入模拟，未连接实体硬件；通知保存在站内，不发送真实邮件。当前本机 SQLite 适合课程演示，生产部署要求与 PostgreSQL／Redis 配置见 [OPERATIONS.md](OPERATIONS.md)。报表中的资源指标是预约次数，不能解释成空间实际占用百分比。

## 8. HTML 语义与无障碍检查

本次按标准 HTML 元素与可访问性语义实现界面，并对相关源码进行检查；这不等于取得 W3C 认证，也不等于已完成整个网站的 WCAG 合规审计。

| 已实现／已检查项目 | 具体处理 |
| --- | --- |
| 文档基础 | HTML5 doctype、`lang="en"`、UTF-8、viewport、页面标题 |
| 表单标签 | 通用 `field()` 为可标记控件生成唯一 ID，以 `<label for>` 显式关联；搜索与筛选控件具有可访问名称 |
| 标准交互元素 | 操作使用原生 `<button>`、链接、表单、`<select>` 与 `<dialog>`，不以普通文本模拟按钮 |
| 管理表格 | 使用 `<caption>`、`<thead>`、`<tbody>` 和 `<th scope="col">`；横向滚动容器可通过键盘聚焦并有名称 |
| 标题层级 | 每个正常管理页面由 `h1` 开始；统计分区使用 `h2`；空状态使用强调文字，避免为装饰而跳到 `h3` |
| 加载与反馈 | 分页状态使用 `role="status"`／`aria-live`，请求期间标记 `aria-busy`；错误提供文字说明与重试入口 |
| 状态表达 | 状态徽标含明确文字，不只依赖颜色；统计条同时显示名称与精确数量，`<meter>` 有可访问名称 |
| 对话框 | 使用原生对话框和有名称的关闭／取消／提交按钮，关闭后尝试返回原触发控件；请求提交中阻止重复操作 |
| 用户内容 | 数据按文本输出；证据链接限制为 HTTP/HTTPS；附件使用下载入口 |

本模块的 JavaScript 已执行语法检查。页面托管与 API 流程自动测试验证安全和请求行为，并不验证所有动态 DOM、屏幕阅读器读出或视觉对比度。W3C 标记验证、键盘逐步操作、焦点可见性、放大／窄屏显示、各状态的颜色对比，以及辅助技术体验，需要分别按最终运行页面核验。未完成的检查不能写为“全面符合 WCAG 2.2 AA”或“W3C 全部通过”。
