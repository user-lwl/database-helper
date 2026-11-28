# -*- coding: utf-8 -*-
"""临时测试: 三库表结构读取与 ALTER TABLE 修改"""
import base64
import json
import os
import sys

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, root)

from cryptography.fernet import Fernet

from core.db_client import create_client

TABLE = 'OH_TEST_STRUCT'
COLUMNS = [
    {'name': 'C1', 'type': 'C', 'length': 20, 'decimal': 0},
    {'name': 'C2', 'type': 'N', 'length': 10, 'decimal': 0},
]

config = json.load(open(os.path.join(root, 'dist', 'config.json'), encoding='utf-8'))
cipher = Fernet(open(os.path.join(root, 'dist', '.key'), 'rb').read())


def qualified(client, schema, table):
    """构造完整表名

    参数:
        client: 客户端
        schema: 库/Schema
        table: 表名

    返回:
        str: 完整表名
    """
    if str(getattr(client, 'db_type', '')).lower() == 'sqlserver':
        return f"{client.quote(schema)}.{client.quote('dbo')}.{client.quote(table)}"
    return f"{client.quote(schema)}.{client.quote(table)}"


def drop_table(client, schema, table):
    """静默删除测试表"""
    cursor = None
    try:
        cursor = client.connection.cursor()
        cursor.execute(f"DROP TABLE {qualified(client, schema, table)}")
        client.connection.commit()
    except Exception:
        try:
            client.connection.rollback()
        except Exception:
            pass
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass


for conn in config.get('connections', []):
    info = dict(conn)
    try:
        info['password'] = cipher.decrypt(
            base64.b64decode(conn.get('password') or '')).decode()
    except Exception:
        info['password'] = ''

    db_type = info.get('db_type')
    client = create_client(info)
    ok, message = client.connect()
    if not ok:
        print(f"{db_type}: 连接失败 {message}", flush=True)
        continue

    schema = ''
    try:
        schemas = client.list_schemas()
        preferred = {'oracle': 'SYSTEM', 'mysql': 'nmykbc2025data',
                     'sqlserver': 'eidonline_nmg'}.get(db_type)
        schema = next((s for s in schemas if str(s).lower() == str(preferred).lower()),
                      schemas[0] if schemas else '')

        drop_table(client, schema, TABLE)
        ok, message = client.create_table(schema, TABLE, COLUMNS)
        if not ok:
            print(f"{db_type}: 建表失败 {message}", flush=True)
            continue

        structure = client.get_table_structure(schema, TABLE)
        print(f"{db_type}: 原结构 {[(c['name'], c['type'], c['length'], c['nullable']) for c in structure]}",
              flush=True)

        ok, message = client.alter_table(
            schema, TABLE,
            add_columns=[{'name': 'C3', 'type': 'C', 'length': 30,
                          'decimal': 0, 'nullable': True}],
            modify_columns=[{'name': 'C1', 'type': 'C', 'length': 50,
                             'decimal': 0, 'nullable': True}],
            drop_columns=['C2'])
        print(f"{db_type}: 修改 {'成功' if ok else '失败'} - {message}", flush=True)

        structure = client.get_table_structure(schema, TABLE)
        print(f"{db_type}: 新结构 {[(c['name'], c['type'], c['length']) for c in structure]}",
              flush=True)
    except Exception as e:
        print(f"{db_type}: 测试异常 {type(e).__name__}: {e}", flush=True)
    finally:
        drop_table(client, schema, TABLE)
        client.close()

print('测试结束', flush=True)
