# Campus Booking V2 前端运行说明

本次实现直接对接现有 Django V2 后端，界面为英文，注释和说明为中文。首页、静态资源和 API 由同一个 Django 服务提供，启动后访问 `https://localhost:8443/`。

当前可运行工作副本位于：

```text
C:\Users\Thunderobot\Documents\Codex\2026-12-03\new-chat-13\CampusBookingV2_Frontend
```

开发基础为：

```text
C:\Users\Thunderobot\Music\Desktop\新建文件夹 (3)\WM9QF\assignment\group assignment\CampusBooking_Django_V2_Backend\CampusBookingV2
```

前端初版基于上述后端副本实现，本次功能直接修改 `CampusBookingV2_Frontend` 内已有代码。该目录已经包含完整前后端；组员拿到完整代码后直接配置运行，无需另行合并前端。已有数据库升级见 [UPDATE_2026-12.md](UPDATE_2026-12.md)。

## 1. 运行方式

前端使用原生 HTML、CSS 与 JavaScript ES modules，不需要 React、Vue、Node.js、npm 安装或前端构建。浏览器必须通过 Django 的网址打开，不能双击 `frontend/index.html` 使用 `file://` 访问。

### 已经能运行 V2 后端

更新完整代码后，先按更新说明执行迁移和课程加载，再在项目根目录使用现有解释器启动：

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
.\.venv\Scripts\python.exe manage.py load_course_catalogue --assign-demo-users
```

已有数据时跳过 `seed_demo`，不要为了运行前端删除数据库。该命令会拒绝重复初始化；已有库仍须执行 `migrate` 和 `load_course_catalogue --assign-demo-users`。课程加载仅给明确匹配的演示学生分配示例专业，不会猜测真实学生所属专业。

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
| Sign in | 学校编号或邮箱登录，支持 `u5839963`；首次使用管理员设置的密码须先改密 |
| Explore spaces | 按资源类型、院系、名称／编号筛选；查看资源信息及 UTC 周日历 |
| Book a resource | 填写日期、起止时间、原因及可选课程；提交普通预约或特批 |
| Take over this slot | 使用后端给出的释放时段接手预约；固定原报价的时段与接手编号 |
| My bookings | 查看有效预约，按后端允许的操作编辑、取消、签到、签退 |
| Booking history | 查看已完成、已取消、已拒绝记录及原因 |
| Notifications | 阅读本人站内通知并标记已读 |
| My account | 查看角色、院系、专业、停权及缺席记录；本人修改密码 |
| Approval requests | 管理员处理特批及升级前遗留的取消申请；不再创建当天取消申请 |
| Manage resources | 管理员创建、编辑、停用／退役或删除资源 |
| People | 管理员维护账号、角色、院系、专业、卡号和临时密码 |
| Course catalogue | 学生只看本人专业课程；管理员维护课程及所属专业 |
| Reports | 管理员查看选定 UTC 日期范围内的预约、出勤、资源需求和时段统计 |
| Attendance | 管理员查看缺席记录，并填写理由撤销误记 |
| Activity log | 管理员分页查看审计事件 |

日历颜色区分可用、已预约、正在使用、待审批与过去时段，并提供文字图例。当天只在日期表头显示 `Today`／日期标记，整列不再使用预约紫色；当天尚未过去的空闲时段仍可选择。某个资源的 `can_book` 仅表示角色及资源状态允许，不保证所选时段仍空闲；提交时由后端重新验证冲突、额度、停权与资格。

预约操作使用后端 `actions` 决定按钮是否出现。签到只允许预约责任人执行，需要输入与账号关联的模拟卡号；窗口由服务器接收请求的时间判定。管理员可管理他人预约，但不能代替他人完成签到签退。

在 `My account → Change password` 填写当前密码、新密码和确认密码。新密码 8–32 字符，允许密码短语，不强制字符种类组合；拒绝常见、纯数字、纯空白、与个人信息过于相似或当前相同的密码。管理员创建／重置及 CSV 导入后首次登录必须完成此步骤，改密成功后重新登录。普通账号没有公开注册入口；批量创建见 [COURSE_SOURCES.md](COURSE_SOURCES.md)。

## 4. 时间与业务规则

- 全部页面显示、日历计算和请求提交固定为 **UTC+0**，不跟随 Windows 时区、浏览器时区或英国夏令时变化。
- 普通预约允许今天及之后 6 个 UTC 日期，共 7 个使用日期；这不是从当前时刻起连续 168 小时。
- 开放时段为每天 09:00–21:00 UTC，起止按 15 分钟间隔，单次 15 分钟至 2 小时，且在同一天内。
- 当天剩余时段可以预约，例如当前 14:12，最早选择 14:15；已过时段不可选择。
- 超出普通日期窗口、停权期间或教师辅导时长例外需选择特批，并提供文字、HTTP/HTTPS 链接或附件中的至少一种证据。特批不能绕过角色、院系、资源状态、硬性时段、次数和冲突限制。
- 附件支持 PDF、PNG、JPEG，大小为 1 byte–2 MiB；后端仍校验内容签名。证据使用文本显示或下载，不内联执行。
- 取消只能在 UTC 使用日期之前执行，前一天 23:59:59 可取消，当天 00:00 起不可取消；不是提前 24 小时。当天尚未开始的预约只可修改理由，时间、资源、课程锁定，管理员同样受限。
- 签到保持开始前后各 15 分钟；签退须已签到，最早 `max(开始时间, 结束时间−30分钟)`，允许结束后补签退。
- 学生只看、只关联本人专业的有效课程，未分配专业时可不关联课程。课程用于说明预约背景，不产生课表占用。容量是资源说明，一次预约预订整间或整项资源。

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

`ApiClient` 只请求同源 `/api/` 地址，使用会话 cookie。登录前获取 CSRF，登录成功后更新轮换的 token；写操作携带 `X-CSRF-Token`。本次增加改密接口、专业字段及预约操作限制元数据，见 [API.md](API.md)。

业务写入携带 `Idempotency-Key`。同一页面中，网络故障或暂时服务失败后的原样重试保留原幂等键、请求载荷与版本号；双击中的同一请求共享在途操作。若仍无法确认结果，页面显示错误而不是宣告成功。待确认操作保存在当前页面内存中，刷新页面会丢失该客户端记录；此时应先查询预约或管理列表确认结果，再决定是否重新提交。

更新、取消、审批及签到签退使用读取到的 `version`。收到 `409 STALE_VERSION` 时，关闭表单、刷新列表、核对最新数据后重新操作，前端不会自动改用新版本强行覆盖。资源编辑只提交实际改变的字段，避免只改名称时因为重复提交类型／状态／院系而被后端的占用检查拒绝。

资源名称、原因、证据和审计内容通过文本节点插入页面，不将用户内容当作 HTML。普通用户的页面隐藏管理入口，但真正的访问控制仍由每个后端接口执行。

## 6. 完整代码交付与已有库升级

交付整个前后端代码目录；组员重新创建自己的 `.venv`，无需前端构建和 Git 操作。已有部署保留原数据库、密钥及证书，不用新空库替代，也不执行 `seed_demo`。

本次包含专业关联和账号安全字段的数据库迁移。停止 Web 和结算进程，在包含 `manage.py` 的目录执行 `migrate`、`load_course_catalogue --assign-demo-users`、`startup_check`，然后重启两个进程；完整可复制命令见 [UPDATE_2026-12.md](UPDATE_2026-12.md)。真实学生的专业由管理员在 `People` 配置。

访问首页并用原账号登录；浏览器仍显示旧页面时使用 Ctrl+F5 刷新。旧版仅复制前端文件、无需迁移的步骤不适用于本次更新。

## 7. 验证范围与现有边界

新增自动化检查覆盖首页与静态文件托管、HTML 与 API 的 CSP 区别、静态路径白名单、真实会话下的登录／预约／签到／签退／历史／退出，以及 API 客户端重试与版本行为。它们验证的是指定边界，不能代替真实浏览器的全部点击和视觉验收。

本次增加专业权限、账号改密、预约日期边界、签退窗口及日历状态测试；历史前端记录见 [FRONTEND_VALIDATION.md](FRONTEND_VALIDATION.md)，其中旧测试数量不代表当前总数。自动测试不等于官方 W3C 校验、屏幕阅读器或完整浏览器视觉验收；实际执行结果应以当前版本的测试输出为准。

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
