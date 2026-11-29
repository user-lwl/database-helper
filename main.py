# -*- coding: utf-8 -*-
"""
应用程序入口
负责: 高DPI支持、全局字体、加载现代样式、启动主窗口、全局异常钩子(打包模式下崩溃写入 crash.log)
作者: user-lwl
时间: 2026-11-22 10:55
"""

import sys
import os
import time
import threading
import traceback
from pathlib import Path

from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont

# 将项目根目录加入模块搜索路径，保证打包后可直接定位本地模块
PROJECT_ROOT = Path(__file__).parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _resource_path(relative):
    """获取资源文件路径（兼容 PyInstaller onefile 解包后的临时目录）

    参数:
        relative: 相对 resources 目录的资源名

    返回:
        str: 资源绝对路径
    """
    base = getattr(sys, "_MEIPASS", str(PROJECT_ROOT))
    return os.path.join(base, relative)


def _install_crash_hook():
    """安装全局异常钩子

    打包(windowed)模式下没有控制台, 未捕获异常只会弹出系统错误框;
    此处将完整堆栈写入 exe 同目录的 crash.log, 便于问题定位。
    """
    def _write_crash(title, text):
        """把异常信息追加写入 exe 同目录的 crash.log

        参数:
            title: 日志分段标题（区分主线程 / 子线程异常）
            text: 完整异常堆栈文本

        作者: user-lwl
        时间: 2026-11-26 10:40
        """
        try:
            from config import get_log_dir
            # 崩溃日志归入 log/app/ 分类子目录
            crash_file = Path(get_log_dir('app')) / "crash.log"
            crash_file.parent.mkdir(parents=True, exist_ok=True)
            with open(crash_file, 'a', encoding='utf-8') as f:
                f.write(f"===== {title} =====\n{text}\n\n")
        except Exception:
            pass

    def _hook(exc_type, exc_value, exc_tb):
        """主线程未捕获异常钩子: 先落盘再交回默认处理

        参数:
            exc_type: 异常类型
            exc_value: 异常对象
            exc_tb: 异常堆栈

        作者: user-lwl
        时间: 2026-11-26 10:40
        """
        err = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        _write_crash("UNCAUGHT EXCEPTION", err)
        # 交回默认钩子, 保留原有错误弹窗行为
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    def _thread_hook(args):
        """子线程未捕获异常钩子

        参数:
            args: threading.ExceptHookArgs, 含异常类型/对象/堆栈/线程

        作者: user-lwl
        时间: 2026-11-26 10:40
        """
        err = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
        _write_crash("UNCAUGHT THREAD EXCEPTION", err)

    sys.excepthook = _hook
    threading.excepthook = _thread_hook


def run_selftest():
    """打包自检: 校验关键依赖与界面模块是否随 exe 一起打包

    用 `DatabaseHelper.exe --selftest` 运行, 结果写入 log/selftest.txt,
    便于在无控制台的窗口模式下确认打包产物是否完整。

    返回:
        int: 0 表示全部通过, 1 表示存在失败项
    """
    import importlib

    # (模块名, 说明)
    checks = [
        ("PyQt5.QtWidgets", "Qt 界面框架"),
        ("PyQt5.QtCore", "Qt 核心"),
        ("cryptography.fernet", "密码加密"),
        ("oracledb", "Oracle 驱动"),
        ("pymysql", "MySQL 驱动"),
        ("pyodbc", "SQL Server 驱动"),
        ("openpyxl", "Excel 导出"),
        ("dbf", "DBF 导出"),
        ("apscheduler.schedulers.background", "定时任务调度"),
        ("tzlocal", "时区支持"),
        ("paramiko", "SSH/SFTP 传输（远程 Oracle）"),
        ("bcrypt", "SSH 密钥算法支持"),
        ("nacl", "SSH Ed25519 主机密钥支持"),
    ]

    lines = ["Database Helper 打包自检", "=" * 40]
    failed = 0

    # 记录驱动版本, 便于排查"客户端版本不匹配"类问题
    try:
        import oracledb
        lines.append(f"[INFO] oracledb 版本: {oracledb.__version__}")
    except Exception:
        pass

    # 记录 exp/imp 探测结果, 现场排查"没有 exp 只能走 expdp"时一目了然
    try:
        from core import oracle_tools
        lines.append(f"[INFO] Oracle 工具: {oracle_tools.summarize_tools()}")
    except Exception as e:
        lines.append(f"[WARN] Oracle 工具探测失败: {e}")

    for module, label in checks:
        try:
            importlib.import_module(module)
            lines.append(f"[OK]   {label} ({module})")
        except Exception as e:
            failed += 1
            lines.append(f"[FAIL] {label} ({module}): {e}")

    # 界面模块导入检查
    for module in ("ui.main_window", "ui.task_tab",
                   "ui.backup_dialog", "ui.restore_dialog", "core.task_executor",
                   "core.oracle_dump", "core.dump_log", "core.oracle_tools",
                   "ui.create_database_dialog", "ui.create_user_dialog",
                   "ui.ssh_dialog", "core.remote_transfer"):
        try:
            importlib.import_module(module)
            lines.append(f"[OK]   {module}")
        except Exception as e:
            failed += 1
            lines.append(f"[FAIL] {module}: {e}")

    # Oracle thin 模式依赖 cryptography 的 Rust 绑定（缺 x509 会报 DPY-3016）
    try:
        from cryptography.hazmat.bindings._rust import x509  # noqa: F401
        lines.append("[OK]   Oracle thin 模式密码学绑定 (cryptography._rust.x509)")
    except Exception as e:
        failed += 1
        lines.append(f"[FAIL] Oracle thin 模式密码学绑定: {e}")

    # Oracle 连接参数自检: 用关键字方式调用驱动（位置参数会报 positional arguments）
    try:
        from core.db_client import OracleClient
        probe = OracleClient({'db_type': 'oracle', 'host': '127.0.0.1', 'port': 1,
                              'sid': 'ORCL', 'username': 'scott', 'password': 'x'})
        _ok, probe_msg = probe.connect()
        if "positional arguments" in probe_msg or "缺少 Oracle 驱动" in probe_msg:
            failed += 1
            lines.append(f"[FAIL] Oracle 连接参数传递: {probe_msg}")
        else:
            lines.append("[OK]   Oracle 连接参数传递（关键字方式, 无需本地客户端）")
    except Exception as e:
        failed += 1
        lines.append(f"[FAIL] Oracle 连接自检: {e}")

    # 功能点自检: 确认关键实现（而非旧版本代码）已随 exe 一起打包
    features = [
        ("ui.main_window", "MainWindow", ("filter_tree", "open_task_tab", "export_table",
                                          "new_database", "new_table", "drop_table",
                                          "find_connected_conn")),
        ("ui.task_tab", "TaskTab", ("execute_task", "execute_now", "_schedule_expired")),
        ("ui.backup_dialog", "BackupDialog", ("cancel_backup",)),
        ("ui.restore_dialog", "RestoreDialog", ("cancel_restore",)),
        ("ui.table_tab", "TableTab", ("schedule_row_style", "refresh_row_style")),
        ("ui.query_tab", "QueryTab", ("_set_status", "_switch_schema", "toggle_edit_mode",
                                      "_on_item_changed", "_apply_pending_edits")),
        ("ui.table_structure_dialog", "TableStructureDialog", ("_create_table",)),
        ("ui.restore_dialog", "RestoreDialog", ("load_schemas", "create_target_database")),
        ("core.query_edit", "parse_single_table", ()),
        ("core.query_edit", "build_locked_query", ()),
        ("core.query_edit", "build_update_statement", ()),
        ("core.sql_backup", "restore_from_script", ()),
        ("core.sql_backup", "parse_script_tables", ()),
        ("core.sqlserver_restore", "restore_sqlserver_native", ()),
        ("core.db_client", "BaseClient", ("create_database", "drop_database",
                                          "drop_table", "qualified_name",
                                          "create_user", "supports_create_user",
                                          "list_tablespaces")),
        ("ui.create_user_dialog", "CreateUserDialog", ("submit", "load_tablespaces")),
        ("utils.scheduler", "TaskScheduler", ("build_trigger", "load_tasks")),
        ("utils.config_manager", "ConfigManager", ("save_backup_task", "get_backup_tasks",
                                                   "get_backup_output_dir",
                                                   "save_backup_output_dir")),
        ("ui.widgets", "tidy_calendar_popup", ()),
        ("utils.dpi", "apply_scale_env", ()),
    ]
    for module_name, class_name, attrs in features:
        try:
            module = importlib.import_module(module_name)
            cls = getattr(module, class_name)
            missing = [attr for attr in attrs if not hasattr(cls, attr)]
            if missing:
                failed += 1
                lines.append(f"[FAIL] {class_name} 缺少: {', '.join(missing)}")
            else:
                lines.append(f"[OK]   {class_name}: {', '.join(attrs)}")
        except Exception as e:
            failed += 1
            lines.append(f"[FAIL] {module_name}.{class_name}: {e}")

    lines.append("=" * 40)
    lines.append(f"结果: {'全部通过' if failed == 0 else f'{failed} 项失败'}")

    # 写到 log/app/ 子目录, 避免在程序目录留下散落的诊断文件
    try:
        from config import get_log_dir
        log_dir = Path(get_log_dir('app'))
        log_dir.mkdir(parents=True, exist_ok=True)
        with open(log_dir / "selftest.txt", "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        pass

    return 0 if failed == 0 else 1


def run_db_test(argv):
    """命令行连通性诊断: 验证 Oracle 连接与元数据读取

    用法: DatabaseHelper.exe --dbtest <主机:端口/服务名> <用户名> <密码> [Schema]
    例:   DatabaseHelper.exe --dbtest 127.0.0.1:1521/nggk system wsyj9003

    结果写入 log/app/dbtest.txt（窗口模式没有控制台输出）。

    参数:
        argv: 完整命令行参数

    返回:
        int: 0 表示连接与查询均成功, 1 表示失败, 2 表示参数错误
    """
    index = argv.index("--dbtest")
    args = argv[index + 1:]
    if len(args) < 3:
        print("用法: --dbtest <主机:端口/服务名> <用户名> <密码> [Schema]")
        return 2

    dsn, username, password = args[0], args[1], args[2]
    schema = args[3] if len(args) > 3 else ""

    # 解析 host:port/service
    host, port, service = dsn, 1521, ""
    if "/" in dsn:
        address, service = dsn.split("/", 1)
        if ":" in address:
            host, port_text = address.rsplit(":", 1)
            port = int(port_text) if port_text.isdigit() else 1521
        else:
            host = address
    elif ":" in dsn:
        host, port_text = dsn.rsplit(":", 1)
        port = int(port_text) if port_text.isdigit() else 1521

    from core.db_client import OracleClient

    lines = ["Database Helper 连接诊断", "=" * 40,
             f"目标: {host}:{port}/{service}", f"用户: {username}"]
    failed = 0

    client = OracleClient({
        'db_type': 'oracle', 'host': host, 'port': port,
        'sid': service, 'username': username, 'password': password,
    })

    started = time.time()
    ok, message = client.connect()
    elapsed = int((time.time() - started) * 1000)
    lines.append(f"[{'OK' if ok else 'FAIL'}] 连接耗时 {elapsed}ms: {message}")

    if not ok:
        failed += 1
    else:
        try:
            schemas = client.list_schemas()
            lines.append(f"[OK]   库/Schema 数量: {len(schemas)}")
            # 未指定 Schema 时优先用与登录用户同名的 Schema, 其次跳过 ANONYMOUS
            target_schema = schema
            if not target_schema:
                target_schema = next(
                    (s for s in schemas if s.lower() == username.lower()), '')
            if not target_schema:
                target_schema = next(
                    (s for s in schemas if s.upper() != 'ANONYMOUS'), '')
            target_schema = target_schema or (schemas[0] if schemas else '')
            if target_schema:
                tables = client.list_tables(target_schema)
                lines.append(f"[OK]   {target_schema} 表数量: {len(tables)}")
                if tables:
                    columns = client.get_columns(target_schema, tables[0])
                    rows = client.count_rows(target_schema, tables[0])
                    lines.append(f"[OK]   {tables[0]} 列数 {len(columns)}, 行数 {rows}")
        except Exception as e:
            failed += 1
            lines.append(f"[FAIL] 元数据读取失败: {e}")
        finally:
            client.close()

    lines.append("=" * 40)
    lines.append(f"结果: {'连接与查询均正常' if failed == 0 else '存在失败项'}")

    text = "\n".join(lines)
    print(text)
    try:
        from config import get_log_dir
        # 连接诊断结果归入 log/app/ 分类子目录
        log_dir = Path(get_log_dir('app'))
        log_dir.mkdir(parents=True, exist_ok=True)
        with open(log_dir / "dbtest.txt", "w", encoding="utf-8") as f:
            f.write(text + "\n")
    except Exception:
        pass

    return 0 if failed == 0 else 1


def main():
    """程序主入口: 初始化 QApplication 并显示主窗口"""
    # 连接诊断模式: 不启动界面, 直接验证数据库连接
    if "--dbtest" in sys.argv:
        sys.exit(run_db_test(sys.argv))

    # 打包自检模式: 不启动界面, 直接检查依赖完整性
    if "--selftest" in sys.argv:
        sys.exit(run_selftest())

    # 打包运行时安装崩溃日志钩子（源码调试时保留控制台输出即可）
    if getattr(sys, 'frozen', False):
        _install_crash_hook()

    # 按屏幕分辨率与系统缩放计算界面额外缩放, 必须在 QApplication 创建之前设置;
    # 高分屏 + 100% 缩放的场景下按钮与文字才不会缩成一小团
    from utils.dpi import apply_scale_env
    apply_scale_env()

    # 高DPI适配必须在 QApplication 创建之前启用，避免高分屏界面模糊/控件错位
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    # 保留 Qt 默认的 Round 取整策略: 150% 会取整为 2.0 的整数倍缩放,
    # 文字渲染清晰; 之前用 PassThrough 做 1.5 倍的非整数缩放, 指针/文字会发虚

    app = QApplication(sys.argv)
    app.setApplicationName("Database Helper")
    app.setOrganizationName("Database Helper")
    app.setApplicationDisplayName("Database Helper")

    # 全局字体（紧凑化: 9pt, 配合 QSS 12px 基准; px 单位会随系统 DPI 自动缩放）
    app.setFont(QFont("Microsoft YaHei UI", 9))

    # 应用现代卡片式全局样式
    from ui.styles import get_global_qss
    app.setStyleSheet(get_global_qss())

    # 全局屏蔽下拉框 / 数值框的滚轮改值:
    # 表单里上下滚动时鼠标划过字段类型、长度等控件会把值改掉, 属于高频误操作
    from ui.widgets import install_wheel_guard
    app._wheel_guard = install_wheel_guard(app)

    # 尝试设置应用图标
    icon_file = _resource_path(os.path.join("resources", "icon.png"))
    if os.path.exists(icon_file):
        from PyQt5.QtGui import QIcon
        app.setWindowIcon(QIcon(icon_file))

    # 延迟导入主窗口，确保样式与DPI属性先生效
    from ui.main_window import MainWindow
    window = MainWindow()
    window.show()

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
