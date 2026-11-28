# -*- coding: utf-8 -*-
"""SQL Server 原生还原（.bak）

通过 RESTORE DATABASE 把服务器端的 .bak 文件还原为指定数据库，
自动把数据/日志文件重定位到实例默认目录，避免覆盖原库文件。
作者: user-lwl
时间: 2026-11-24 11:10
"""

import os

from core.db_client import DB_SQLSERVER, DatabaseError


def _run_autocommit(client, statements, progress_cb=None):
    """在自动提交模式下逐条执行语句

    RESTORE / ALTER DATABASE 不允许出现在多语句事务中。

    参数:
        client: SQL Server 客户端
        statements: SQL 语句列表
        progress_cb: 进度回调（当前, 总数, 文本）

    返回:
        tuple: (是否成功, 提示信息)

    作者: user-lwl
    时间: 2026-11-24 11:10
    """
    # 先把之前查询产生的隐式事务提交掉:
    # RESTORE 若在事务中执行, 数据库会停在 RESTORING 状态无法上线
    try:
        client.connection.commit()
    except Exception:
        pass

    old_autocommit = getattr(client.connection, 'autocommit', False)
    cursor = client.connection.cursor()
    executed = 0
    try:
        client.connection.autocommit = True
        for index, sql in enumerate(statements, start=1):
            if progress_cb:
                progress_cb(index - 1, len(statements), f"执行第 {index} 步")
            cursor.execute(sql)
            # RESTORE 会返回多条进度消息, 不读完可能导致语句未真正结束
            try:
                while cursor.nextset():
                    pass
            except Exception:
                pass
            executed += 1
        if progress_cb:
            progress_cb(len(statements), len(statements), "执行完成")
        return True, f"已执行 {executed} 条还原语句"
    except Exception as e:
        return False, f"第 {executed + 1} 步失败: {e}"
    finally:
        try:
            cursor.close()
        finally:
            try:
                client.connection.autocommit = old_autocommit
            except Exception:
                pass


def _server_file_exists(client, bak_path):
    """判断 .bak 是否存在于数据库服务器端

    .bak 是服务器端文件, 不能用本机 os.path.isfile 判断（远程部署时必然为 False）。
    优先用 master.dbo.xp_fileexist 探测; 无权限/调用失败时返回 None,
    由后续 RESTORE FILELISTONLY 给出真实错误。

    参数:
        client: 已连接的 SQL Server 客户端
        bak_path: 服务器端 .bak 路径

    返回:
        bool: True 存在 / False 不存在 / None 无法判断

    作者: user-lwl
    时间: 2026-11-27 08:32
    """
    quoted = str(bak_path).replace("'", "''")
    cursor = None
    try:
        cursor = client.connection.cursor()
        cursor.execute(f"EXEC master.dbo.xp_fileexist N'{quoted}'")
        row = cursor.fetchone()
        if row is None:
            return None
        return bool(row[0])
    except Exception:
        return None
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass


def _default_paths(client, database):
    """获取还原时使用的数据/日志目录

    参数:
        client: SQL Server 客户端
        database: 目标库名

    返回:
        tuple: (数据文件目录, 日志文件目录)
    """
    sql = ("SELECT CAST(SERVERPROPERTY('InstanceDefaultDataPath') AS nvarchar(4000)), "
           "       CAST(SERVERPROPERTY('InstanceDefaultLogPath') AS nvarchar(4000))")
    cursor = client.connection.cursor()
    try:
        cursor.execute(sql)
        row = cursor.fetchone()
    finally:
        cursor.close()

    data_dir = (row[0] if row else '') or ''
    log_dir = (row[1] if row else '') or data_dir
    if not data_dir:
        raise DatabaseError("无法获取 SQL Server 实例的默认数据目录, 请手动指定还原路径")
    return data_dir.rstrip('\\/'), log_dir.rstrip('\\/') if log_dir else data_dir


def _backup_file_list(client, bak_path):
    """读取备份文件内的逻辑文件名

    参数:
        client: SQL Server 客户端
        bak_path: 服务器端 .bak 路径

    返回:
        list: [{'logical': 逻辑名, 'type': 'D'/'L', 'physical': 原物理路径}]
    """
    quoted = bak_path.replace("'", "''")
    cursor = client.connection.cursor()
    try:
        cursor.execute(f"RESTORE FILELISTONLY FROM DISK = N'{quoted}'")
        rows = cursor.fetchall()
    finally:
        cursor.close()

    result = []
    for row in rows:
        # 列顺序: LogicalName, PhysicalName, Type, ...
        result.append({'logical': row[0], 'physical': row[1], 'type': str(row[2]).upper()})
    return result


def restore_sqlserver_native(client, database, bak_path, progress_cb=None):
    """把 .bak 还原为指定数据库

    参数:
        client: 已连接的 SQL Server 客户端
        database: 目标数据库名（不存在会自动创建, 已存在会被覆盖）
        bak_path: 服务器端 .bak 文件路径
        progress_cb: 进度回调（当前, 总数, 文本）

    返回:
        tuple: (是否成功, 提示信息)

    作者: user-lwl
    时间: 2026-11-24 11:10
    """
    if client.db_type != DB_SQLSERVER:
        return False, "该还原方式仅支持 SQL Server"
    if not database:
        return False, "请指定要还原到的数据库"
    if not bak_path:
        return False, "请指定服务器端的 .bak 文件路径"

    # .bak 位于数据库服务器端: 只能由服务器判断文件是否存在（不能用本机路径校验）
    exists = _server_file_exists(client, bak_path)
    if exists is False:
        return False, (f"服务器端找不到备份文件: {bak_path}\n"
                       f"注意: 该路径是 SQL Server 服务器端路径, 需先把 .bak 放到服务器上")

    try:
        data_dir, log_dir = _default_paths(client, database)
    except Exception as e:
        return False, f"读取实例默认目录失败: {e}"

    try:
        files = _backup_file_list(client, bak_path)
    except Exception as e:
        return False, f"读取备份文件失败: {e}"

    if not files:
        return False, "备份文件中没有可还原的数据文件"

    quoted_db = client.quote(database)
    statements = []

    # 目标库存在时先断开其它连接, 否则无法覆盖;
    # RESTORING 状态的库不允许 ALTER, 直接重新还原即可
    state = client._database_state(database)
    if state and state.upper() != 'RESTORING':
        statements.append(f"ALTER DATABASE {quoted_db} SET SINGLE_USER WITH ROLLBACK IMMEDIATE")

    # 逻辑文件重定位: 数据文件 -> 库名.mdf, 日志文件 -> 库名_log.ldf
    moves = []
    data_index = 0
    log_index = 0
    for item in files:
        if item['type'] == 'L':
            log_index += 1
            suffix = '_log' if log_index == 1 else f'_log{log_index}'
            target = os.path.join(log_dir, f"{database}{suffix}.ldf")
        else:
            data_index += 1
            suffix = '' if data_index == 1 else f'_{data_index}'
            target = os.path.join(data_dir, f"{database}{suffix}.mdf")
        moves.append(f"MOVE N'{item['logical'].replace(chr(39), chr(39) * 2)}' "
                     f"TO N'{target.replace(chr(39), chr(39) * 2)}'")

    quoted_bak = bak_path.replace("'", "''")
    statements.append(
        f"RESTORE DATABASE {quoted_db} FROM DISK = N'{quoted_bak}' "
        f"WITH REPLACE, RECOVERY, " + ", ".join(moves))

    # 某些情况下 RESTORE 完成后库仍停留在 RESTORING（恢复未收尾）,
    # 补一条 RECOVERY 让它上线, 否则后面的 MULTI_USER 会报 5052
    statements.append(
        f"IF (SELECT state FROM sys.databases WHERE name = N'{database}') = 1 "
        f"RESTORE DATABASE {quoted_db} WITH RECOVERY")
    statements.append(f"ALTER DATABASE {quoted_db} SET MULTI_USER")

    ok, message = _run_autocommit(client, statements, progress_cb)
    if not ok:
        return False, message
    return True, f"已从 {os.path.basename(bak_path)} 还原到数据库 {database}"
