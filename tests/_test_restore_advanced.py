# -*- coding: utf-8 -*-
"""还原增强功能测试: 按表还原 / 追加模式 / SQL Server .bak 原生还原

作者: user-lwl
时间: 2026-11-24 12:00
"""

import base64
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cryptography.fernet import Fernet

from core.db_client import create_client
from core.native_backup import backup_sqlserver_native
from core.sql_backup import (backup_database, filter_script_by_tables,
                             parse_script_tables, restore_from_script,
                             statement_kind)
from core.sqlserver_restore import restore_sqlserver_native

T1 = 'OH_REST_T1'
T2 = 'OH_REST_T2'
COLUMNS = [
    {'name': 'ID', 'type': 'N', 'length': 10, 'decimal': 0, 'nullable': False},
    {'name': 'NAME', 'type': 'C', 'length': 30, 'decimal': 0, 'nullable': True},
]


def load_connections():
    """读取并解密连接配置

    返回:
        list: 连接信息列表
    """
    config = json.load(open(os.path.join(ROOT, 'dist', 'config.json'), encoding='utf-8'))
    cipher = Fernet(open(os.path.join(ROOT, 'dist', '.key'), 'rb').read())
    result = []
    for conn in config.get('connections', []):
        info = dict(conn)
        try:
            info['password'] = cipher.decrypt(
                base64.b64decode(conn.get('password') or '')).decode()
        except Exception:
            info['password'] = ''
        result.append(info)
    return result


def pick_schema(client):
    """选择测试库

    参数:
        client: 数据库客户端

    返回:
        str: 库名
    """
    schemas = client.list_schemas()
    preferred = {'oracle': 'SYSTEM', 'mysql': 'nmykbc2025data',
                 'sqlserver': 'eidonline_nmg'}.get(client.db_type)
    for name in schemas:
        if preferred and str(name).lower() == str(preferred).lower():
            return name
    return schemas[0] if schemas else ''


def test_script_parsing():
    """校验表块解析与语句分类"""
    script = (
        "-- DatabaseHelper 备份脚本\n"
        "-- 源库/Schema: db1\n\n"
        "SET FOREIGN_KEY_CHECKS = 0;\n"
        "-- ---------- 表: T_A ----------\n"
        "DROP TABLE IF EXISTS `db1`.`T_A`;\n"
        "CREATE TABLE `db1`.`T_A` (`ID` int);\n"
        "-- ---------- 表: T_B ----------\n"
        "DROP TABLE IF EXISTS `db1`.`T_B`;\n"
        "CREATE TABLE `db1`.`T_B` (`ID` int);\n"
    )
    failed = 0
    names = parse_script_tables(script)
    print('  解析表:', names)
    if names != ['T_A', 'T_B']:
        failed += 1

    filtered = filter_script_by_tables(script, ['T_A'])
    ok = ('T_A' in filtered and 'T_B' not in filtered
          and 'FOREIGN_KEY_CHECKS' in filtered)
    print('  按表过滤:', ok)
    if not ok:
        failed += 1

    kinds = [statement_kind(s) for s in
             ('DROP TABLE t', 'CREATE TABLE t', 'INSERT INTO t VALUES (1)',
              "BEGIN EXECUTE IMMEDIATE 'DROP TABLE T'; END",
              'SELECT 1')]
    print('  语句分类:', kinds)
    if kinds != ['drop', 'create', 'insert', 'drop', 'other']:
        failed += 1
    return failed


def main():
    print('=== 脚本解析 ===')
    failed = test_script_parsing()

    for info in load_connections():
        db_type = info.get('db_type')
        client = create_client(info)
        ok, message = client.connect()
        print(f"\n=== {db_type} === 连接: {ok} {message}")
        if not ok:
            failed += 1
            continue

        schema = pick_schema(client)
        script = os.path.join(ROOT, 'screenshots_tmp_restore.sql')
        try:
            # ---------- 造数据: 两张表 ----------
            for table in (T1, T2):
                client.drop_table(schema, table)
                client.create_table(schema, table, COLUMNS)
                for i in (1, 2):
                    client.execute_sql(
                        f"INSERT INTO {client.qualified_name(schema, table)} "
                        f"VALUES ({i}, 'r{i}')")
                # 每张表单独提交: 后面 drop/create 失败会回滚未提交数据
                client.commit()

            files = [T1, T2]
            ok, message, path = backup_database(client, schema, files, script)
            print(f'[{db_type}] 备份: {ok} {message}')
            if not ok:
                failed += 1
                continue

            # ---------- 只还原 T1（覆盖） ----------
            client.drop_table(schema, T1)
            client.drop_table(schema, T2)
            ok, message = restore_from_script(client, path, target_schema=schema,
                                              tables=[T1])
            has_t1 = T1 in [str(t).upper() for t in client.list_tables(schema)]
            has_t2 = T2 in [str(t).upper() for t in client.list_tables(schema)]
            print(f'[{db_type}] 仅还原 T1: {ok} {message} | T1={has_t1} T2={has_t2}')
            if not ok or not has_t1 or has_t2:
                failed += 1

            # ---------- 追加模式: 表已存在, 应不重建、直接插入 ----------
            before = client.count_rows(schema, T1)
            ok, message = restore_from_script(client, path, target_schema=schema,
                                              mode='append', tables=[T1])
            after = client.count_rows(schema, T1)
            print(f'[{db_type}] 追加模式: {ok} {message} | 行数 {before} -> {after}')
            if not ok or after != before + 2:
                failed += 1
        except Exception as e:
            failed += 1
            print(f'[{db_type}] 异常: {type(e).__name__}: {e}')
        finally:
            for table in (T1, T2):
                try:
                    client.drop_table(schema, table)
                except Exception:
                    pass
            if os.path.exists(script):
                os.remove(script)
            client.close()

    # ---------- SQL Server .bak 还原 ----------
    mssql = next((c for c in load_connections() if c.get('db_type') == 'sqlserver'), None)
    if mssql:
        client = create_client(mssql)
        ok, message = client.connect()
        print(f"\n=== sqlserver .bak 还原 === 连接: {ok} {message}")
        bak = ''
        target_db = 'oh_bak_restore'
        try:
            bak_dir = client.get_default_backup_dir()
            bak = os.path.join(bak_dir, 'oh_test_bak.bak')
            ok, message = backup_sqlserver_native(client, 'eidonline_nmg', bak)
            print('原生备份:', ok, message)
            if not ok:
                failed += 1
            else:
                client.drop_database(target_db)
                ok, message = restore_sqlserver_native(client, target_db, bak)
                print('原生还原:', ok, message)
                if not ok:
                    failed += 1
                else:
                    tables = client.list_tables(target_db)
                    print('目标库表数量:', len(tables))
                    if len(tables) == 0:
                        failed += 1
                    # 覆盖还原: 再还原一次应成功
                    ok, message = restore_sqlserver_native(client, target_db, bak)
                    print('再次覆盖还原:', ok, message)
                    if not ok:
                        failed += 1
        except Exception as e:
            failed += 1
            print(f'[sqlserver] 异常: {type(e).__name__}: {e}')
        finally:
            try:
                client.drop_database(target_db)
            except Exception:
                pass
            if bak and os.path.exists(bak):
                os.remove(bak)
            client.close()

    print(f"\n结果: {'全部通过' if failed == 0 else f'{failed} 项失败'}")
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
