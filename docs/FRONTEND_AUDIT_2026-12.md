# 改密界面与前端标准检查（2026-12-05）

## 结论

已改为普通用户通过个人页的 Account security 卡片打开改密弹窗，首次登录强制改密使用独立的单列页面。密码规则、后端接口及业务数据规则保持一致。

已检查全部前端源文件并修正下列问题，但**不能断言全部页面已经完全符合 W3C 或 WCAG 2.2 AA**。静态审查与 DOM 单元测试不能代替运行后的 HTML/CSS 校验、真实浏览器键盘操作和辅助技术验收。

## 界面安排

| 场景 | 界面与操作 |
| --- | --- |
| 普通账号改密 | My account → Account security → Change password；约 540px 宽的原生 dialog，三个输入框纵向排列 |
| 首次登录必须改密 | 专用 Change password 页面，约 560px 阅读宽度，显示账号与专业；完成前仍由后端限制业务访问 |
| 输入不合法 | 字段旁说明原因，aria-invalid 标记错误，aria-describedby 关联说明；焦点移到对应字段 |
| 取消弹窗 | 关闭后清空密码，恢复到触发按钮；提交处理中暂时阻止重复提交及关闭 |
| 修改成功 | 清空输入并退出旧会话，重新登录 |

普通改密没有增加单独路由，避免只有三个字段的任务打断个人页浏览。强制改密不能靠关闭弹窗跳过，所以使用专用页面。

## 已发现并修复

| 项目 | 原问题 | 修改 |
| --- | --- | --- |
| 学号 pattern | 字符集合中的连字符未按 HTML 的 v 正则模式转义，浏览器可能忽略校验 | 修正转义，补充有效／无效输入与长度边界测试；后端校验保持有效 |
| 改密布局 | 横向大表单，字段顺序和空白不便阅读 | 安全入口卡片、紧凑弹窗／专用页面、单列字段 |
| 弹窗语义 | 标题仅通过 aria-label 提供，默认焦点可能落到关闭按钮 | 使用 aria-labelledby 指向可见标题，可选简短描述；优先聚焦可见输入框，跳过隐藏账号字段 |
| 错误反馈 | 错误只放在表单末尾 | 关联具体字段、明确错误状态、恢复按钮状态后聚焦错误字段 |
| 显示密码 | 登录页按钮缺少状态和控件关联 | 补充具体名称、aria-pressed、aria-controls；保留自动填充和粘贴 |
| 日历按钮名称 | 可见文字为 Reserved／In use／Your booking，名称却只有状态代码 | 可访问名称包含可见文字和日期、时间、状态；空闲时段包含 Book |
| 动态焦点 | 换页、选资源及切换周次后重绘会丢失焦点 | 页面标题接收焦点；资源及周次按钮重绘后恢复焦点 |
| 搜索筛选 | 部分控件只有占位文字或 ARIA 名称 | 资源与管理员筛选增加持续可见的标签；资源结果数增加状态通知 |
| 警告对比度 | #906c35 在 #fff6e4 上约 4.46:1，略低于普通文字 4.5:1 | 前景改为 #805c2c；同时加深提示卡片文字、日期标题及关闭按钮 |
| 窄屏导航 | 周导航固定最小宽度可能裁切按钮 | 允许导航换行、日期缩小；日历本身仍在独立区域横向滚动 |
| 触摸反馈 | 厂商扩展属性隐藏系统点击高亮 | 去除该覆盖，保留浏览器原生反馈 |

装饰性、带相邻文字且 aria-hidden 的图标不作为必要图形误报；禁用控件也不按普通可用文字的对比度要求判定。窄屏修正目前属于代码审查后的修改，未在真实浏览器中完成布局验收。

## 本轮实际验证

| 检查 | 结果与范围 |
| --- | --- |
| JavaScript 语法检查 | app.js、bookings.js、admin.js 通过 |
| 五个前端单元测试文件 | 44 项通过；含真实页面函数与简化 DOM 环境中的事件、标签、字段、会话、弹窗和焦点逻辑 |
| Django test_frontend + test_account_revision | 21 项通过；覆盖托管、接口、CSRF、改密和会话规则 |
| 源码人工审查 | index.html、core.js、app.js、bookings.js、admin.js、styles.css；检查语义标签、表单、表格、ARIA、动态交互及样式 |
| 真实 Edge 浏览器检查 | 启动阶段失败：Crashpad TransactNamedPipe 管道结束（0x6D）；没有运行页面 DOM、截图、Tab/Escape 或移动布局检查 |
| Nu HTML/CSS 校验 | 官方 vnu.jar 下载时 DNS 解析失败，未执行；没有向外部服务提交项目数据 |
| 屏幕阅读器、不同浏览器、缩放／移动布局 | 尚未实测 |

已有 HTML5 声明、英文 lang、UTF-8、可缩放 viewport、跳到正文链接、表格 caption/scope、文本转义、减少动画设置等实现均保留。未把这些实现等同于整体合规证明。

## 后续复查

项目根目录可复现本轮自动测试：

```powershell
node --test tests/frontend_core.test.mjs tests/frontend_semantics.test.mjs tests/frontend_calendar.test.mjs tests/frontend_accounts.test.mjs tests/frontend_dialog.test.mjs
.\.venv\Scripts\python.exe manage.py test tests.test_frontend tests.test_account_revision
```

额外提供 `tests/frontend_browser_audit.mjs`，需要 Node、Playwright 和浏览器开发环境；不影响应用正常运行。该脚本使用虚构账号和拦截的测试 API，不访问业务数据库或外网。成功运行时可检查页面、弹窗、键盘交互及窄屏，并导出 HTML 快照供 Nu Checker 校验；本次只有该脚本的语法检查通过。

```powershell
node tests/frontend_browser_audit.mjs
```

如 Playwright 安装在自定义位置，可用 PLAYWRIGHT_MODULE 指向其包目录；CAMPUS_BROWSER_EXECUTABLE 可指定浏览器，CAMPUS_AUDIT_OUTPUT 可指定测试输出目录。验收时应检查登录、学生各页、管理员各页、弹窗及错误状态，使用键盘完成打开、Tab／Shift+Tab、取消和返回操作，并补做屏幕阅读器与 320 CSS px／放大显示检查。

## 官方依据

- HTML pattern： https://html.spec.whatwg.org/multipage/input.html#the-pattern-attribute
- 原生 dialog： https://www.w3.org/WAI/WCAG22/Techniques/html/H102
- 模态弹窗模式： https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/
- 标签与说明： https://www.w3.org/WAI/WCAG22/Understanding/labels-or-instructions.html
- 名称包含标签： https://www.w3.org/WAI/WCAG22/Understanding/label-in-name.html
- 文字对比度： https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html
- Nu Checker 范围： https://validator.nu/about.html

这些资料用于指导实现和检查。Nu Checker 本身也不是合规认证机制，零错误不能代表完整 WCAG 验收通过。
