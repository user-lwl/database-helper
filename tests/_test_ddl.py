# -*- coding: utf-8 -*-
"""库/表级 DDL 回归测试: 新建表、删除表、新建数据库、删除数据库

覆盖 Oracle / MySQL / SQL Server 三种连接, 使用临时对象并在结束时清理。
作者: user-lwl
时间: 2026-11-23 18:55
"""

import base64
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cryptography.fernet import Fernet

from core.db_client import create_client

TABLE = 'OH_TEST_DDL'
DATABASE = 'oh_test_ddl_db'

COLUMNS = [
    {'name': 'ID', 'type': 'N', 'length': 10, 'decimal': 0,
     'nullable': False},
    {'name': 'NAME', 'type': 'C', 'length': 30, 'decimal': 0,
     'nullable': True},
]


def load_connections():
    """读取配置并解密连接密码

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
    """选择测试使用的库/Schema

    参数:
        client: 数据库客户端

    返回:
        str: 库名/Schema 名
    """
    schemas = client.list_schemas()
    preferred = {'oracle': 'SYSTEM', 'mysql': 'nmykbc2025data',
                 'sqlserver': 'eidonline_nmg'}.get(client.db_type)
    for name in schemas:
        if preferred and str(name).lower() == str(preferred).lower():
            return name
    return schemas[0] if schemas else ''


def main():
    failed = 0

    for info in load_connections():
        db_type = info.get('db_type')
        client = create_client(info)
        ok, message = client.connect()
        print(f"\n=== {db_type} === 连接: {ok} {message}", flush=True)
        if not ok:
            failed += 1
            continue

        try:
            schema = pick_schema(client)
            print(f"[{db_type}] 测试库: {schema}", flush=True)

            # ---------- 建表 ----------
            client.drop_table(schema, TABLE)  # 清理历史残留
            ok, message = client.create_table(schema, TABLE, COLUMNS)
            print(f"[{db_type}] 新建表: {ok} {message}", flush=True)
            if not ok:
                failed += 1

            structure = client.get_table_structure(schema, TABLE) if ok else []
            names = [c['name'] for c in structure]
            nullable = {c['name']: c.get('nullable') for c in structure}
            if ok:
                good = 'ID' in names and 'NAME' in names
                print(f"[{db_type}] 读取结构: {names} 非空约束: {nullable.get('ID')}", flush=True)
                if not good:
                    failed += 1

            # ---------- 删表 ----------
            ok, message = client.drop_table(schema, TABLE)
            print(f"[{db_type}] 删除表: {ok} {message}", flush=True)
            if not ok:
                failed += 1
            else:
                exists = TABLE in [str(t).upper() for t in client.list_tables(schema)]
                print(f"[{db_type}] 删除后仍存在: {exists}", flush=True)
                if exists:
                    failed += 1

            # ---------- 库级 DDL ----------
            if not client.supports_database_ddl():
                ok, message = client.create_database(DATABASE)
                print(f"[{db_type}] 新建数据库应被拒绝: {ok} {message}", flush=True)
                if ok:
                    failed += 1
                continue

            client.drop_database(DATABASE)  # 清理历史残留
            ok, message = client.create_database(DATABASE)
            print(f"[{db_type}] 新建数据库: {ok} {message}", flush=True)
            if not ok:
                failed += 1

            exists = DATABASE in [str(s).lower() for s in client.list_schemas()]
            print(f"[{db_type}] 新库已出现: {exists}", flush=True)
            if not exists:
                failed += 1

            ok, message = client.drop_database(DATABASE)
            print(f"[{db_type}] 删除数据库: {ok} {message}", flush=True)
            if not ok:
                failed += 1
            else:
                exists = DATABASE in [str(s).lower() for s in client.list_schemas()]
                print(f"[{db_type}] 删除后仍存在: {exists}", flush=True)
                if exists:
                    failed += 1
        except Exception as e:
            failed += 1
            print(f"[{db_type}] 异常: {type(e).__name__}: {e}", flush=True)
        finally:
            try:
                client.drop_table(schema, TABLE)
            except Exception:
                pass
            client.close()

    print(f"\n结果: {'全部通过' if failed == 0 else f'{failed} 项失败'}", flush=True)
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
