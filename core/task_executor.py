# -*- coding: utf-8 -*-
"""
定时任务执行器
把「按任务配置执行一次备份」的逻辑从界面层抽离, 便于调度器后台线程与界面手动执行共用。
作者: user-lwl
时间: 2026-11-22 22:00
"""

import os

from core import oracle_tools
from core.db_client import backup_method_suffix, create_client
from core.export_naming import build_export_path
from core.oracle_dump import (OracleDumpRunner, fetch_remote_export, finish_export,
                              is_local_host, release_stage, stage_for_export,
                              stage_for_remote_export)
from core.remote_transfer import ssh_settings
from core.sql_backup import backup_database
from utils.config_manager import ConfigManager


def fresh_connection_info(task):
    """取任务连接信息, 并以配置里的最新连接为准

    任务保存的是创建时的连接快照; 之后用户可能改了密码或补配了 SSH 账号,
    定时执行必须用最新配置, 否则会一直认证失败或拿不到 SSH 传输能力。

    参数:
        task: 任务配置字典

    返回:
        dict: 合并后的连接信息

    作者: user-lwl
    时间: 2026-11-27 08:32
    """
    conn = dict((task or {}).get('connection_info') or {})
    conn_id = conn.get('id')
    if not conn_id:
        return conn

    try:
        saved = ConfigManager().get_connection(conn_id)
    except Exception:
        saved = None
    if not saved:
        return conn

    merged = dict(saved)
    # 配置里没有的字段用任务快照补齐（例如旧版任务自带 ssh_*）
    for key, value in conn.items():
        if key not in merged or merged.get(key) in (None, ''):
            merged[key] = value
    return merged


def resolve_task_method(task, connection_info):
    """执行时决定实际使用的备份方式（能用 exp 就用 exp）

    任务保存的是一台机器上的能力快照, 换机器、装/卸 Oracle 客户端、
    补配或清空 SSH 后都可能失效, 因此每次执行前重新判定:
        exp 不可用 → 有 expdp 则改用 expdp
        远程 expdp 且没有 SSH → 有 exp 则改用 exp（文件落本机）
        两者都没有 → 抛出明确错误

    参数:
        task: 任务配置字典
        connection_info: 已刷新的连接信息

    返回:
        tuple: (方式标识, 切换说明) 切换说明为空表示按原方式执行

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    method = (task or {}).get('method') or ('dump' if task.get('use_data_pump') else 'sql')
    if method not in ('exp', 'dump'):
        return method, ''

    tools = oracle_tools.detect_tools()
    exp_ok = bool((tools.get('exp') or {}).get('path'))
    expdp_ok = bool((tools.get('expdp') or {}).get('path'))

    if method == 'exp' and not exp_ok:
        if expdp_ok:
            return 'dump', '本机未找到 exp, 已自动改用数据泵 expdp'
        raise RuntimeError("本机未找到 exp（经典导出）也未找到 expdp，无法执行 Oracle dmp 备份")
    if method == 'dump':
        if not expdp_ok:
            if exp_ok:
                return 'exp', '本机未找到 expdp, 已自动改用经典 exp'
            raise RuntimeError("本机未找到 expdp（数据泵）, 无法执行 Oracle dmp 备份")
        if not is_local_host(connection_info.get('host')) \
                and not ssh_settings(connection_info):
            if exp_ok:
                return 'exp', ('远程库未配置 SSH, dump 无法取回本地, '
                               '已自动改用经典 exp（文件直接写本机）')
            raise RuntimeError(
                "远程 Oracle 备份需要 SSH/SFTP 传输, 请配置 SSH 账号, "
                "或安装含 exp 的完整 Oracle 客户端")
    return method, ''


def resolve_output_path(task, connection_info, method=None):
    """按任务配置生成本次执行的输出路径

    定时任务只保存输出目录、注释与是否带时间戳, 文件名在这里按
    <基名>[_时间戳][_注释].<扩展名> 实时生成。默认带时间戳, 这样每次执行
    都会得到新文件, 不会把上一次的备份覆盖掉; 用户取消时间戳时按配置覆盖同名文件。

    参数:
        task: 任务配置字典
        connection_info: 已刷新的连接信息（用于兜底基名）
        method: 实际执行方式, None 表示按任务配置推断

    返回:
        str: 完整输出路径; 未配置目录时返回空字符串

    作者: user-lwl
    时间: 2026-11-27 13:30
    """
    task = task or {}
    method = method or task.get('method') or 'exp'
    suffix = backup_method_suffix(method)
    note = task.get('file_note') or ''
    # 旧任务没有该字段, 按默认带时间戳处理
    with_timestamp = task.get('with_timestamp', True)

    directory = task.get('output_dir') or ''
    if not directory:
        # 旧任务只保存了完整文件路径: 取所在目录继续使用
        legacy = task.get('backup_file') or ''
        directory = os.path.dirname(legacy)

    if not directory:
        return ''

    base = (task.get('schema') or connection_info.get('username')
            or connection_info.get('database') or 'backup')
    return build_export_path(directory, base, suffix, note,
                             with_timestamp=with_timestamp)


def execute_backup_task(task, progress_cb=None):
    """按任务配置执行一次备份

    任务方式与备份对话框保持一致: Oracle 优先经典 exp（文件落本机），
    不可用时回退 expdp（远程库需 SSH）；MySQL 走 mysqldump；
    SQL Server 走原生备份；旧任务保存的 method='sql' 仍按 SQL 脚本执行。

    参数:
        task: 任务配置字典（connection_info / method / backup_file / tables / schema / directory）
        progress_cb: 进度回调（当前, 总数, 文本）, 可为空

    异常:
        RuntimeError: 缺少必要配置或备份失败时抛出, 由调度器记录为执行失败

    作者: user-lwl
    时间: 2026-11-24 23:40
    """
    connection_info = fresh_connection_info(task)

    if not connection_info:
        raise RuntimeError("任务缺少连接信息")

    # 执行时重新判定实际方式（exp 优先, 不可用时回退）, 并把切换原因写进日志
    method, method_note = resolve_task_method(task, connection_info)
    if method_note and progress_cb:
        try:
            progress_cb(0, 0, method_note)
        except Exception:
            pass

    # 文件名按本次执行时刻生成, 多次定时备份不会互相覆盖
    backup_file = resolve_output_path(task, connection_info, method)
    if not backup_file:
        raise RuntimeError("任务缺少备份输出目录")

    # 方式零: Oracle 经典 exp（客户端直写本地 dmp, 不需要目录对象/SSH）
    if method == 'exp':
        schema = task.get('schema') or connection_info.get('username')
        tables = task.get('tables')
        exp_tables = [f'{schema}.{table}' for table in tables] if tables else None
        runner = OracleDumpRunner()
        ok = runner.export_exp(connection_info, backup_file, exp_tables,
                               None if exp_tables else schema)
        if not ok:
            raise RuntimeError("经典 exp 备份失败, 请查看命令日志")
        if not os.path.isfile(backup_file) or os.path.getsize(backup_file) == 0:
            raise RuntimeError(f"exp 命令已结束, 但未生成有效备份文件: {backup_file}")
        return

    # 方式一: Oracle 数据泵（expdp）
    # expdp 只能通过目录对象写文件: 自动建临时目录对象指向任务配置的目录,
    # 文件直接落到目标位置; 建不了时退化为写 DATA_PUMP_DIR 再取回
    if method == 'dump':
        local_host = is_local_host(connection_info.get('host'))
        # 远程库: dump 只落在服务器, 需要 SSH 账号在导出后取回本地
        remote_ssh = None if local_host else ssh_settings(connection_info)
        if not local_host and not remote_ssh:
            raise RuntimeError(
                "远程 Oracle 备份需要 SSH/SFTP 传输, 请在连接属性中配置 SSH 账号后重试")

        client = create_client(connection_info)
        connected, message = client.connect()
        if not connected:
            raise RuntimeError(f"连接数据库失败: {message}")
        token = {}
        server_dir = ''
        try:
            if local_host:
                directory, dump_name, token, err = stage_for_export(
                    client, backup_file, allow_temp=True)
            else:
                directory, dump_name, server_dir, err = stage_for_remote_export(
                    client, backup_file)
            if err:
                release_stage(client, token)
                raise RuntimeError(err)

            runner = OracleDumpRunner()
            try:
                ok = runner.backup(connection_info, backup_file, task.get('tables'),
                                   directory, dump_name)
            finally:
                release_stage(client, token)
            if not ok:
                raise RuntimeError("数据泵备份失败, 请查看命令日志")

            if local_host:
                fetched, message = finish_export(token)
            else:
                fetched, message = fetch_remote_export(
                    server_dir, dump_name, backup_file, remote_ssh)
            if not fetched:
                raise RuntimeError(message)
        finally:
            try:
                client.close()
            except Exception:
                pass
        return

    # 方式二: MySQL mysqldump（客户端执行, 输出 .sql）
    if method == 'mysqldump':
        from core.native_backup import backup_mysql_dump
        schema = task.get('schema') or connection_info.get('database')
        if not schema:
            raise RuntimeError("任务缺少要备份的数据库")
        ok, msg = backup_mysql_dump(connection_info, schema, backup_file, task.get('tables'))
        if not ok:
            raise RuntimeError(msg)
        return

    # 方式三/四: 需要数据库连接的备份（SQL Server 原生 .bak 或通用 SQL 脚本）
    client = create_client(connection_info)
    ok, msg = client.connect()
    if not ok:
        raise RuntimeError(f"连接数据库失败: {msg}")

    try:
        schema = resolve_schema(client, task, connection_info)
        if method == 'native':
            from core.native_backup import backup_sqlserver_native
            ok, msg = backup_sqlserver_native(client, schema, backup_file, progress_cb)
            if not ok:
                raise RuntimeError(msg)
            return

        ok, msg, _path = backup_database(
            client, schema, task.get('tables'), backup_file, progress_cb=progress_cb)
        if not ok:
            raise RuntimeError(msg)
    finally:
        client.close()


def resolve_schema(client, task, connection_info):
    """确定任务备份使用的库/Schema

    优先使用任务配置中的 schema, 其次匹配当前用户名（不区分大小写）,
    最后退回第一个库; 均无法获取时返回用户名的大写形式。

    参数:
        client: 数据库客户端
        task: 任务配置
        connection_info: 连接信息

    返回:
        str: 库名/Schema
    """
    schema = (task or {}).get('schema')
    if schema:
        return schema

    username = (connection_info.get('username') or '').lower()
    try:
        schemas = client.list_schemas()
    except Exception:
        schemas = []

    for name in schemas:
        if name.lower() == username:
            return name

    return schemas[0] if schemas else username.upper()
