# Oracle Helper 项目结构说明

## 项目概述

Oracle Helper 是一个功能完善的Oracle数据库备份与还原桌面应用程序，使用Python和PyQt5开发，支持Windows平台。

## 项目结构

```
oracle-helper/
├── main.py                      # 应用程序入口
├── config.py                    # 配置文件路径管理
├── requirements.txt             # Python依赖包列表
├── config.json                  # 应用程序配置文件（自动生成）
├── README.md                    # 项目说明文档
├── .gitignore                   # Git忽略文件配置
├── install.bat                  # Windows安装脚本
├── run.bat                      # Windows运行脚本
├── build.py                     # 简单打包脚本
├── package.py                   # 完整打包脚本
├── OracleHelper.spec            # PyInstaller配置文件
│
├── core/                        # 核心功能模块
│   ├── __init__.py
│   ├── oracle_manager.py        # Oracle数据库连接管理
│   ├── command_executor.py      # 命令行执行器
│   ├── backup_manager.py        # 备份管理
│   └── restore_manager.py       # 还原管理
│
├── ui/                          # 用户界面模块
│   ├── __init__.py
│   ├── main_window.py           # 主窗口
│   ├── styles.py                # 全局QSS样式(现代卡片式主题)
│   ├── widgets.py               # 公共控件(卡片/分隔线/标题)
│   ├── msgbox.py                # 统一消息框(模态/居中父窗口)
│   ├── dialog_base.py           # 对话框基类(StyledDialog)
│   ├── connection_dialog.py     # 连接配置对话框
│   ├── table_selector.py        # 表选择器
│   ├── backup_tab.py            # 备份标签页
│   ├── restore_tab.py           # 还原标签页
│   ├── task_tab.py              # 定时任务标签页
│   ├── log_tab.py               # 日志标签页
│   └── task_dialog.py           # 任务配置对话框
│
├── utils/                       # 工具模块
│   ├── __init__.py
│   ├── logger.py                # 日志工具
│   ├── config_manager.py        # 配置管理器
│   └── scheduler.py             # 定时任务调度器
│
├── resources/                   # 资源文件目录
│   └── README.md                # 资源文件说明
│
└── log/                         # 日志文件目录（自动生成）
```

## 核心模块说明

### 1. 数据库连接管理 (oracle_manager.py)

**功能：**
- Oracle数据库连接管理
- 连接测试功能
- 获取表列表和表信息
- 获取模式列表
- 执行SQL查询

**主要类：**
- `OracleManager`: 数据库连接管理类

### 2. 命令执行器 (command_executor.py)

**功能：**
- 执行Oracle命令行工具（expdp/impdp, exp/imp）
- 实时日志输出
- 命令执行取消
- 日志文件保存

**主要类：**
- `CommandExecutor`: 命令执行类

### 3. 备份管理 (backup_manager.py)

**功能：**
- 完整备份和选择性备份
- 备份历史记录管理
- 备份文件验证
- 备份统计信息
- 旧备份清理

**主要类：**
- `BackupManager`: 备份管理类

### 4. 还原管理 (restore_manager.py)

**功能：**
- 完整还原和选择性还原
- 还原文件验证
- 还原前提条件检查
- 还原历史记录管理
- 表存在性检查

**主要类：**
- `RestoreManager`: 还原管理类

## 用户界面模块说明

### 1. 主窗口 (main_window.py)

**功能：**
- 应用程序主界面
- 菜单栏和状态栏
- 标签页管理
- 连接管理
- 全局回调处理

### 2. 连接配置对话框 (connection_dialog.py)

**功能：**
- 数据库连接信息输入
- 连接测试
- 密码保存选项

### 3. 表选择器 (table_selector.py)

**功能：**
- 表列表显示
- 表搜索和过滤
- 多选表支持
- 表信息查看

### 4. 备份标签页 (backup_tab.py)

**功能：**
- 备份类型选择（完整/选择性）
- 表选择
- 备份设置配置
- 备份执行和取消
- 保存为定时任务

### 5. 还原标签页 (restore_tab.py)

**功能：**
- 还原类型选择（完整/选择性）
- 备份文件选择和验证
- 还原设置配置
- 还原执行和取消
- 还原预览

### 6. 定时任务标签页 (task_tab.py)

**功能：**
- 任务列表显示
- 任务创建和编辑
- 任务启动和暂停
- 任务立即执行
- 任务状态监控

### 7. 日志标签页 (log_tab.py)

**功能：**
- 操作日志显示
- 日志过滤和搜索
- 日志导出
- 彩色日志显示

### 8. 任务配置对话框 (task_dialog.py)

**功能：**
- 任务基本信息配置
- 执行计划设置
- Cron表达式支持
- 任务启用/禁用

## 工具模块说明

### 1. 日志工具 (logger.py)

**功能：**
- 操作日志记录
- 日志文件管理
- 日志查询和过滤
- 日志级别控制

### 2. 配置管理器 (config_manager.py)

**功能：**
- 配置文件读写
- 密码加密存储
- 连接历史管理
- 任务配置管理
- 设置管理

### 3. 定时任务调度器 (scheduler.py)

**功能：**
- 定时任务调度
- Cron表达式解析
- 任务状态管理
- 任务暂停和恢复

## 技术特性

### 1. 安全性
- 密码使用Fernet加密存储
- 配置文件权限控制
- 日志敏感信息过滤

### 2. 可靠性
- 完善的错误处理机制
- 操作取消支持
- 连接状态监控
- 事务性操作

### 3. 易用性
- 直观的用户界面
- 实时日志输出
- 操作进度显示
- 历史记录管理

### 4. 扩展性
- 模块化设计
- 插件式架构
- 配置驱动
- 回调机制

## 依赖项

```
PyQt5>=5.15.0          # GUI框架
cx-Oracle>=8.3.0       # Oracle数据库连接
cryptography>=41.0.0   # 密码加密
APScheduler>=3.10.0    # 定时任务
psutil>=5.9.0          # 系统信息
```

## 打包和部署

### 开发环境运行
```bash
pip install -r requirements.txt
python main.py
```

### 打包为可执行文件
```bash
python package.py
```

### 安装脚本
- `install.bat`: 自动安装依赖和创建目录
- `run.bat`: 快速启动应用程序

## 配置文件

### config.json
```json
{
  "connections": [],           # 数据库连接列表
  "recent_connections": [],    # 最近连接
  "backup_tasks": [],          # 定时备份任务
  "backup_history": [],        # 备份历史记录
  "restore_history": [],       # 还原历史记录
  "settings": {                # 应用程序设置
    "default_backup_dir": "",
    "default_log_dir": "./log",
    "max_log_files": 30,
    "auto_save_logs": true
  }
}
```

## 日志文件

日志文件存储在 `log/` 目录下，按日期分类：
- `operations_YYYYMMDD.log`: 操作日志
- `oracle_helper_YYYYMMDD.log`: 应用程序日志
- `command_YYYYMMDD_HHMMSS.log`: 命令执行日志

## 使用流程

### 备份流程
1. 配置数据库连接
2. 选择备份类型（完整/选择性）
3. 选择需要备份的表（选择性备份）
4. 配置备份参数
5. 执行备份操作
6. 查看备份日志

### 还原流程
1. 配置数据库连接
2. 选择还原类型（完整/选择性）
3. 选择备份文件并验证
4. 配置还原参数
5. 执行还原操作
6. 查看还原日志

### 定时任务流程
1. 配置数据库连接
2. 创建备份任务
3. 设置执行计划
4. 启用任务
5. 监控任务执行

## 注意事项

1. **Oracle客户端要求**
   - 需要安装Oracle客户端工具
   - 确保expdp/impdp或exp/imp命令可用
   - 配置正确的环境变量

2. **权限要求**
   - 数据库用户需要相应的备份/还原权限
   - 文件系统需要写入权限
   - 目录对象需要正确配置

3. **网络要求**
   - 确保网络连接稳定
   - 防火墙配置正确
   - 端口访问正常

4. **性能考虑**
   - 大数据库备份可能需要较长时间
   - 建议在低峰期执行大型备份
   - 监控磁盘空间使用

## 故障排除

### 常见问题

1. **连接失败**
   - 检查网络连接
   - 验证连接信息
   - 确认Oracle服务状态

2. **备份失败**
   - 检查磁盘空间
   - 验证权限设置
   - 查看错误日志

3. **还原失败**
   - 验证备份文件完整性
   - 检查表结构兼容性
   - 确认表存在性设置

## 开发和扩展

### 添加新功能
1. 在相应模块中添加功能代码
2. 更新UI界面
3. 更新配置文件结构
4. 添加相应的测试

### 自定义界面
- 修改ui/目录下的界面文件
- 调整样式和布局
- 添加新的控件和功能

### 扩展命令支持
- 在command_executor.py中添加新的命令构建方法
- 更新UI界面以支持新命令
- 添加相应的配置选项

## 许可证

GNU General Public License v3.0（GPL-3.0），详见 LICENSE

## 联系方式

如有问题或建议，请通过以下方式联系：
- 提交Issue
- 发送邮件
- 在线讨论