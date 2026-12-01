# CampusBooking API 接口契约

界面使用英文，代码注释和项目文档使用中文。后端使用 Python 3.11+、Django 5.2 和 SQLite；现有前端继续使用无框架 ES modules。本次仅迁移后端，不进行托管部署。

## 共同约定

- JSON 外层格式：成功为 `{"data": ...}`，失败为 `{"error":{"code":"...","message":"..."}}`。
- JSON 键使用 snake_case 与数据库字段名。所有 `*_at` 时间戳都是整数 UTC 秒，校园显示时区为 Europe/London。
- 认证 Cookie 为 `campus_session`，使用 HttpOnly、SameSite=Strict、Path=/；Django 数据库会话保存登录状态，8 小时到期；保留会话库和密钥时重启仍有效。已认证的 POST/PATCH/DELETE 需要 X-CSRF-Token，由 Django CSRF 中间件校验；请求带有 Origin 时校验来源。登录接口保留原前端无需预取 CSRF 的行为，但必须使用 JSON，并经过严格来源／Fetch-Metadata 校验。保持同源，不开放宽松 CORS。
- 当前用户／公开用户字段：user_id, school_id, user_name, email_address, role_id, role_code, programme_id, programme_name, is_admin（boolean）, is_active（boolean）, managed_department_ids（list）。不暴露 password_hash。
- 状态颜色：`reserved` 蓝色、`occupied` 绿色、`available` 白色、`unavailable` 灰色。个人预约事件按状态着色：BOOKED 为 reserved，CHECKED_IN 为 occupied，签到后立即变绿，不等待预约开始；课程事件按时间判断，正在进行的课程为 occupied，未来课程占用为 unavailable。其他人的个人详情需要遮蔽。
- HTTP 状态：验证失败 422，未认证 401，无权限 403，不存在 404，时间重叠／非法状态转换／引用冲突 409。

## HTTP 路由

| Method/path | Request | data response |
|---|---|---|
| GET /api/health | none | status, demo_mode |
| GET /api/public-config | none | demo_mode, demo_accounts (only synthetic demo credentials when demo mode enabled) |
| POST /api/auth/login | identifier,password | user,csrf_token |
| GET /api/auth/me | cookie | user,csrf_token |
| POST /api/auth/logout | cookie+CSRF | logged_out:true |
| GET /api/catalog | auth | roles,programmes,departments,resource_types,courses,settings |
| GET /api/resources | type_code,q,department_id,available_start,available_end (optional query) | array of resources |
| POST /api/resources | resource_code,resource_name,resource_type_id,resource_department_id,parent_resource_id?,location?,resource_status? | resource |
| PATCH /api/resources/{id} | resource_name,location,resource_status,resource_department_id | resource |
| DELETE /api/resources/{id} | none | deleted:true |
| GET /api/calendar | resource_id,start_at,end_at | resource,events,settings |
| GET /api/bookings | history=0/1,scope=mine/all,q? | array of bookings |
| POST /api/bookings | resource_id,start_at,end_at,booking_reason,course_id? | booking |
| PATCH /api/bookings/{id} | resource_id,start_at,end_at,booking_reason,course_id | booking |
| DELETE /api/bookings/{id} | none | deleted:true |
| POST /api/bookings/{id}/check-in | none | booking |
| POST /api/bookings/{id}/check-out | none | booking |
| POST /api/bookings/{id}/cancel | none | booking |
| GET /api/analytics | start_at,end_at | summary,by_resource,by_day,by_hour,by_programme,period |
| GET /api/users | auth admin | array of users |
| POST /api/users | school_id,user_name,email_address,password,role_id,programme_id,is_admin?,managed_department_ids? | public user |
| PATCH /api/users/{id} | user_name,email_address,password?,role_id,programme_id,is_admin,is_active,managed_department_ids? | public user |
| DELETE /api/users/{id} | none | deleted:true |
| GET /api/course-sessions | resource_id?,start_at?,end_at? | array of allocations |
| POST /api/course-sessions | course_id,resource_id,start_at,end_at | allocation |
| PATCH /api/course-sessions/{id} | course_id,resource_id,start_at,end_at,session_status | allocation |
| DELETE /api/course-sessions/{id} | none | deleted:true |

资源包含字段：resource_id,resource_code,resource_name,type_code,type_name,resource_type_id,resource_department_id,resource_department_name,parent_resource_id,location,resource_status,booking_hint,can_manage。

预约包含数据库预约字段（不含哈希）、resource_name,resource_code,type_code,user_name,course_name，以及服务端策略检查后返回的 `actions` 数组（`edit`,`cancel`,`delete`,`check-in`,`check-out`）。

日历事件字段：id（`booking-123`/`course-123`）,kind（`booking`/`course`）,resource_id,resource_name,title,start_at,end_at,status,colour,booking_id（遮蔽时为 null）,owned,editable。本人或管理员获准查看的预约额外包含完整记录 `booking`。普通查看者只看到 `Reserved`，不包含另一用户的姓名、原因、user_id 或可操作 booking_id。选择房间时包含其固定桌位预约；选择桌位时包含父房间占用，不包含兄弟桌位。

CHECKED_IN 预约在签退前保持绿色，但事件块 start_at/end_at 与新建／改期冲突检查仍使用原预约区间，不自动延长，后续时段预约仍可能创建。实际 check-in 在同一 BEGIN IMMEDIATE 事务中额外检查当前占用：同一资源或直接父子资源存在其他 CHECKED_IN（包括超时未签退）、当前时段的其他 BOOKED 或当前 SCHEDULED 课程时，返回 HTTP 409 RESOURCE_IN_USE，actions 暂时不含 check-in；兄弟桌位不互斥。当前没有实际占用传感器，也不自动签退或处置现场超时使用。

分析字段：summary 为 total_bookings,cancelled,no_shows,completed,actual_hours；by_resource 每行为 resource_id,resource_name,type_code,booking_count,actual_hours；by_day 为 date,count；by_hour 为 hour,booked_hours；by_programme 为 programme_name,count。预约次数按开始时间是否处于查询期间统计；每小时已订时长将有效／完成预约分摊到覆盖的校园小时，并裁剪到查询期间。不要把次数称为利用率。

## 后端集成接口（名称固定）

`campus_booking.errors.AppError(status,code,message)` 暴露 status/code/message。

`campus_booking.database.Database(path,schema_path=None)` 提供 initialize()、connection() 上下文管理器，以及使用 BEGIN IMMEDIATE 的 transaction() 上下文管理器。

`campus_booking.services.CampusService(db,clock=None,policy=None)` 门面方法：

get_user(user_id), get_credentials(identifier), catalog(actor), resources(actor,params), create_resource(actor,data), update_resource(actor,id,data), delete_resource(actor,id), bookings(actor,params), create_booking(actor,data), update_booking(actor,id,data), delete_booking(actor,id), booking_action(actor,id,action), calendar(actor,params), analytics(actor,params), users(actor,params), create_user(actor,data), update_user(actor,id,data), delete_user(actor,id), course_sessions(actor,params), create_course_session(actor,data), update_course_session(actor,id,data), delete_course_session(actor,id), refresh_no_shows()。返回普通 dict/list。用户创建／更新从 HTTP 适配层接收内部生成的 password_hash，不接收原始密码；HTTP 层拒绝客户端自传哈希。get_credentials 仅限内部使用。

门面组合较小的领域服务／仓储，避免把所有业务逻辑放入一个巨大类。`Policy` 设置可以位于 policy.py。OOP 资源子类为 StudyRoom, ComputerLab, ComputerSeat, SpecialistEquipment, AcademicSupportSession, GroupWorkSpace；通过有实际意义的标签／能力／提示表达差异，并共享时间安排逻辑。

原型默认策略：15 分钟预约边界；新建／改期预约必须在未来；签到在开始前 15 分钟开放，在 min(start+15min,end) 关闭，右侧边界不含。测试注入时钟。请求处理及独立的 `manage.py sweep_no_shows --watch --interval 30` 命令将逾期 BOOKED 改为 NO_SHOW。Europe/London 自然月内第 4 次未到场，从该次截止时刻起冻结一个日历月的新增／改期操作，月末日期不足时取月末；小型应用扩展表持久保存冻结。既有签退／取消仍允许。这些默认值可配置，并明确属于待利益相关者确认的假设。

资源／课程写操作仅允许管理员或被授权部门管理人员，并同时检查当前与拟变更部门。全部历史／用户管理仅限管理员；预约修改限本人或管理员。保护自身停用／删除和最后一名有效管理员。密码优先使用可选 argon2-cffi，缺少依赖时明确记录标准库 scrypt 后备方案。不得向非空用户数据库自动插入演示数据。

## Django 入口与测试

`config.urls` 分派至 `booking_api.urls`；`booking_api.views` 使用 Django `HttpRequest` 与 `JsonResponse` 调用原有服务。`config.wsgi.application` 和 `config.asgi.application` 是框架入口，`manage.py runserver` 用于本地运行。

`booking_api.runtime.CampusRuntime(database_path, demo=False, clock=None, policy=None)` 组合独立业务库、可注入时钟和服务；`override_runtime(runtime)` 为测试注入临时库。HTTP 测试使用 Django 测试客户端并启用 CSRF 检查，命令为 `python manage.py test tests`。

业务库和 Django 会话库分开。仅当 demo=True 且业务库为空或已安全标记为演示库时使用虚构数据；显式 `run.py --database` 关闭演示模式。Django 依赖安装和环境配置见根目录 README。
