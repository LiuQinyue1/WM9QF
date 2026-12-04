# 示例专业、课程来源与学生导入

本次按用户确认的范围，为七个院系各选一个示例专业，每个专业加入三门课程。它们用于预约关联与权限演示，**不代表整个学院、完整培养方案或学生的实际选课记录**。课程与专业采用多对多关系；权限依赖明确的专业关联，不通过课程代码前缀猜测。

## 官方来源

以下模块页面均使用华威大学 **2026/27** 年度版本。表中的专业代码是本系统自定义标识；课程代码保留已有的 `WM9QE` 等基础代码，官方链接中的 `-15` / `-30` 是学分后缀。

| 院系 / 系统专业代码 | 示例专业 | 课程与官方模块页 | 在所选专业中的位置 |
| --- | --- | --- | --- |
| CS / `CS-BSC` | Computer Science BSc | [CS118 · Programming for Computer Scientists](https://courses.warwick.ac.uk/modules/2026/CS118-15) | Year 1 core |
| CS / `CS-BSC` | 同上 | [CS126 · Design of Information Structures](https://courses.warwick.ac.uk/modules/2026/CS126-15) | Year 1 core |
| CS / `CS-BSC` | 同上 | [CS130 · Discrete Mathematics for Computer Scientists](https://courses.warwick.ac.uk/modules/2026/CS130-15) | Year 1 core |
| ENG / `ENG-BENG` | Mechanical Engineering BEng | [ES190 · Dynamics and Thermodynamics](https://courses.warwick.ac.uk/modules/2026/ES190-15) | Year 1 core |
| ENG / `ENG-BENG` | 同上 | [ES191 · Electrical and Electronic Circuits](https://courses.warwick.ac.uk/modules/2026/ES191-15) | Year 1 core |
| ENG / `ENG-BENG` | 同上 | [ES192 · Engineering Design](https://courses.warwick.ac.uk/modules/2026/ES192-15) | Year 1 core |
| MATH / `MATH-BSC` | Mathematics BSc | [MA132 · Foundations](https://courses.warwick.ac.uk/modules/2026/MA132-10) | Year 1 core |
| MATH / `MATH-BSC` | 同上 | [MA141 · Analysis 1](https://courses.warwick.ac.uk/modules/2026/MA141-10) | Year 1 core |
| MATH / `MATH-BSC` | 同上 | [MA151 · Algebra 1](https://courses.warwick.ac.uk/modules/2026/MA151-10) | Year 1 core |
| CHEM / `CHEM-BSC` | Chemistry BSc | [CH164 · Atoms and Molecules](https://courses.warwick.ac.uk/modules/2026/CH164-15) | Year 1 core |
| CHEM / `CHEM-BSC` | 同上 | [CH165 · Chemical Change](https://courses.warwick.ac.uk/modules/2026/CH165-15) | Year 1 core |
| CHEM / `CHEM-BSC` | 同上 | [CH167 · Carbon and the Chemistry of Life](https://courses.warwick.ac.uk/modules/2026/CH167-15) | Year 1 core |
| PHYS / `PHYS-BSC` | Physics BSc | [PX152 · Physics Laboratory](https://courses.warwick.ac.uk/modules/2026/PX152-30) | Year 1 core |
| PHYS / `PHYS-BSC` | 同上 | [PX155 · Classical Mechanics & Special Relativity](https://courses.warwick.ac.uk/modules/2026/PX155-10) | Year 1 core |
| PHYS / `PHYS-BSC` | 同上 | [PX157 · Electricity and Magnetism](https://courses.warwick.ac.uk/modules/2026/PX157-10) | Year 1 core |
| WMG / `WMG-AAI-MSC` | Applied Artificial Intelligence MSc | [WM9QE · Applied Statistics for Artificial Intelligence](https://courses.warwick.ac.uk/modules/2026/WM9QE-15) | Core |
| WMG / `WMG-AAI-MSC` | 同上 | [WM9QF · Programming for Artificial Intelligence](https://courses.warwick.ac.uk/modules/2026/WM9QF-15) | Core |
| WMG / `WMG-AAI-MSC` | 同上 | [WM9QG · Fundamentals of Artificial Intelligence and Data Mining](https://courses.warwick.ac.uk/modules/2026/WM9QG-15) | Core |
| BUSINESS / `BUSINESS-BSC` | Management BSc | [IB148 · Principles of Marketing](https://courses.warwick.ac.uk/modules/2026/IB148-15) | Year 1 core |
| BUSINESS / `BUSINESS-BSC` | 同上 | [IB147 · Management of Global Risks](https://courses.warwick.ac.uk/modules/2026/IB147-15) | Year 1 optional |
| BUSINESS / `BUSINESS-BSC` | 同上 | [IB233 · Financial Reporting 1](https://courses.warwick.ac.uk/modules/2026/IB233-15) | Year 2 optional |

专业关系同时参考：

- [CS 2026/27 一年级课程表](https://warwick.ac.uk/fac/sci/dcs/teaching/courses/common1-2627/)。
- [Mechanical Engineering 专业介绍](https://warwick.ac.uk/fac/sci/eng/undergraduate/mechanical_engineering/)。
- [Mathematics G100 一年级课程要求](https://warwick.ac.uk/fac/sci/maths/currentstudents/ughandbook/course-specifications/g100-year-1/)。
- [Applied Artificial Intelligence MSc 专业介绍](https://warwick.ac.uk/fac/sci/wmg/study/masters-degrees/applied-artificial-intelligence/)。页面目前面向后续入学年度，此处仍固定使用上述 2026/27 模块版本。
- CHEM、PHYS、BUSINESS 的对应专业与必修/选修状态可在模块页的 **Courses** 部分核对。BUSINESS 使用 2026/27 的 **Management BSc (N20B)**；不要把后来页面中的 Business & Management 名称直接当成本年度名称。

这些选修模块只是本示例专业可关联的模块，不表示每名该专业学生都实际选修过它。后续若要求精确到个人选课，还需要增加学生选课记录层。

## 更新已有数据库

在项目根目录，使用已安装项目依赖的 Python 环境执行：

```powershell
python manage.py migrate
python manage.py load_course_catalogue --assign-demo-users
```

加载器可重复执行：增加缺失目录、补充模块来源、建立专业关系，保留已有名称、启用状态、账号密码及预约。若已有同代码专业属于其他院系，整次加载回滚并报错。

`--assign-demo-users` 只给 `student-cs`、`student-eng`、`student-math`、`student-chem`、`student-phys`、`student-wmg`、`student-business` 中**专业为空、院系匹配、邮箱仍为同名 `@campus.demo`** 的学生账号分配示例专业。不会按整个学院批量猜测真实学生专业。其他学生需管理员在账号管理页指定专业，或在创建时导入明确的专业代码。去掉该参数可只加载课程目录。

全新、空白的开发数据库可继续用 `python manage.py seed_demo`；它现在一并生成七个专业和 21 门示例课程。已有数据时不能再次运行 `seed_demo`。

## 批量创建学生

普通学生没有公开自助注册入口；管理员可在管理界面逐个创建，或由有服务器命令行权限的维护人员导入 CSV。

1. 复制并编辑 `scripts/students.example.csv`。保存为 UTF-8 CSV，一行一个学生。五个必填列：`school_id,user_name,email_address,department_code,programme_code`；可选列：`card_id`。学号可用 `u5839963` 这类字符串，账号和邮箱统一规范为小写；不要在 CSV 中放密码。
2. 在项目根目录先检查文件：

   ```powershell
   python manage.py import_students scripts/students.example.csv --dry-run
   ```

3. 检查成功后执行实际导入，输出文件名必须尚不存在。这里的 `data` 目录由项目运行环境创建：

   ```powershell
   python manage.py import_students scripts/students.example.csv --credentials-output data/student-credentials-20261204.csv
   ```

导入只创建新学生，不覆盖现有账号；院系、专业、用户名、邮箱、卡标识或任意一行校验失败时不导入整批。已有邮箱通过数据库盲索引识别，不能用大小写绕过重复检查。未提供卡号时生成 `CARD-<school_id>`，仅供当前模拟刷卡流程；上线真实门禁时应提供实际卡标识。

每个学生会获得不同的随机临时密码，长度 24 字符，仅写入指定凭证 CSV；不会打印到终端或审计日志。文件使用独占创建，POSIX 权限为 `0600`；Windows 在写入密码前移除继承权限并仅授权当前用户，权限设置失败即取消导入。凭证文件应留在受控目录，按学生分别交付，交付后按学校流程保管或清理，不能加入代码仓库。学生首次登录必须修改密码。

`--dry-run` 不生成密码、不写账号、不生成凭证文件。单次限制为 10,000 行 / 10 MiB；`--batch-size 200` 可调整内部处理分组（范围 1–1,000），整份文件仍处于一个数据库事务内。正常异常会回滚账号并删除本次新建的凭证文件；进程被强制终止或断电时，应先核对数据库和遗留凭证文件，再决定是否重试。
