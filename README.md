# Database Helper 数据库工具

**当前版本：2.1.0**

轻量级多数据库桌面工具（Navicat 简化版），支持 Oracle / MySQL / SQL Server 的连接管理、
库表浏览、表数据查看编辑、备份还原、SQL 文件运行与转储、定时任务、导出 Excel / DBF 与 DBF 导入。

> 作者：[user-lwl](https://www.user-lwl.cn/)　|　Database Helper ©2026 by user-lwl

## 功能特性

### 界面与浏览
- **Navicat 式布局**: 工具栏 + 左侧连接树 + 右侧多标签工作区 + 底部消息面板
- **多连接管理**: 新建/编辑/删除/连接/断开，密码加密保存，支持连接测试；
  新建连接后不会自动发起连接，避免误连
- **库表树形浏览**: 连接 → 库/Schema → 表，展开时懒加载，支持关键字搜索过滤
- **Oracle 新建用户**: 工具栏「新建用户」或连接右键即可创建用户（即 Schema），
  默认/临时表空间取自数据库默认值可改，可同时授予 CONNECT / RESOURCE 并放开表空间配额
- **表数据标签页**: 分页浏览、单元格编辑提交、按主键定位更新，同一张表只开一个标签
- **SQL 查询编辑**: 多标签、语法高亮、关键字与表名补全；结果默认只读，单表查询可点
  「修改数据」锁定行后直接改单元格（类 PL/SQL 小锁），改完统一提交或回滚

### 备份与还原
- **格式随库固定**: Oracle 用 `.dmp`（本机有经典 exp 时优先 exp，文件直接落本机；
  否则用数据泵 expdp）、MySQL 用 mysqldump（`.sql`）、SQL Server 用原生备份（`.bak`）
- **统一文件命名，不会互相覆盖**:
  `库名或表名_YYYYMMDDHHMMSS[_注释].扩展名`，如 `nggk_20261127171300.dmp`、
  `nggk_20261127171300_结束备份.dmp`。时间戳在真正执行导出时生成，重复执行也不会覆盖旧文件
- **只选目录，不填文件名**: 备份、转储 SQL、导出表、定时任务统一选择输出文件夹，
  文件名按规则自动生成并在界面上实时预览；可选注释最长 40 字符，非法字符自动转下划线
- **范围可选**: 整库备份或指定表备份
- **SQL 文件独立入口**: 工具栏单独的「运行 SQL 文件」「转储 SQL 文件」，与备份/还原分开；
  库层与表层右键同样可用。转储日志逐表记录，40 张表就是 40 条，不再抽样显示
- **还原自动识别**: Oracle `.dmp` 按文件头自动选用 imp（经典 exp 文件）或 impdp（数据泵文件）；
  MySQL 走 `.sql` 脚本，SQL Server 走 `.bak` 原生还原
- **远程 Oracle 支持**: 数据泵 dump 可通过 SSH/SFTP 自动上传/取回，连接对话框的
  「高级选项：SSH/SFTP 远程传输」可折叠配置，无需手工搬运文件
- **实时日志与进度**: 执行过程输出滚动日志，进度条随表/语句推进；已完成/执行中/执行失败状态明确
- **可取消**: 备份与还原均支持中途取消（脚本按标志位，数据泵直接终止进程）
- **Oracle 11g 兼容**: 经典 exp / imp 统一追加 `statistics=none`，
  避免跨版本导出统计信息时触发 `ORA-00904` / `ORA-01467`

### 导出、导入与任务
- **导出 Excel / DBF**: 选完格式后进入同一个配置对话框，可同时设置输出目录、文件名注释，
  DBF 还可调整字段名/类型/长度；空表同样可导出（只写表头），便于先拿模板
- **导入 DBF**: 选择 DBF 文件后可配置目标字段与类型，自动建表并分批写入数据库
- **定时任务**: 一次性 / 每天 / 每周 / 每月，每种计划可配置多个时间点；
  任务状态每 3 秒自动刷新，显示已完成、执行中、执行失败；支持暂停、恢复、立即执行
- **操作日志**: 按类型、日期过滤并可导出
- **全局消息面板**: 连接、加载、备份等操作结果实时显示

## 系统要求

- Windows 7/8/10/11
- Python 3.9+（源码运行，已在 Python 3.14 验证）
- 使用 exp/imp/expdp/impdp 备份还原时需 Oracle 客户端（11.2 及以上，命令在 PATH 中）
- 远程 Oracle 数据泵备份/还原需要目标服务器的 SSH/SFTP 账号
- 网络可访问目标数据库

> Oracle 连接优先使用 python-oracledb 的 thin 模式直连（`主机:端口/服务名`），
> **不需要配置 tnsnames.ora / ORACLE_HOME**，也不需要 TNS 别名。
> 若目标库是 11g 及更早版本（thin 不支持），程序会自动切到 thick 模式，
> 并从 PATH / ORACLE_HOME / 注册表中自动查找本机 Oracle 客户端（需 11.2 及以上）。
> 当前固定 `oracledb==3.4.2`：既支持 thin，也支持 11.2+ 客户端，避免 4.x 强制 19c 客户端。

## 安装步骤

### 1. 克隆或下载项目

```bash
git clone <repository-url>
cd database-helper
```

### 2. 安装依赖

```bash
pip install -r requirements.txt
```

### 3. 配置 Oracle 客户端

确保 Oracle 客户端工具已安装并配置正确：
- 将 Oracle 客户端的 bin 目录添加到系统 PATH 环境变量
- 确保 exp、imp、expdp、impdp 命令可用

### 4. 运行应用程序

```bash
python main.py
```

## 使用说明

### 数据库连接

1. 点击工具栏「新建连接」
2. 选择数据库类型（Oracle / MySQL / SQL Server），填写主机、端口、SID 或数据库名、用户名、密码
3. 点击「测试连接」验证，通过后确定保存
4. 在左侧树中双击连接建立连接，连接成功后节点前显示绿色 ●；右键可断开、编辑、删除
5. 远程 Oracle 需要搬运 dump 时，展开「高级选项：SSH/SFTP 远程传输」填写 SSH 账号；
   已有 SSH 配置的连接打开时会自动展开该项

### 浏览与查看表数据

1. 展开连接加载库/Schema，再展开库加载表（都有后台加载，不卡界面）
2. 双击表在右侧打开数据标签页，可翻页、调整每页行数
3. 有主键的表支持直接编辑单元格，点「提交更改」按主键写回数据库
4. 树上方搜索框可按连接名/库名/表名过滤

### 导出表

1. 在左侧选中表，点击工具栏「导出表」，或右键表选择「导出表...」
2. 选择 Excel (*.xlsx) 或 DBF (*.dbf)
3. 在随后打开的配置对话框中选择输出目录，界面会实时预览最终文件名；
   需要时勾选「文件名后追加注释」并填写注释
4. DBF 可在同一窗口调整字段名、类型、长度与小数位；Excel 直接确定即可
5. 点「确定」后开始后台导出，文件名形如 `T_DEPT_20261127200314.xlsx`

### 导入表（DBF）

1. 选中目标库/Schema，点击工具栏「导入表」
2. 选择 DBF 文件，确认目标表名与字段配置
3. 确定后自动建表并分批写入数据

### 备份操作

1. 选中连接或库，点击工具栏「备份」（右键菜单可按库/表备份）
2. 选择库/Schema、备份范围（整库或指定表）、备份方式
   （Oracle：经典 exp 或数据泵 expdp；MySQL：mysqldump；SQL Server：原生备份）
3. 选择输出目录，可勾选追加注释；界面会预览最终文件名
4. 点击「开始备份」，执行中可点「取消执行」

### 转储 SQL 文件

1. 选中连接或库，点击工具栏「转储 SQL 文件」
2. 选择库/Schema 与输出目录，可追加注释
3. 点击「开始转储」，日志会逐表显示 `备份表 T_XXX (n/总数)`
4. 生成的 `.sql` 包含每张表的 DROP / CREATE 与 INSERT，可直接用「运行 SQL 文件」还原

### 还原操作

1. 选中连接，点击工具栏「还原」
2. 选择备份文件（Oracle `.dmp` / MySQL `.sql` / SQL Server `.bak`）
3. Oracle 会按文件头自动选择 imp 或 impdp；需要时设置目标用户、表存在时的处理动作
4. 点击「开始还原」，执行中可取消

### 运行 SQL 文件

1. 选中连接或库，点击工具栏「运行 SQL 文件」
2. 选择 `.sql` 文件与目标库，选择「覆盖还原」或「追加数据」
3. 点击「开始执行」，日志按脚本语句实时输出

### 定时任务

1. 点击工具栏「定时任务」，在任务页点「新建任务」
2. 配置库/Schema、备份范围、备份方式、输出目录与可选注释
3. 配置执行计划：一次性（指定时间）/ 每天 / 每周 / 每月，除一次性外均可添加多个时间点
4. 保存后任务立即注册到调度器，可暂停、恢复或立即执行；
   任务列表每 3 秒自动刷新状态（已完成 / 执行中 / 执行失败）
5. 程序启动时会自动恢复已启用的任务（需程序保持运行）

### 日志查看

1. 点击工具栏「操作日志」打开日志页
2. 可按类型、日期过滤，支持关键字搜索与导出

## 配置文件

程序运行时的文件都在 exe（源码运行时为项目根目录）同目录：

- `config.json`: 连接信息、任务设置、导出目录等
- `.key`: 密码加密密钥，与 `config.json` 配套，丢失后需重新输入密码
- `log/`: 操作日志，以及 `--selftest` / `--dbtest` 生成的 `selftest.txt`、`dbtest.txt`
- `crash.log`: 程序异常退出时的完整堆栈（位于 exe 同目录）

> 重新打包不会删除上述文件，也不会删除输出到该目录的备份文件。

## 测试

仓库包含多套自动化测试，可直接运行：

```bash
# 全流程端到端测试（真实数据库，需先配置连接）
python tests/test_full_flow.py

# 界面与入口回归
python tests/ui_regression.py
python tests/_test_sql_file_entry.py
python tests/_test_dump_ui.py
python tests/test_remote_ui.py

# 远程传输、Oracle 自适应与数据泵
python tests/test_remote_transfer.py
python tests/test_remote_backup_restore.py
python tests/test_sftp_loopback.py
python tests/test_oracle_adaptive.py
python tests/test_dump_support.py
```

`tests/test_full_flow.py` 会在真实库上依次验证：主窗口启动、连接与元数据、表数据浏览、
转储 SQL（逐表日志与脚本内容）、导出 XLSX / DBF、DBF 回导、exp 备份、imp 还原、
运行 SQL 文件、定时任务执行，并在结束后删除临时用户与文件。
连接信息优先读取 `dist/config.json`，其次项目根目录 `config.json`；没有可用连接时自动跳过真实库部分。

## 打包为可执行文件

```bash
python build.py            # 仅构建 exe（PyInstaller 参数都在这里）
python package.py          # 一键构建，清理 build/ 与旧 exe，保留用户数据
```

打包完成后可执行文件位于 `dist/DatabaseHelper.exe`（单文件，约 68.6 MB）。
打包脚本只清理构建产物（`build/` 与旧 exe），**不会删除** `dist` 下已有的
`config.json`、`.key`、`log/` 及备份文件，可直接覆盖升级。

打包产物自检（校验驱动与界面模块是否齐全，结果写入 exe 同目录的 `log/selftest.txt`）：

```bash
dist\DatabaseHelper.exe --selftest
```

> 注意: `build.py` 是唯一的打包入口，已包含 PyQt5、oracledb、pymysql、pyodbc、
> openpyxl、dbf、cryptography、APScheduler、paramiko 等依赖的收集配置，请勿使用其它旧脚本打包。

## 故障排除

### 连接问题

- 确保 Oracle 客户端已正确安装
- 检查网络连接和防火墙设置
- 验证连接信息（主机、端口、SID、用户名、密码）
- 11g 等旧版本需要本机 Oracle 客户端，程序会自动切换 thick 模式

### 备份/还原失败

- 确保 exp / imp / expdp / impdp 命令可用
- 检查文件系统权限与磁盘空间
- 数据泵方式下确认目录对象可用（程序会自动创建临时目录对象）
- 远程库确认 SSH/SFTP 账号与服务器目录权限
- 刚执行过 DROP/CREATE 等表结构变更后立即 exp，Oracle 11g 可能报
  `ORA-01466 无法读取数据 - 表定义已更改`，稍等几秒重试即可
- 查看日志获取详细错误信息

### 定时任务不执行

- 检查任务是否启用
- 验证计划表达式是否正确
- 确保应用程序在运行（关闭程序后任务不会执行）

## 安全建议

- 不要在公共网络中传输明文密码
- 定期更新密码
- 限制配置文件的访问权限（`config.json` 与 `.key` 需一同保管）
- 定期备份重要数据

## 技术支持

- 作者：user-lwl
- 个人主页：<https://www.user-lwl.cn/>
- 问题与建议欢迎通过主页联系方式反馈

## 许可证

本项目采用 [MIT 许可证](LICENSE)。

## 连接诊断

连不上数据库时，可用命令行诊断（结果同时写入 exe 同目录的 `log/dbtest.txt`）：

```bash
dist\DatabaseHelper.exe --dbtest 127.0.0.1:1521/nggk system 你的密码 [Schema]
```

会输出：连接耗时与模式（thin/thick）、Schema 数量、指定 Schema 的表数量、首张表的列数与行数。

## 更新日志

### 版本 2.1.0（2026-11-27）
- 新增统一导出命名规则：`库名或表名_时间戳[_注释].扩展名`，备份、转储 SQL、导出表、
  定时任务四个入口统一为「只选目录」，文件名执行时生成，重复导出不再互相覆盖
- 导出表流程合并：选完 XLSX / DBF 后在同一对话框配置输出目录、注释与 DBF 字段，
  不再先弹保存框；空表也可导出表头
- 转储 / 备份 SQL 日志改为逐表记录（原来每 10 张表才记一条），表内行数进度不再刷屏
- 修复弹窗定位：父控件为标签页等内容控件时，导出对话框不再偏到屏幕左上角
- 修复定时任务对话框「输出目录 / 文件名」行与其它表单行左边缘错位
- 定时任务状态自动刷新（3 秒），执行结果回写并显示已完成 / 执行中 / 执行失败
- 新增折叠式「高级选项：SSH/SFTP 远程传输」，已有 SSH 配置时自动展开；
  远程 Oracle 数据泵 dump 支持自动上传 / 取回
- 修复 SFTP 建目录对 Windows 盘符路径（如 `C:/backup`）的兼容
- Oracle 跨版本兼容：经典 exp / imp 统一追加 `statistics=none`，
  避免跨版本导出统计信息时触发 `ORA-00904` / `ORA-01467`
- 新建连接后不再自动连接
- 打包脚本改为只清理构建产物，保留 `dist` 下的配置、密钥、日志与备份文件
- 新增全流程端到端测试 `tests/test_full_flow.py` 及多套回归测试

### 版本 2.0.2
- 修复打包后 Oracle thin 模式报 `DPY-3016 ... cannot import name 'x509'`（cryptography 的 Rust 绑定未完整打包）
- 驱动固定为 `oracledb==3.4.2`：4.x 的 thick 模式要求客户端 19.1+，连 11g 会报 `DPI-1050`
- 11g 及更早版本自动切换 thick 模式，并自动查找本机 Oracle 客户端库目录
- 新增 `--dbtest` 命令行连通性诊断，可输出 Schema/表/列/行数等实测结果
- 实测通过：Oracle 11.2.0.1（thick 模式），35 个 Schema、153 张表读取正常

### 版本 2.0.1
- 修复 Oracle 连接报 `connect() takes from 0 to 1 positional arguments but 3 were given`
  （oracledb 2.x/4.x 起 connect 只接受一个位置参数，改用关键字传参）
- Oracle 连接改为 thin 模式直连，不再依赖本地客户端的 tnsnames.ora / ORACLE_HOME
- 服务名连接失败时自动改用 SID 描述符重试，并给出中文排查建议

### 版本 2.0.0
- 主界面重构为 Navicat 式布局（工具栏 + 连接树 + 多标签工作区 + 消息面板）
- 支持 Oracle / MySQL / SQL Server 三种数据库
- 表数据分页浏览与按主键编辑提交
- 表导出 Excel / DBF
- 备份/还原对话框支持取消执行
- 定时任务功能打通（配置持久化、计划解析、状态回显、启动恢复）
- 新增操作日志页与连接树搜索
- 统一打包脚本并新增 `--selftest` 打包自检

### 版本 1.0.0
- 初始版本发布
- 支持完整备份和还原
- 支持选择性备份和还原
- 支持定时任务
- 支持日志查看和导出

---

<p align="center">Database Helper v2.1.0 ©2026 by <a href="https://www.user-lwl.cn/">user-lwl</a></p>
