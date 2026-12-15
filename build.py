# -*- coding: utf-8 -*-
"""
打包脚本（唯一入口）
使用 PyInstaller 把程序打包为单文件 exe, 并收集三种数据库驱动与导出依赖。
用法: python build.py
产物: dist/DatabaseHelper.exe（可执行 `DatabaseHelper.exe --selftest` 做完整性自检）
作者: user-lwl
时间: 2026-11-22 22:10
"""

import os
import sys
import shutil
from pathlib import Path

import PyInstaller.__main__

APP_NAME = "DatabaseHelper"

# 版本资源文件: 写入 exe 的「属性 - 详细信息」（文件说明/版本/产品名称/版权等）
VERSION_FILE = "version_info.txt"

# 需要在打包结果中显式声明的模块（多为函数内动态导入, 静态分析容易漏掉）
HIDDEN_IMPORTS = [
    # 界面
    "PyQt5", "PyQt5.QtCore", "PyQt5.QtGui", "PyQt5.QtWidgets",
    # 函数内延迟导入的模块, 静态分析容易漏掉, 显式声明
    "ui.dbf_export_dialog", "ui.dbf_import_dialog", "core.dbf_import",
    # 函数内延迟导入的建库/建用户对话框
    "ui.create_database_dialog", "ui.create_user_dialog",
    # 密码加密 + oracledb thin 模式所需的密码学绑定
    "cryptography", "cryptography.fernet",
    "cryptography.hazmat.bindings._rust",
    "cryptography.hazmat.primitives.asymmetric.padding",
    # 数据库驱动（oracledb 由 collect_all 完整收集）
    "pymysql", "pyodbc",
    # 导出
    "openpyxl", "openpyxl.styles", "openpyxl.utils", "dbf",
    # 定时任务
    "apscheduler", "apscheduler.schedulers.background",
    "apscheduler.triggers.cron", "apscheduler.triggers.interval",
    "apscheduler.triggers.date", "apscheduler.triggers.combining",
    "apscheduler.executors.pool",
    "apscheduler.jobstores.memory", "tzlocal", "tzdata",
    # 远程 Oracle 备份/还原: SSH/SFTP 传输 dump（paramiko 在函数内导入）
    "paramiko", "paramiko.transport", "paramiko.sftp", "paramiko.client",
    "paramiko.sftp_client", "paramiko.sftp_server", "bcrypt", "nacl",
    "core.remote_transfer", "core.oracle_tools", "ui.ssh_dialog",
    # 其他
    "psutil", "getpass", "sqlite3",
    # 分辨率适配（函数内导入, 静态分析容易漏掉）
    "utils.dpi",
]


def check_dependencies():
    """校验打包所需的依赖是否已安装

    返回:
        bool: 全部具备返回 True
    """
    required = ["PyInstaller", "PyQt5", "oracledb", "pymysql", "pyodbc",
                "cryptography", "openpyxl", "dbf", "apscheduler", "paramiko"]
    missing = []

    for package in required:
        try:
            __import__(package)
        except ImportError:
            missing.append(package)

    if missing:
        print("缺少依赖: " + ", ".join(missing))
        print("请先执行: pip install -r requirements.txt")
        return False

    return True


def build_exe(clean=False):
    """执行打包

    参数:
        clean: 是否让 PyInstaller 清理缓存（缓存不存在时该参数会导致报错, 默认关闭）

    返回:
        Path: 生成的 exe 路径
    """
    args = [
        "main.py",
        "--name=" + APP_NAME,
        "--onefile",
        "--windowed",
        "--noconfirm",
        "--add-data=resources;resources",
        # Oracle 驱动为编译扩展, 需完整收集其模块与数据
        "--collect-all=oracledb",
        # oracledb 的 thin 模式依赖 cryptography 的 Rust 绑定(x509 等),
        # 只按静态分析收集会漏掉 _rust 模块, 导致 DPY-3016
        "--collect-all=cryptography",
    ]

    if clean:
        args.append("--clean")

    if os.path.exists("resources/icon.ico"):
        args.append("--icon=resources/icon.ico")

    # 未提供版本资源时 exe 属性里的文件说明/版本/版权等为空, 这里按关于信息写入
    if os.path.exists(VERSION_FILE):
        args.append("--version-file=" + VERSION_FILE)

    for module in HIDDEN_IMPORTS:
        args.append("--hidden-import=" + module)

    PyInstaller.__main__.run(args)
    return Path("dist") / f"{APP_NAME}.exe"


def main():
    """打包流程: 检查依赖 -> 清理旧产物 -> 构建 -> 输出结果"""
    print("=" * 56)
    print("Database Helper 打包")
    print("=" * 56)

    if not check_dependencies():
        sys.exit(1)

    # 先把旧 exe 改名移开: 直接删除会失败（可能被占用/受杀软拦截）, 改名更安全
    old_exe = Path("dist") / f"{APP_NAME}.exe"
    if old_exe.exists():
        backup_dir = Path("build")
        backup_dir.mkdir(exist_ok=True)
        try:
            os.replace(old_exe, backup_dir / f"{APP_NAME}.old.exe")
            print(f"已将旧的 exe 移到 build/{APP_NAME}.old.exe")
        except OSError as e:
            print(f"旧 exe 无法移开（可能仍在运行）, 请关闭程序后重试: {e}")
            sys.exit(1)

    exe_path = build_exe()

    if not exe_path.exists():
        print("打包失败: 未生成 exe")
        sys.exit(1)

    size_mb = exe_path.stat().st_size / 1024 / 1024
    print("=" * 56)
    print(f"打包完成: {exe_path}  ({size_mb:.1f} MB)")
    print(f"自检命令: dist\\{APP_NAME}.exe --selftest")
    print("=" * 56)


if __name__ == "__main__":
    main()
