# 前端验证记录

最新的改密弹窗与全前端静态审查见 [本轮检查报告](FRONTEND_AUDIT_2026-12.md)。本轮 44 项前端单元测试、21 项 Django 前端／账号测试通过；Edge 启动及 Nu 工具下载受环境限制，未完成真实浏览器或官方校验。下文的 33 项前端与 187 项后端总数属于此前业务规则版本的验证记录。

本记录针对 CampusBooking V2 的前端与托管改动，验证日期为本次交付日期。界面为英文，业务时间固定 UTC。

## 已实际执行

| 检查 | 结果 |
| --- | --- |
| Django `manage.py check` | 通过 |
| `manage.py test tests.test_frontend` | 7 项通过 |
| `node --check`：app.js、core.js、admin.js、bookings.js | 通过 |
| 四个 `tests/frontend_*.test.mjs` 文件 | 33 项通过 |
| 完整 Django 测试集 | 187 项：181 通过，6 项 PostgreSQL 专用测试跳过，无失败 |
| `makemigrations --check --dry-run` | 无遗漏模型变更 |
| 已有演示数据库升级、`startup_check` | 通过；16 个原账号密码、40 个资源保留，7 个专业、21 门课程、7 个演示学生专业关联 |
| CSV 示例 `--dry-run` | 2 行通过；没有创建账号或凭证文件 |
| 静态 HTML 结构检查 | 英文语言声明、UTF-8、标题、可缩放视口、无重复 ID、无内联事件等窄范围检查通过 |

7 项 Django 测试覆盖首页与五个静态文件、正确 MIME 类型、静态文件白名单和路径越界、HTML/API 的 CSP 区别、HEAD/方法限制、真实会话下登录—预约—签到—签退—历史—退出，以及 CSRF 与普通用户管理接口限制。

33 项 JavaScript 测试覆盖网络失败和 503 重试保留幂等键与载荷、模糊失败后的原样重试、双击合并、CSRF 轮换、版本冲突不强行覆盖、登录/会话处理、旧会话响应隔离、请求地址限制、UTC 格式化、显式表单标签和唯一 ID、密码组合法结构、ARIA 布尔值、文本安全及入口元数据；新增当天日历状态与时钟刷新、强制改密流程、专业选择、课程多对多关联、当天仅改理由和签退开放时间等交互验证。

完整套件中的 6 项跳过需要 PostgreSQL。原有备份测试暴露的 Windows 路径与文件句柄问题已修复：SQLite 文件 URI 正确转义 `#` 和空格，连接明确关闭，Windows 使用不会覆盖已有目标的原子重命名发布备份。10 项备份专项测试通过。

新增后端测试验证跨专业课程访问及直接提交 ID 的拒绝、共享课程、未分配专业、账号专业与院系一致性、旧密码验证、8–32 字符边界、旧会话失效、CSV 原子回滚与重复账号、当天取消截止及签退前 30 分钟边界。升级前已备份演示数据库；升级后 SQLite 完整性检查和两条预约冲突触发器检查通过。

## W3C 与可访问性实现

- 使用 HTML5 文档、语义化 main/nav/header/footer、原生表单控件及原生 dialog；不使用废弃展示标签。
- 表单可见标签通过 `label for` 与唯一 `id` 关联；密码显示按钮与标签分离。
- 表格提供 caption、列标题 `scope="col"`，可滚动区域具有名称且可键盘聚焦。
- 图标按钮有可访问名称；装饰 SVG 使用 `aria-hidden="true"`；ARIA 布尔值使用明确字符串。
- 提供跳到正文链接，避免其与 hash 页面路由冲突；弹窗使用原生焦点约束，关闭后恢复焦点，错误提示使用 alert 并接收焦点。
- 状态同时提供文本和颜色。日历提供完整可访问名称、至少 24px 高的时段按钮、可滚动区域和独立大按钮表单入口。
- 加深正文与次要文字、状态文字和焦点轮廓；尊重系统减少动画偏好，保留缩放与响应式布局。
- CSS 与 JavaScript 分离，页面 CSP 不允许内联脚本、内联样式、eval 或跨站接口请求。

参考：[W3C 表单标签](https://www.w3.org/WAI/tutorials/forms/labels/)、[ARIA 模态弹窗模式](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/)、[WCAG 2.2](https://www.w3.org/TR/WCAG22/)。

## 尚未验证

本次完成了 Django 真实请求链和 JavaScript 自动化交互测试；未完成浏览器逐项点击、桌面/手机截图、真实屏幕阅读器、跨浏览器、实际 HTTPS 信任链，以及 W3C Nu/CSS 官方在线校验。

上述实现与自动测试是明确范围内的质量检查，不能表述为“完整通过 W3C/WCAG 认证”。交付后可在实际运行环境补做官方校验、键盘和屏幕阅读器检查，并修复发现的问题。

## 本机复现

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py test tests.test_frontend
node --test tests/frontend_core.test.mjs tests/frontend_semantics.test.mjs tests/frontend_calendar.test.mjs tests/frontend_accounts.test.mjs
.\.venv\Scripts\python.exe manage.py runhttps
```

Node 仅用于开发测试；用户运行前端不需要安装 Node。打开 `https://localhost:8443/`，使用现有账号。合并包不含数据库、密钥、证书或虚拟环境。运行及合并细节见 [FRONTEND.md](FRONTEND.md)。
