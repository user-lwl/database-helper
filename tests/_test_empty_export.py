# -*- coding: utf-8 -*-
"""空表导出回归测试: 空表也应能导出 DBF / XLSX（只有字段结构）

作者: user-lwl
时间: 2026-11-23 19:05
"""

import base64
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cryptography.fernet import Fernet

from core.db_client import create_client
from core.exporter import FORMAT_DBF, FORMAT_XLSX, export_table, suggest_dbf_fields

TABLE = 'OH_TEST_EMPTY'
OUT_DIR = os.path.join(ROOT, 'tests', 'screenshots')

COLUMNS = [
    {'name': 'ID', 'type': 'N', 'length': 10, 'decimal': 0, 'nullable': False},
    {'name': 'NAME', 'type': 'C', 'length': 30, 'decimal': 0, 'nullable': True},
]


def load_mysql_conn():
    """读取 MySQL 连接配置

    返回:
        dict: 连接信息
    """
    config = json.load(open(os.path.join(ROOT, 'dist', 'config.json'), encoding='utf-8'))
    cipher = Fernet(open(os.path.join(ROOT, 'dist', '.key'), 'rb').read())
    conn = next(c for c in config['connections'] if c.get('db_type') == 'mysql')
    info = dict(conn)
    info['password'] = cipher.decrypt(base64.b64decode(conn.get('password') or '')).decode()
    return info


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    info = load_mysql_conn()
    client = create_client(info)
    ok, message = client.connect()
    print('连接:', ok, message)
    if not ok:
        return 1

    schema = 'nmykbc2025data'
    failed = 0
    try:
        client.drop_table(schema, TABLE)
        ok, message = client.create_table(schema, TABLE, COLUMNS)
        print('建空表:', ok, message)
        if not ok:
            return 1
        print('行数:', client.count_rows(schema, TABLE))

        columns = client.get_columns(schema, TABLE)
        dbf_fields = suggest_dbf_fields(columns)

        dbf_path = os.path.join(OUT_DIR, '_empty.dbf')
        ok, message = export_table(client, schema, TABLE, dbf_path, FORMAT_DBF,
                                   dbf_fields=dbf_fields)
        print('DBF 导出:', ok, message)
        if not ok:
            failed += 1
        else:
            import dbf
            table = dbf.Table(dbf_path, codepage='cp936')
            table.open()
            try:
                print('DBF 字段:', table.field_names, '记录数:', len(table))
                if len(table) != 0 or not table.field_names:
                    failed += 1
            finally:
                table.close()

        xlsx_path = os.path.join(OUT_DIR, '_empty.xlsx')
        ok, message = export_table(client, schema, TABLE, xlsx_path, FORMAT_XLSX)
        print('XLSX 导出:', ok, message)
        if not ok:
            failed += 1
        else:
            from openpyxl import load_workbook
            book = load_workbook(xlsx_path)
            sheet = book.active
            header = [cell.value for cell in next(sheet.iter_rows(max_row=1))]
            print('XLSX 表头:', header, '最大行:', sheet.max_row)
            if not header or sheet.max_row != 1:
                failed += 1
            book.close()
    finally:
        client.drop_table(schema, TABLE)
        client.close()

    print('结果:', '全部通过' if failed == 0 else f'{failed} 项失败')
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
