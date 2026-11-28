# -*- coding: utf-8 -*-
"""
数据库原生备份模块
提供 MySQL 的 mysqldump 导出与 SQL Server 的 BACKUP DATABASE(.bak) 备份,
两者与通用 SQL 脚本备份互补, 便于按数据库类型选择更合适的备份形式。
作者: user-lwl
时间: 2026-11-23 10:40
"""

import os
import shutil
import subprocess


def find_mysqldump():
    """查找 mysqldump 可执行文件

    返回:
        str: mysqldump 完整路径, 未找到返回 None
    """
    return shutil.which("mysqldump")


def backup_mysql_dump(conn_info, database, output_path, tables=None):
    """调用 mysqldump 导出一个库或指定表

    参数:
        conn_info: 连接信息（host / port / username / password）
        database: 数据库名
        output_path: 客户端本地的输出文件路径（.sql）
        tables: 表名列表, None 表示整库

    返回:
        tuple: (是否成功, 提示信息)
    """
    exe = find_mysqldump()
    if not exe:
        return False, ("未找到 mysqldump 命令，请安装 MySQL 客户端工具并加入 PATH，"
                       "或改用『SQL 脚本 (通用)』方式备份")

    if not database:
        return False, "未指定要备份的数据库"

    host = str(conn_info.get('host') or 'localhost')
    port = str(conn_info.get('port') or 3306)
    user = str(conn_info.get('username') or '')
    password = conn_info.get('password') or ''

    cmd = [
        exe,
        f"--host={host}",
        f"--port={port}",
        f"--user={user}",
        "--default-character-set=utf8mb4",
        "--single-transaction",
        "--no-tablespaces",
        "--routines",
        "--events",
        database,
    ]
    if tables:
        cmd.extend(tables)

    # 密码通过环境变量传递, 避免明文出现在命令行/进程列表
    env = dict(os.environ)
    if password:
        env["MYSQL_PWD"] = str(password)

    try:
        parent = os.path.dirname(os.path.abspath(output_path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        with open(output_path, 'wb') as out_file:
            result = subprocess.run(
                cmd, stdout=out_file, stderr=subprocess.PIPE, env=env,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except PermissionError:
        return False, "输出文件被占用或无写入权限，请关闭目标文件后重试"
    except Exception as e:
        return False, f"执行 mysqldump 失败: {e}"

    if result.returncode != 0:
        detail = (result.stderr or b'').decode('utf-8', errors='replace').strip()
        return False, f"mysqldump 执行失败: {detail or '返回码 ' + str(result.returncode)}"

    size = os.path.getsize(output_path) if os.path.exists(output_path) else 0
    if size == 0:
        return False, "mysqldump 未生成有效内容，请检查库名与账号权限"

    return True, f"mysqldump 备份完成: {output_path}（{size / 1024 / 1024:.1f} MB）"


def backup_sqlserver_native(client, database, backup_path, progress_cb=None):
    """使用 BACKUP DATABASE 生成 SQL Server 原生 .bak 备份

    注意: 这里的路径是 SQL Server 服务端可见的路径, 不是客户端路径;
    需要 SQL Server 服务账户对目标目录有写权限。

    参数:
        client: 已连接的 SQLServerClient
        database: 数据库名
        backup_path: 服务端 .bak 文件路径
        progress_cb: 进度回调（当前, 总数, 文本）, 可为空

    返回:
        tuple: (是否成功, 提示信息)
    """
    if not database:
        return False, "未指定要备份的数据库"

    sql = (f"BACKUP DATABASE {client.quote(database)} "
           f"TO DISK = N'{str(backup_path).replace(chr(39), chr(39) * 2)}' "
           f"WITH INIT, FORMAT, STATS = 20")

    if progress_cb:
        progress_cb(0, 0, "正在执行 BACKUP DATABASE...")

    cursor = None
    previous_autocommit = None
    try:
        # BACKUP/RESTORE 不能在事务中执行: pyodbc 默认自动提交关闭会隐式开启事务
        try:
            previous_autocommit = client.connection.autocommit
            client.connection.autocommit = True
        except Exception:
            previous_autocommit = None

        cursor = client.connection.cursor()
        cursor.execute(sql)
        # BACKUP 的输出消息可能分布在多个结果集, 尽量读完避免命令未完成
        while cursor.nextset():
            pass
        return True, f"SQL Server 原生备份完成: {backup_path}（文件位于数据库服务器端）"
    except Exception as e:
        return False, f"BACKUP DATABASE 执行失败: {e}（请确认路径存在于数据库服务器且服务账户可写）"
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if previous_autocommit is not None:
            try:
                client.connection.autocommit = previous_autocommit
            except Exception:
                pass
