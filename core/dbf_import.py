# -*- coding: utf-8 -*-
"""
DBF 导入模块
读取 DBF 文件结构与数据, 在目标库中创建表并分批写入;
字段名、类型、长度由导入对话框提供, 便于按目标库要求调整。
作者: user-lwl
时间: 2026-11-23 11:20
"""

import datetime
import os
import re
from decimal import Decimal

from core.exporter import DBF_ENCODINGS as _DBF_ENCODING_SPECS

# 每批写入行数
IMPORT_BATCH_SIZE = 500

# 导入时可选的文本编码: (dbf 代码页名, 界面显示名)
DBF_ENCODINGS = [(code, label) for code, _encoding, label in _DBF_ENCODING_SPECS]

# DBF 文件头第 29 字节(语言驱动标识) → dbf 代码页名, 只覆盖导入常见的几种
_LDID_CODEPAGES = {
    0x00: 'ascii',
    0x03: 'cp1252',
    0x4D: 'cp936',
    0x4F: 'cp950',
    0x57: 'cp1252',
    0xF0: 'utf8',
}

# 自动识别时最多采样多少字节的数据区内容
_ENCODING_SAMPLE_BYTES = 262144

# 校验编码时额外采样的文件末尾字节数（开头可能是纯 ASCII, 中文在后面）
_ENCODING_TAIL_BYTES = 4096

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


def _read_ldid(path):
    """读取 DBF 文件头第 29 字节（语言驱动标识）

    参数:
        path: DBF 文件路径

    返回:
        int: 标识字节; 文件过短或读取失败时返回 0x00
    """
    try:
        with open(path, 'rb') as f:
            head = f.read(32)
    except OSError:
        return 0x00
    return head[29] if len(head) > 29 else 0x00


def _read_text_sample(path, limit=_ENCODING_SAMPLE_BYTES):
    """取一段用于识别编码的文本字节（字段名 + 数据区开头）

    字段名也可能是中文, 必须一起采样, 否则中文列名的文件在识别阶段就会解码失败。

    参数:
        path: DBF 文件路径
        limit: 数据区最多读取的字节数

    返回:
        bytes: 文本样本; 文件不可读时返回空字节
    """
    try:
        with open(path, 'rb') as f:
            head = f.read(32)
            if len(head) < 32:
                return b''
            header_len = int.from_bytes(head[8:10], 'little')
            if header_len < 33:
                return b''

            # 字段描述区: 每 32 字节一个字段, 前 11 字节是字段名
            names = []
            f.seek(32)
            remain = header_len - 32
            while remain >= 32:
                block = f.read(32)
                if len(block) < 32:
                    break
                remain -= 32
                if block[0] == 0x0D:
                    # 0x0D 是描述区结束标记
                    break
                names.append(block[:11])

            f.seek(header_len)
            data = f.read(limit)
    except OSError:
        return b''
    return b''.join(names) + data


def _read_tail_sample(path, limit=_ENCODING_TAIL_BYTES):
    """取文件末尾一段数据用于编码校验

    部分文件开头全是编码 ASCII 的编号, 中文内容在后面, 只看开头会误判"能解码"。

    参数:
        path: DBF 文件路径
        limit: 最多读取的字节数

    返回:
        bytes: 末尾样本; 文件不可读或过短时返回空字节
    """
    try:
        with open(path, 'rb') as f:
            head = f.read(32)
            if len(head) < 32:
                return b''
            header_len = int.from_bytes(head[8:10], 'little')
            f.seek(0, os.SEEK_END)
            size = f.tell()
            if size <= header_len:
                return b''
            start = max(header_len, size - max(1, limit))
            f.seek(start)
            return f.read(size - start)
    except OSError:
        return b''


def _read_raw_field_names(path, codepage='cp936'):
    """直接读取文件头里的字段名描述

    每个字段描述占 32 字节, 前 11 字节是字段名; 某些第三方工具生成的 DBF
    用 dbf 库解析出来的字段名可能是空的或位置序号, 直接读原始描述才能拿到
    文件里真正写着的字段名, 避免导入后表头变成 1、2、3、4、5。

    参数:
        path: DBF 文件路径
        codepage: dbf 代码页名, 用于解码字段名

    返回:
        list: 字段名列表; 文件不可读时返回空列表
    """
    try:
        with open(path, 'rb') as f:
            head = f.read(32)
            if len(head) < 32:
                return []
            header_len = int.from_bytes(head[8:10], 'little')
            if header_len < 33:
                return []

            names = []
            f.seek(32)
            remain = header_len - 32
            while remain >= 32:
                block = f.read(32)
                if len(block) < 32:
                    break
                remain -= 32
                if block[0] == 0x0D:
                    # 0x0D 是描述区结束标记
                    break
                raw = block[:11].split(b'\x00')[0].strip()
                if not raw:
                    continue
                try:
                    text = raw.decode(codepage or 'cp936')
                except (UnicodeDecodeError, LookupError):
                    # 编码不对时按单字节兜底, 至少保留可读字符
                    text = raw.decode('latin-1')
                text = text.strip()
                if text:
                    names.append(text)
            return names
    except OSError:
        return []


def _looks_positional(names):
    """判断字段名是否只是位置序号（空名或纯数字）

    参数:
        names: 字段名列表

    返回:
        bool: True 表示字段名没有实际含义（如 1、2、3 或空）
    """
    if not names:
        return True
    for name in names:
        text = str(name or '').strip()
        if text and not text.isdigit():
            return False
    return True


def _unique_names(names):
    """补齐空字段名并保证不重名

    参数:
        names: 字段名列表

    返回:
        list: 处理后的字段名列表
    """
    result = []
    used = set()
    for index, name in enumerate(names or []):
        text = str(name or '').strip() or f"COL{index + 1}"
        candidate = text
        counter = 2
        while candidate.lower() in used:
            candidate = f"{text}_{counter}"
            counter += 1
        used.add(candidate.lower())
        result.append(candidate)
    return result


def _resolve_field_names(path, dbf_names, codepage):
    """确定最终使用的字段名（文件头原始名优先于 dbf 库解析结果）

    参数:
        path: DBF 文件路径
        dbf_names: dbf 库解析出的字段名
        codepage: dbf 代码页名

    返回:
        list: 字段名列表
    """
    names = [str(name or '') for name in (dbf_names or [])]
    raw = _read_raw_field_names(path, codepage)

    if raw and len(raw) == len(names):
        if _looks_positional(names) and not _looks_positional(raw):
            # dbf 库给的是空名/序号: 用文件里真实写着的字段名
            names = raw
        else:
            # 个别名字为空时用原始描述补齐
            names = [name or raw[index] for index, name in enumerate(names)]
    elif raw and not names:
        names = raw

    return _unique_names(names)


def detect_dbf_encoding(path):
    """识别 DBF 文件的文本编码, 供导入对话框自动填入

    识别顺序:
        1. 文件头声明了有效代码页且样本能正常解码 → 用声明的代码页;
        2. 文件头为 0x00/未知 → 样本是纯 ASCII 用 ascii, 否则先试 UTF-8 再试 GBK;
        3. 都识别不出时按 GBK 处理（简体中文场景最常见）。

    参数:
        path: DBF 文件路径

    返回:
        str: dbf 代码页名（ascii / utf8 / cp936 / cp1252 / cp950）
    """
    declared = _LDID_CODEPAGES.get(_read_ldid(path))
    sample = _read_text_sample(path)

    if not sample:
        return declared or 'cp936'
    if all(byte < 0x80 for byte in sample):
        # 纯 ASCII 内容任何单字节编码都能读, 优先用文件声明的代码页
        return declared or 'ascii'
    if declared and declared != 'ascii':
        try:
            sample.decode(declared)
            return declared
        except (UnicodeDecodeError, LookupError):
            pass

    # 文件头没有有效声明: UTF-8 校验严格, 先试它; 再试覆盖面更宽的 GBK
    try:
        sample.decode('utf-8')
        return 'utf8'
    except UnicodeDecodeError:
        pass
    try:
        sample.decode('cp936')
        return 'cp936'
    except UnicodeDecodeError:
        pass
    return declared or 'cp936'


def _bytes_decodable(data, codepage):
    """校验一段字节能否按指定编码解码（容忍采样边界截断的多字节字符）

    采样可能从某个多字节字符中间开始或结束, 首尾各允许丢掉最多 3 个字节再判定。

    参数:
        data: 待校验的字节
        codepage: dbf 代码页名

    返回:
        bool: 能否解码
    """
    if not data:
        return True
    encoding = codepage or 'ascii'
    length = len(data)
    for start_trim in range(0, 4):
        if start_trim >= length:
            break
        for end_trim in range(0, 4):
            end = length - end_trim
            if end <= start_trim:
                continue
            try:
                data[start_trim:end].decode(encoding)
                return True
            except (UnicodeDecodeError, LookupError):
                continue
    return False


def dbf_sample_decodable(path, codepage):
    """检查文件内容能否按指定编码解码

    字段名是 ASCII 但数据是中文时, 只读结构不会报错, 必须校验数据样本
    才能提前发现"编码选错", 供导入对话框切换编码时即时提示。
    开头可能是纯 ASCII 的编号, 中文内容在后面, 因此同时校验文件末尾。

    参数:
        path: DBF 文件路径
        codepage: dbf 代码页名

    返回:
        bool: 能否解码; 文件不可读时按可解码处理, 交给后续流程报错
    """
    sample = _read_text_sample(path)
    if sample and not _bytes_decodable(sample, codepage):
        return False

    tail = _read_tail_sample(path)
    if tail and not _bytes_decodable(tail, codepage):
        return False
    return True


def _open_dbf(path, codepage=None):
    """按指定编码打开 DBF 表

    参数:
        path: DBF 文件路径
        codepage: dbf 代码页名; None 表示按文件头声明的代码页

    返回:
        dbf.Table: 已打开的 DBF 表对象

    异常:
        RuntimeError: 缺少 dbf 库时抛出
    """
    try:
        import dbf
    except ImportError:
        raise RuntimeError("缺少 dbf 库, 无法读取 DBF 文件")
    table = dbf.Table(path, codepage=codepage) if codepage else dbf.Table(path)
    table.open()
    return table


def read_dbf_fields(path, codepage=None):
    """读取 DBF 字段结构

    字段名以文件头原始描述为准: dbf 库个别情况下会给出空名或位置序号,
    直接用会让导入后的表头变成 1、2、3、4、5。

    参数:
        path: DBF 文件路径
        codepage: dbf 代码页名; None 表示按文件头声明的代码页

    返回:
        list: [{'name','db_type','type','length','decimal'}, ...]

    异常:
        RuntimeError: 文件无法读取时抛出
    """
    table = None
    try:
        table = _open_dbf(path, codepage)
        names = _resolve_field_names(path, list(table.field_names), codepage)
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
        else:
            # 名称统一取解析后的结果, 保证与建表字段一一对应
            for field, name in zip(fields, names):
                field['name'] = name

        return fields
    except RuntimeError:
        raise
    except Exception as e:
        raise RuntimeError(f"读取 DBF 结构失败: {e}")
    finally:
        if table is not None:
            try:
                table.close()
            except Exception:
                pass


def count_dbf_records(path, codepage=None):
    """统计 DBF 记录数

    参数:
        path: DBF 文件路径
        codepage: dbf 代码页名; None 表示按文件头声明的代码页

    返回:
        int: 记录数（读取失败返回 0）
    """
    table = None
    try:
        table = _open_dbf(path, codepage)
        return len(table)
    except Exception:
        return 0
    finally:
        if table is not None:
            try:
                table.close()
            except Exception:
                pass


def read_dbf_preview(path, limit=10, codepage=None):
    """读取前若干行用于预览

    参数:
        path: DBF 文件路径
        limit: 最大行数
        codepage: dbf 代码页名; None 表示按文件头声明的代码页

    返回:
        list: 行列表（原始值）
    """
    table = None
    try:
        table = _open_dbf(path, codepage)
        total_fields = len(table.field_names)
        rows = []
        for index, record in enumerate(table):
            if index >= limit:
                break
            rows.append([record[i] for i in range(total_fields)])
        return rows
    except Exception:
        return []
    finally:
        if table is not None:
            try:
                table.close()
            except Exception:
                pass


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


def iter_dbf_batches(path, batch_size=IMPORT_BATCH_SIZE, codepage=None):
    """按批读取 DBF 数据

    参数:
        path: DBF 文件路径
        batch_size: 每批行数
        codepage: dbf 代码页名; None 表示按文件头声明的代码页

    返回:
        generator: 每批为 (值元组列表)
    """
    table = _open_dbf(path, codepage)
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
               batch_size=IMPORT_BATCH_SIZE, codepage=None):
    """把 DBF 文件导入为目标库中的一张表

    参数:
        client: 已连接的数据库客户端
        schema: 目标库/Schema
        table: 目标表名
        fields: 目标字段定义 [{'name','type','length','decimal'}, ...]
        path: DBF 文件路径
        progress_cb: 进度回调 (已写入行数, 总行数, 文本)
        batch_size: 每批写入行数
        codepage: dbf 代码页名; None 表示按文件头声明的代码页

    返回:
        tuple: (是否成功, 提示信息)
    """
    if not fields:
        return False, "没有可导入的字段"

    ok, message = client.create_table(schema, table, fields)
    if not ok:
        return False, message

    total = count_dbf_records(path, codepage)
    written = 0
    try:
        for batch in iter_dbf_batches(path, batch_size, codepage):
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
    except UnicodeDecodeError as e:
        return False, (f"导入中断（已写入 {written} 行）: 按当前编码无法解码文件内容, "
                       f"请在导入窗口更换「编码」后重试（{e}）")
    except Exception as e:
        return False, f"导入中断（已写入 {written} 行）: {e}"

    return True, f"已导入 {written} 行到 {schema}.{table}"
