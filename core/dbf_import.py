# -*- coding: utf-8 -*-
"""
DBF 导入模块
读取 DBF 文件结构与数据, 在目标库中创建表并分批写入;
字段名、类型、长度由导入对话框提供, 便于按目标库要求调整。
作者: user-lwl
时间: 2026-11-23 11:20
"""

import datetime
import re
from decimal import Decimal

# 每批写入行数
IMPORT_BATCH_SIZE = 500

# DBF 字段定义文本, 如 NAME C(20) / AMOUNT N(10,2) / BIRTH D
_FIELD_DEF_RE = re.compile(
    r'^\s*(\S+)\s+([CNDLMF])(?:\s*\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\))?\s*$')

# DBF 类型映射到统一的导入类型（C 字符 / N 数值 / D 日期 / L 逻辑）
_DBF_TYPE_MAP = {
    'C': 'C',
    'N': 'N',
    'F': 'N',
    'D': 'D',
    'L': 'L',
    'M': 'C',
}


def read_dbf_fields(path):
    """读取 DBF 字段结构

    参数:
        path: DBF 文件路径

    返回:
        list: [{'name','db_type','type','length','decimal'}, ...]

    异常:
        RuntimeError: 文件无法读取时抛出
    """
    try:
        import dbf
    except ImportError:
        raise RuntimeError("缺少 dbf 库, 无法读取 DBF 文件")

    table = None
    try:
        table = dbf.Table(path)
        table.open()
        names = list(table.field_names)
        fields = []

        for item in table.structure():
            text = (item or '').strip()
            if not text:
                continue
            match = _FIELD_DEF_RE.match(text)
            if not match:
                continue
            name, type_char, length, decimal = match.groups()
            length = int(length) if length else 0
            decimal = int(decimal) if decimal else 0
            fields.append({
                'name': name,
                'db_type': f"{type_char}({length},{decimal})" if type_char == 'N'
                           else (f"{type_char}({length})" if length else type_char),
                'type': _DBF_TYPE_MAP.get(type_char.upper(), 'C'),
                'length': length or (1 if type_char.upper() == 'L' else 8 if type_char.upper() == 'D' else 100),
                'decimal': decimal,
            })

        # 结构串解析数量与字段名不一致时, 用字段名兜底为字符型
        if len(fields) != len(names):
            fields = [{
                'name': name,
                'db_type': 'C',
                'type': 'C',
                'length': 100,
                'decimal': 0,
            } for name in names]

        return fields
    except Exception as e:
        raise RuntimeError(f"读取 DBF 结构失败: {e}")
    finally:
        if table is not None:
            try:
                table.close()
            except Exception:
                pass


def count_dbf_records(path):
    """统计 DBF 记录数

    参数:
        path: DBF 文件路径

    返回:
        int: 记录数（读取失败返回 0）
    """
    try:
        import dbf
        table = dbf.Table(path)
        table.open()
        try:
            return len(table)
        finally:
            table.close()
    except Exception:
        return 0


def read_dbf_preview(path, limit=10):
    """读取前若干行用于预览

    参数:
        path: DBF 文件路径
        limit: 最大行数

    返回:
        list: 行列表（原始值）
    """
    try:
        import dbf
        table = dbf.Table(path)
        table.open()
        try:
            total_fields = len(table.field_names)
            rows = []
            for index, record in enumerate(table):
                if index >= limit:
                    break
                rows.append([record[i] for i in range(total_fields)])
            return rows
        finally:
            table.close()
    except Exception:
        return []


def convert_value(value, field_type):
    """把 DBF 值转换为目标字段类型可写入的值

    参数:
        value: DBF 原始值
        field_type: 目标类型（C / N / D / L）

    返回:
        转换后的值
    """
    if value is None:
        return None

    field_type = str(field_type or 'C').upper()

    if field_type == 'C':
        text = value if isinstance(value, str) else str(value)
        return text.rstrip()

    if field_type == 'N':
        if isinstance(value, bool):
            return 1 if value else 0
        if isinstance(value, (int, float, Decimal)):
            return value
        text = str(value).strip()
        if not text:
            return None
        try:
            return Decimal(text)
        except Exception:
            return None

    if field_type == 'D':
        if isinstance(value, datetime.datetime):
            return value.date()
        if isinstance(value, datetime.date):
            return value
        text = str(value).strip()
        for fmt in ('%Y%m%d', '%Y-%m-%d', '%Y/%m/%d'):
            try:
                return datetime.datetime.strptime(text, fmt).date()
            except ValueError:
                continue
        return None

    if field_type == 'L':
        if isinstance(value, str):
            return value.strip().upper() in ('T', 'Y', '1', 'TRUE', '是')
        return bool(value)

    return value


def iter_dbf_batches(path, batch_size=IMPORT_BATCH_SIZE):
    """按批读取 DBF 数据

    参数:
        path: DBF 文件路径
        batch_size: 每批行数

    返回:
        generator: 每批为 (值元组列表)
    """
    import dbf

    table = dbf.Table(path)
    table.open()
    try:
        total_fields = len(table.field_names)
        batch = []
        for record in table:
            batch.append(tuple(record[i] for i in range(total_fields)))
            if len(batch) >= batch_size:
                yield batch
                batch = []
        if batch:
            yield batch
    finally:
        table.close()


def import_dbf(client, schema, table, fields, path, progress_cb=None,
               batch_size=IMPORT_BATCH_SIZE):
    """把 DBF 文件导入为目标库中的一张表

    参数:
        client: 已连接的数据库客户端
        schema: 目标库/Schema
        table: 目标表名
        fields: 目标字段定义 [{'name','type','length','decimal'}, ...]
        path: DBF 文件路径
        progress_cb: 进度回调 (已写入行数, 总行数, 文本)
        batch_size: 每批写入行数

    返回:
        tuple: (是否成功, 提示信息)
    """
    if not fields:
        return False, "没有可导入的字段"

    ok, message = client.create_table(schema, table, fields)
    if not ok:
        return False, message

    total = count_dbf_records(path)
    written = 0
    try:
        for batch in iter_dbf_batches(path, batch_size):
            rows = []
            for record in batch:
                row = []
                for index, field in enumerate(fields):
                    value = record[index] if index < len(record) else None
                    row.append(convert_value(value, field['type']))
                rows.append(row)

            ok, message = client.insert_rows(schema, table, fields, rows)
            if not ok:
                return False, f"已写入 {written} 行后失败: {message}"
            written += len(rows)
            if progress_cb:
                progress_cb(written, total, "正在导入数据")
    except Exception as e:
        return False, f"导入中断（已写入 {written} 行）: {e}"

    return True, f"已导入 {written} 行到 {schema}.{table}"
