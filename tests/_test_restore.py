# -*- coding: utf-8 -*-
"""还原到指定库/新建库 回归测试（三库）

流程: 建源表并插数据 -> 备份为 SQL -> 还原到新库（自动替换库前缀）
      -> 校验新库的表与数据 -> 清理。

作者: user-lwl
时间: 2026-11-24 10:35
"""

import base64
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cryptography.fernet import Fernet

from core.db_client import create_client
from core.sql_backup import (backup_database, parse_source_schema, restore_from_script,
                             swap_statement_schema)

SRC_TABLE = 'OH_TEST_RESTORE_SRC'
DST_DB = 'oh_restore_target'
COLUMNS = [
    {'name': 'ID', 'type': 'N', 'length': 10, 'decimal': 0, 'nullable': False},
    {'name': 'NAME', 'type': 'C', 'length': 30, 'decimal': 0, 'nullable': True},
]


def load_connections():
    """读取并解密全部连接配置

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
    """选择测试使用的库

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


def test_swap():
    """校验三种方言的库前缀替换"""
    cases = [
        ('mysql', '-- 源库/Schema: a\n', 'INSERT INTO `a`.`t` (`c`) VALUES (1);',
         'INSERT INTO `b`.`t` (`c`) VALUES (1);'),
        ('sqlserver', '-- 源库/Schema: a\n',
         "IF OBJECT_ID('a.dbo.t', 'U') IS NOT NULL DROP TABLE [a].[dbo].[t];",
         "IF OBJECT_ID('b.dbo.t', 'U') IS NOT NULL DROP TABLE [b].[dbo].[t];"),
        ('oracle', '-- 源库/Schema: SYSTEM\n',
         'DROP TABLE "SYSTEM"."T";', 'DROP TABLE "TGT"."T";'),
    ]
    failed = 0
    for db_type, header, statement, expected in cases:
        got = swap_statement_schema(statement, parse_source_schema(header), 'b'
                                    if db_type != 'oracle' else 'TGT', db_type)
        ok = got == expected
        print(f'  替换[{db_type}]: {ok} -> {got}')
        if not ok:
            failed += 1
    return failed


def main():
    print('=== 库前缀替换 ===')
    failed = test_swap()

    for info in load_connections():
        db_type = info.get('db_type')
        client = create_client(info)
        ok, message = client.connect()
        print(f"\n=== {db_type} === 连接: {ok} {message}")
        if not ok:
            failed += 1
            continue

        schema = pick_schema(client)
        script = os.path.join(ROOT, 'tests', 'screenshots', '_restore_test.sql')
        created_db = False
        try:
            client.drop_table(schema, SRC_TABLE)
            ok, message = client.create_table(schema, SRC_TABLE, COLUMNS)
            if not ok:
                print(f'[{db_type}] 建源表失败: {message}')
                failed += 1
                continue

            for i in (1, 2, 3):
                client.execute_sql(
                    f"INSERT INTO {client.qualified_name(schema, SRC_TABLE)} "
                    f"VALUES ({i}, 'row{i}')")
            client.commit()
            print(f'[{db_type}] 源表行数:', client.count_rows(schema, SRC_TABLE))

            ok, message, path = backup_database(client, schema, [SRC_TABLE], script)
            print(f'[{db_type}] 备份脚本: {ok} {message}')
            if not ok:
                failed += 1
                continue

            # 目标库: 支持建库的类型用新库, Oracle 用同一 Schema
            target = schema
            if client.supports_database_ddl():
                client.drop_database(DST_DB)
                ok, message = client.create_database(DST_DB)
                print(f'[{db_type}] 新建目标库: {ok} {message}')
                if not ok:
                    failed += 1
                    continue
                created_db = True
                target = DST_DB

            ok, message = restore_from_script(client, path, target_schema=target)
            print(f'[{db_type}] 还原到 {target}: {ok} {message}')

            exists = SRC_TABLE in [str(t).upper() for t in client.list_tables(target)]
            rows = client.count_rows(target, SRC_TABLE) if exists else -1
            print(f'[{db_type}] 目标库表存在: {exists} 行数: {rows}')
            if not ok or not exists or rows != 3:
                failed += 1

            # 还原后会话应已切回原库
            from core.sql_backup import current_schema
            print(f'[{db_type}] 还原后当前库:', current_schema(client))
        except Exception as e:
            failed += 1
            print(f'[{db_type}] 异常: {type(e).__name__}: {e}')
        finally:
            try:
                client.drop_table(schema, SRC_TABLE)
            except Exception:
                pass
            if created_db:
                try:
                    client.drop_database(DST_DB)
                except Exception:
                    pass
            if os.path.exists(script):
                os.remove(script)
            client.close()

    print(f"\n结果: {'全部通过' if failed == 0 else f'{failed} 项失败'}")
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
