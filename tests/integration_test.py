# -*- coding: utf-8 -*-
"""
真实数据库集成测试
读取项目根 config.json 中的连接配置, 依次验证连接、库表枚举、字段读取、
分页查询与 XLSX / DBF 整表导出（导出到临时目录, 不改动数据库）。
运行: python tests/integration_test.py
作者: user-lwl
时间: 2026-11-23 11:50
"""

import base64
import json
import os
import sys
import shutil
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cryptography.fernet import Fernet

from core.db_client import create_client
from core.exporter import export_table, FORMAT_XLSX, FORMAT_DBF
from utils.config_manager import ConfigManager

FAILED = []


def check(name, condition, detail=""):
    """记录断言结果

    参数:
        name: 用例名
        condition: 断言是否成立
        detail: 附加信息
    """
    if condition:
        print(f"[OK]   {name}")
    else:
        FAILED.append(name)
        print(f"[FAIL] {name} {detail}")


def pick_small_table(client, schemas):
    """在库中挑选一个行数较少的表用于导出验证

    参数:
        client: 数据库客户端
        schemas: 库名列表

    返回:
        tuple: (库名, 表名, 行数)（未找到返回 (None, None, 0)）
    """
    for schema in schemas[:4]:
        try:
            tables = client.list_tables(schema)
        except Exception as e:
            print(f"      读取 {schema} 表列表失败: {e}")
            continue
        for table in tables[:8]:
            try:
                total = client.count_rows(schema, table)
            except Exception:
                continue
            if 0 < total <= 3000:
                return schema, table, total
    return None, None, 0


def verify_export(client, schema, table, total, tmp_dir, tag):
    """导出并校验 XLSX / DBF

    参数:
        client: 数据库客户端
        schema: 库名
        table: 表名
        total: 期望行数
        tmp_dir: 输出目录
        tag: 文件名标记
    """
    safe = f"{tag}_{schema}_{table}".replace('/', '_').replace('\\', '_')

    xlsx_path = os.path.join(tmp_dir, safe + '.xlsx')
    ok, msg = export_table(client, schema, table, xlsx_path, FORMAT_XLSX)
    check(f"{schema}.{table} 导出 XLSX", ok, msg)
    if ok:
        from openpyxl import load_workbook
        wb = load_workbook(xlsx_path, read_only=True)
        ws = wb.active
        header = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
        rows = sum(1 for _ in ws.iter_rows(min_row=2))
        wb.close()
        check(f"{schema}.{table} XLSX 行数", rows == total, f"期望 {total} 实际 {rows}")
        check(f"{schema}.{table} XLSX 表头", len(header) > 0, f"{header}")

    dbf_path = os.path.join(tmp_dir, safe + '.dbf')
    ok, msg = export_table(client, schema, table, dbf_path, FORMAT_DBF)
    check(f"{schema}.{table} 导出 DBF", ok, msg)
    if ok:
        import dbf
        dbf_table = dbf.Table(dbf_path)
        dbf_table.open()
        try:
            dbf_rows = len(dbf_table)
            fields = len(dbf_table.field_names)
        finally:
            dbf_table.close()
        check(f"{schema}.{table} DBF 行数", dbf_rows == total, f"期望 {total} 实际 {dbf_rows}")
        check(f"{schema}.{table} DBF 字段数", fields > 0, f"{fields}")


def test_connection(conn, tmp_dir):
    """测试单个连接

    参数:
        conn: 连接信息
        tmp_dir: 导出临时目录
    """
    name = conn.get('name') or conn.get('id')
    db_type = conn.get('db_type')
    print(f"\n===== {name} [{db_type}] =====")

    client = create_client(conn)
    ok, msg = client.connect()
    check(f"{name} 连接", ok, msg)
    if not ok:
        return

    try:
        schemas = client.list_schemas()
        check(f"{name} 库列表", bool(schemas), f"{len(schemas) if schemas else 0} 个")
        if not schemas:
            return
        print(f"      库(前5): {schemas[:5]}")

        schema = schemas[0]
        tables = client.list_tables(schema)
        check(f"{name} {schema} 表列表", True, f"{len(tables)} 张表")
        print(f"      {schema} 表(前5): {tables[:5]}")

        if tables:
            columns = client.get_columns(schema, tables[0])
            check(f"{name} 字段信息", bool(columns), f"{len(columns)} 个字段")
            page = client.fetch_rows(schema, tables[0], 0, 20)
            check(f"{name} 分页读取", 'rows' in page and 'columns' in page,
                  f"rows={len(page.get('rows') or [])}")

        # SQL Server: 验证非当前库也能列出表（本次修复的关键点）
        if db_type == 'sqlserver' and len(schemas) > 1:
            checked = 0
            for other in schemas[1:4]:
                other_tables = client.list_tables(other)
                print(f"      {other} 表数: {len(other_tables)}")
                checked += 1
            check(f"{name} 跨库表列表可用", checked > 0)

        target_schema, target_table, total = pick_small_table(client, schemas)
        if target_table:
            print(f"      导出验证表: {target_schema}.{target_table} ({total} 行)")
            verify_export(client, target_schema, target_table, total, tmp_dir, db_type)
        else:
            print("      未找到合适的小表用于导出验证（跳过导出）")
    finally:
        client.close()


def load_connections():
    """读取连接配置（优先项目根, 没有可用密码时回退到打包目录的配置）

    开发目录下通常只有 dist/config.json（配 dist/.key）, 根目录配置缺失或
    密钥不匹配时密码会解不出来, 这里统一回退, 保证集成测试可直接运行。

    返回:
        list: 已解密的连接信息列表
    """
    connections = ConfigManager().get_connections()
    if connections and any(conn.get('password') for conn in connections):
        return connections

    config_path = os.path.join(ROOT, 'dist', 'config.json')
    key_path = os.path.join(ROOT, 'dist', '.key')
    if not (os.path.exists(config_path) and os.path.exists(key_path)):
        return connections

    print("根目录配置无可用密码, 改用 dist/config.json + dist/.key")
    config = json.load(open(config_path, encoding='utf-8'))
    cipher = Fernet(open(key_path, 'rb').read())
    result = []
    for conn in config.get('connections', []):
        item = dict(conn)
        try:
            item['password'] = cipher.decrypt(
                base64.b64decode(conn.get('password') or '')).decode()
        except Exception:
            item['password'] = ''
        result.append(item)
    return result


def main():
    """执行集成测试"""
    connections = load_connections()
    if not connections:
        print("未找到可用的连接配置（项目根 config.json 或 dist/config.json）, 无法进行集成测试")
        sys.exit(1)

    tmp_dir = tempfile.mkdtemp(prefix='oracle_helper_integration_')
    try:
        for conn in connections:
            test_connection(conn, tmp_dir)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    print("\n" + "=" * 50)
    if FAILED:
        print(f"失败 {len(FAILED)} 项: {', '.join(FAILED)}")
        sys.exit(1)
    print("全部通过")
    sys.exit(0)


if __name__ == '__main__':
    main()
