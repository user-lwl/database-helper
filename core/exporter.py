# -*- coding: utf-8 -*-
"""
表数据导出模块
支持把整表数据流式导出为 XLSX（Excel）或 DBF（dBase III / GBK）。
数据按批读取、边读边写, 避免大表一次性载入内存；进度回调统一为
(written, total, 阶段说明), 便于界面显示百分比进度条。
作者: user-lwl
时间: 2026-11-23 09:20
"""

import os
import re
import datetime
from decimal import Decimal

# 导出格式常量
FORMAT_XLSX = "xlsx"
FORMAT_DBF = "dbf"

# 导出格式显示名
FORMAT_LABELS = {
    FORMAT_XLSX: "Excel 工作簿 (*.xlsx)",
    FORMAT_DBF: "dBase 表文件 (*.dbf)",
}

# 每批读取行数
BATCH_SIZE = 2000

# DBF 单字段最大字符数（dBase III 限制）
DBF_MAX_CHARS = 254

# DBF 单表最大字段数（dBase III 限制）
DBF_MAX_FIELDS = 128

# DBF 单条记录最大字节数（预留余量, 避免库层报记录过长）
DBF_MAX_RECORD_BYTES = 3800

# DBF 可选文本编码: (dbf 代码页名, Python 编码名, 界面显示名)
DBF_ENCODINGS = [
    ('cp936', 'gbk', 'GBK（简体中文）'),
    ('utf8', 'utf-8', 'UTF-8'),
    ('ascii', 'ascii', 'ASCII'),
    ('cp1252', 'cp1252', '西文（cp1252）'),
    ('cp950', 'big5', 'Big5（繁体中文）'),
]

# DBF 默认编码: 简体中文场景最常用
DBF_DEFAULT_CODEPAGE = 'cp936'


def dbf_encoding_names(codepage):
    """把 dbf 代码页名转换为 (代码页名, Python 编码名)

    参数:
        codepage: dbf 代码页名（cp936 / utf8 / ascii / cp1252 / cp950）

    返回:
        tuple: (代码页名, Python 编码名); 未知代码页按默认 GBK 处理
    """
    for code, encoding, _label in DBF_ENCODINGS:
        if code == codepage:
            return code, encoding
    return DBF_DEFAULT_CODEPAGE, 'gbk'


# 字段类型中的长度声明, 如 VARCHAR2(100) / DECIMAL(20,6)
_TEXT_LEN_RE = re.compile(r'\(\s*(\d+)\s*(?:,\s*\d+\s*)?\)')


def export_table(client, schema, table, file_path, fmt, progress_cb=None, batch_size=BATCH_SIZE,
                 dbf_fields=None, selected_columns=None, dbf_codepage=None):
    """把整表数据流式导出为指定格式

    参数:
        client: 数据库客户端（BaseClient 实例）
        schema: 库名或 Schema 名
        table: 表名
        file_path: 保存路径
        fmt: 导出格式（xlsx / dbf）
        progress_cb: 进度回调 (已处理行数, 总行数, 阶段说明)
        batch_size: 每批读取行数
        dbf_fields: DBF 字段配置（由导出对话框传入, None 表示按表结构自动推断）
        selected_columns: 只导出这些源字段（按传入顺序; None 表示导出全部字段,
                          空列表表示一个字段都没选, 直接报错）
        dbf_codepage: DBF 文本编码的代码页名（cp936 / utf8 / ascii / cp1252 / cp950,
                      None 表示用默认 GBK）

    返回:
        tuple: (是否成功, 提示信息)
    """
    if fmt not in (FORMAT_XLSX, FORMAT_DBF):
        return False, f"不支持的导出格式: {fmt}"

    try:
        total = client.count_rows(schema, table)
        columns = client.get_columns(schema, table)
    except Exception as e:
        return False, f"读取表结构失败: {e}"

    if not columns:
        return False, "没有可导出的字段"

    # 按用户勾选的字段过滤列定义, 同时得到行内取值用的列下标
    columns, indices = _select_columns(columns, selected_columns)
    if not columns:
        return False, "没有选择要导出的字段"

    try:
        if fmt == FORMAT_XLSX:
            return _export_xlsx_stream(client, schema, table, columns, total,
                                       file_path, progress_cb, batch_size, indices)
        return _export_dbf_stream(client, schema, table, columns, total,
                                  file_path, progress_cb, batch_size, dbf_fields, indices,
                                  dbf_codepage)
    except PermissionError:
        return False, "文件被占用或无写入权限，请关闭目标文件后重试"
    except Exception as e:
        return False, f"导出失败: {e}"


def _select_columns(columns, selected_columns):
    """按勾选的字段名过滤列定义, 并返回行内取值用的下标

    字段名按表结构里的原名精确匹配; 顺序以用户传入的顺序为准,
    这样 DBF 字段配置与取值下标始终一一对应。

    参数:
        columns: 表字段定义列表
        selected_columns: 勾选的源字段名列表（None 表示全部）

    返回:
        tuple: (过滤后的列定义列表, 列下标列表或 None)
    """
    if selected_columns is None:
        return list(columns), None

    name_to_index = {}
    for index, column in enumerate(columns):
        name_to_index.setdefault(str(column.get('name', '')), index)

    selected = []
    indices = []
    for name in selected_columns:
        index = name_to_index.get(str(name))
        if index is None:
            continue
        selected.append(columns[index])
        indices.append(index)
    return selected, indices


def _export_xlsx_stream(client, schema, table, columns, total, file_path, progress_cb, batch_size,
                        indices=None):
    """流式导出 XLSX（write_only 模式, 内存占用低）

    参数:
        client: 数据库客户端
        schema: 库名
        table: 表名
        columns: 列定义（已按勾选字段过滤）
        total: 总行数
        file_path: 输出路径
        progress_cb: 进度回调
        batch_size: 每批行数
        indices: 行内取值用的列下标（None 表示按原顺序全取）

    返回:
        tuple: (是否成功, 提示信息)
    """
    try:
        from openpyxl import Workbook
        from openpyxl.cell import WriteOnlyCell
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
    except ImportError:
        return False, "缺少 openpyxl 库，无法导出 XLSX"

    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet(_safe_sheet_name(table))

    # 列宽按字段名与类型粗略估算（write_only 模式无法事后自适应）
    for idx, col in enumerate(columns, start=1):
        type_text = str(col.get('type', '')).upper()
        width = 18 if any(k in type_text for k in ('CHAR', 'TEXT', 'CLOB')) else 12
        sheet.column_dimensions[get_column_letter(idx)].width = width

    # 表头
    header_cells = []
    for col in columns:
        cell = WriteOnlyCell(sheet, value=str(col.get('name', '')))
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="2563EB")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        header_cells.append(cell)
    sheet.append(header_cells)

    max_rows = 1048576 - 1
    written = 0
    truncated = False

    for page_rows, _columns_read in _iter_rows(client, schema, table, batch_size, indices):
        for row in page_rows:
            if written >= max_rows:
                truncated = True
                break
            sheet.append([_to_excel_value(v) for v in row])
            written += 1
        if progress_cb:
            progress_cb(min(written, total) if total else written, total, "正在写入 Excel")
        if truncated:
            break

    try:
        sheet.freeze_panes = "A2"
    except Exception:
        # write_only 模式下个别版本不支持冻结窗格, 忽略即可
        pass

    workbook.save(file_path)

    msg = f"已导出 {written} 行到 {file_path}"
    if truncated:
        msg += "（超过 Excel 单表行数上限，已截断）"
    return True, msg


def _export_dbf_stream(client, schema, table, columns, total, file_path, progress_cb, batch_size,
                       dbf_fields=None, indices=None, codepage=None):
    """流式导出 DBF（dBase III, 编码可选, 默认 GBK）

    字段宽度按"字节数"计算（中文字符占 2 字节），避免 dbf 报
    "tried to store N bytes in M byte field"。
    传入 dbf_fields 时直接使用用户在导出对话框里确认的字段定义。

    参数:
        client: 数据库客户端
        schema: 库名
        table: 表名
        columns: 列定义（已按勾选字段过滤）
        total: 总行数
        file_path: 输出路径
        progress_cb: 进度回调
        batch_size: 每批行数
        dbf_fields: 自定义字段配置（None 表示自动推断）
        indices: 行内取值用的列下标（None 表示按原顺序全取）
        codepage: dbf 代码页名（None 表示默认 GBK）

    返回:
        tuple: (是否成功, 提示信息)
    """
    try:
        import dbf
    except ImportError:
        return False, "缺少 dbf 库，无法导出 DBF"

    codepage, encoding = dbf_encoding_names(codepage)
    pages = _iter_rows(client, schema, table, batch_size, indices)
    first_rows = []
    try:
        first_rows, _cols = next(pages)
    except StopIteration:
        first_rows = []
    except Exception as e:
        return False, f"读取表数据失败: {e}"

    if dbf_fields:
        field_specs, field_types, field_notes = build_dbf_specs(dbf_fields)
    else:
        # 用字段类型声明 + 首批数据共同推断字段宽度
        field_specs, field_types, field_notes = _build_dbf_fields(columns, first_rows, encoding)

    # 覆盖导出: dbf 打开已存在的同名文件会沿用旧结构, 故先删除
    if os.path.exists(file_path):
        try:
            os.remove(file_path)
        except PermissionError:
            raise PermissionError(file_path)
        except OSError as e:
            return False, f"无法覆盖目标文件: {e}"

    table_file = dbf.Table(file_path, ";".join(field_specs), codepage=codepage)
    table_file.open(mode=dbf.READ_WRITE)

    written = 0
    skipped = 0
    clipped = 0
    try:
        for row in _chain(first_rows, pages):
            record = []
            for col_idx, spec in enumerate(field_specs):
                value = row[col_idx] if col_idx < len(row) else None
                record.append(_to_dbf_value(value, spec, field_types[col_idx], encoding))
            try:
                table_file.append(tuple(record))
            except Exception:
                # 兜底: 文本按字节裁剪后再试一次
                record = [_clip_record_value(v, field_specs[i], field_types[i], encoding)
                          for i, v in enumerate(record)]
                try:
                    table_file.append(tuple(record))
                    clipped += 1
                except Exception:
                    skipped += 1
                    continue
            written += 1
            if progress_cb and (written % 200 == 0):
                progress_cb(min(written, total) if total else written, total, "正在写入 DBF")
    finally:
        table_file.close()

    if progress_cb:
        progress_cb(min(written, total) if total else written, total, "正在写入 DBF")

    msg = f"已导出 {written} 行到 {file_path}"
    notes = list(field_notes)
    if clipped:
        notes.append(f"{clipped} 行超长内容已截断")
    if skipped:
        notes.append(f"{skipped} 行因数据异常被跳过")
    if notes:
        msg += "（" + "，".join(notes) + "）"
    return True, msg


def _iter_rows(client, schema, table, batch_size, indices=None):
    """分批读取表数据

    参数:
        client: 数据库客户端
        schema: 库名
        table: 表名
        batch_size: 每批行数
        indices: 只保留这些下标的列值（None 表示整行原样返回）

    返回:
        generator: (行列表, 列定义) 的迭代器
    """
    offset = 0
    while True:
        page = client.fetch_rows(schema, table, offset, batch_size)
        rows = page.get('rows') or []
        if not rows:
            break
        if indices is not None:
            rows = [[row[i] if i < len(row) else None for i in indices] for row in rows]
        yield rows, page.get('columns')
        offset += len(rows)
        if len(rows) < batch_size:
            break


def _chain(first_rows, pages):
    """把首批数据与后续批次串成一个迭代器

    参数:
        first_rows: 首批行
        pages: 后续批次迭代器

    返回:
        generator: 逐行迭代
    """
    for row in first_rows:
        yield row
    for rows, _cols in pages:
        for row in rows:
            yield row


# ==================== DBF 字段定义 ====================
# DBF 字段类型显示名（导出对话框下拉框使用）
DBF_FIELD_TYPES = [
    ('C', '字符 C'),
    ('N', '数值 N'),
    ('D', '日期 D'),
    ('L', '逻辑 L'),
]


def suggest_dbf_fields(columns):
    """按表结构推断 DBF 字段配置（导出对话框的默认值）

    参数:
        columns: get_columns 返回的列定义 [{'name','type','nullable'}, ...]

    返回:
        list: [{'source','source_type','name','type','length','decimal'}, ...]
    """
    result = []
    used = set()

    for col in columns[:DBF_MAX_FIELDS]:
        source = str(col.get('name', 'COL'))
        type_text = str(col.get('type', '')).upper()
        name = _dbf_field_name(source, used)

        field_type = 'C'
        length = 100
        decimal = 0

        if any(k in type_text for k in ('TIMESTAMP', 'DATETIME', 'TIME')):
            # DBF 无时间类型, 用字符保存完整日期时间文本
            field_type = 'C'
            length = 26
        elif 'DATE' in type_text:
            field_type = 'D'
            length = 8
        elif any(k in type_text for k in ('BIT', 'BOOL')):
            field_type = 'L'
            length = 1
        elif any(k in type_text for k in ('INT', 'NUMBER', 'NUMERIC', 'DECIMAL',
                                          'FLOAT', 'DOUBLE', 'REAL', 'MONEY', 'SERIAL')):
            field_type = 'N'
            length = 20
            match = re.search(r'\(\s*\d+\s*,\s*(\d+)\s*\)', type_text)
            decimal = int(match.group(1)) if match else 0
            decimal = max(0, min(decimal, 18))
        else:
            declared = _declared_text_length(type_text)
            # GBK 中文按 2 字节计; 无声明长度时给一个可用默认值
            length = min(DBF_MAX_CHARS, max(20, declared * 2)) if declared else 100

        result.append({
            'source': source,
            'source_type': str(col.get('type', '')),
            'name': name,
            'type': field_type,
            'length': length,
            'decimal': decimal,
        })

    return result


def build_dbf_specs(fields):
    """把字段配置转换为 dbf 库可用的字段定义

    参数:
        fields: [{'name','type','length','decimal'}, ...]

    返回:
        tuple: (字段定义列表, 字段类型列表, 备注列表)
    """
    specs = []
    types = []
    notes = []

    limited = fields[:DBF_MAX_FIELDS]
    if len(fields) > DBF_MAX_FIELDS:
        notes.append(f"字段数超过 {DBF_MAX_FIELDS}, 仅导出前 {DBF_MAX_FIELDS} 个字段")

    for field in limited:
        name = str(field.get('name') or 'COL').upper()
        field_type = str(field.get('type') or 'C').upper()
        length = int(field.get('length') or 1)
        decimal = int(field.get('decimal') or 0)

        if field_type == 'N':
            length = max(1, min(20, length))
            decimal = max(0, min(decimal, max(0, length - 2)))
            specs.append(f"{name} N({length},{decimal})")
        elif field_type == 'D':
            field_type = 'D'
            specs.append(f"{name} D")
        elif field_type == 'L':
            specs.append(f"{name} L")
        else:
            field_type = 'C'
            length = max(1, min(DBF_MAX_CHARS, length))
            specs.append(f"{name} C({length})")
        types.append(field_type)

    return specs, types, notes


def _build_dbf_fields(columns, sample_rows, encoding):
    """构造 DBF 字段定义（文本宽度按声明长度与样本字节数取大者）

    只看样本推断宽度会漏掉后面更长的数据, 因此文本字段优先采用字段类型
    声明的字符长度（GBK 中文按 2 字节计）, 样本仅作为兜底校正。

    参数:
        columns: 列定义列表
        sample_rows: 用于推断宽度的样本行
        encoding: 文本编码（gbk）

    返回:
        tuple: (字段定义列表, 字段类型列表, 备注列表)
    """
    specs = []
    types = []
    widths = []
    notes = []
    used = set()

    limited = columns[:DBF_MAX_FIELDS]
    if len(columns) > DBF_MAX_FIELDS:
        notes.append(f"字段数超过 {DBF_MAX_FIELDS}, 仅导出前 {DBF_MAX_FIELDS} 个字段")

    for col_idx, col in enumerate(limited):
        name = _dbf_field_name(col.get('name', 'COL'), used)

        type_text = str(col.get('type', '')).upper()
        samples = [r[col_idx] for r in sample_rows[:200] if col_idx < len(r)]
        non_null = [v for v in samples if v is not None]

        if non_null and all(isinstance(v, bool) for v in non_null):
            specs.append(f"{name} L")
            types.append('L')
            widths.append(1)
            continue

        if non_null and all(isinstance(v, (int, float, Decimal)) for v in non_null) \
                and not any(k in type_text for k in ("CHAR", "TEXT", "CLOB", "DATE", "TIME", "BLOB")):
            has_decimal = any(
                isinstance(v, (float, Decimal)) and Decimal(str(v)) % 1 != 0 for v in non_null)
            specs.append(f"{name} N(20,{'6' if has_decimal else '0'})")
            types.append('N')
            widths.append(20)
            continue

        if non_null and all(isinstance(v, (datetime.date, datetime.datetime)) for v in non_null):
            specs.append(f"{name} D")
            types.append('D')
            widths.append(8)
            continue

        # 文本: 声明长度 × 2（GBK 每个中文字符 2 字节）与样本最大字节数取大者
        declared = _declared_text_length(type_text)
        max_bytes = max(1, min(DBF_MAX_CHARS, declared * 2), len(name))
        for value in non_null:
            max_bytes = max(max_bytes, _byte_len(value, encoding))
        width = max(1, min(DBF_MAX_CHARS, max_bytes))
        specs.append(f"{name} C({width})")
        types.append('C')
        widths.append(width)

    # 记录总宽超限时按比例收缩, 保证表能成功创建（否则库层报记录过长）
    if widths and sum(widths) > DBF_MAX_RECORD_BYTES:
        scale = DBF_MAX_RECORD_BYTES / float(sum(widths))
        scaled = []
        for spec, type_char, width in zip(specs, types, widths):
            if type_char == 'C':
                shrunk = max(1, int(width * scale))
                scaled.append(re.sub(r'C\(\d+\)', f"C({shrunk})", spec))
            elif type_char == 'N':
                shrunk = max(3, int(width * scale))
                match = re.search(r'N\((\d+),(\d+)\)', spec)
                precision = int(match.group(2)) if match else 0
                precision = max(0, min(precision, shrunk - 2))
                scaled.append(re.sub(r'N\(\d+,\d+\)', f"N({shrunk},{precision})", spec))
            else:
                scaled.append(spec)
        specs = scaled
        notes.append("字段总宽度超过 DBF 限制, 文本/数值宽度已按比例收缩")

    return specs, types, notes


def _declared_text_length(type_text):
    """解析字段类型声明中的字符长度

    参数:
        type_text: 类型文本（如 VARCHAR2(100) / NVARCHAR(50) / CHAR(1)）

    返回:
        int: 字符长度, 大字段或无法解析时返回 0（交由样本推断）
    """
    upper = str(type_text).upper()
    # 大字段没有固定长度, 交由样本推断并封顶
    if any(k in upper for k in ('CLOB', 'TEXT', 'LONG', 'BLOB', 'IMAGE', 'XML', 'JSON')):
        return 0
    match = _TEXT_LEN_RE.search(upper)
    if not match:
        return 0
    try:
        return int(match.group(1))
    except (TypeError, ValueError):
        return 0


def _dbf_field_name(original, used):
    """生成合法且唯一的 DBF 字段名（10 字符大写字母数字）

    参数:
        original: 原始列名
        used: 已占用的字段名集合（会被就地修改）

    返回:
        str: 字段名
    """
    name = re.sub(r'[^A-Za-z0-9_]', '', str(original)).upper()[:10]
    if not name:
        name = "COL"
    base = name
    counter = 1
    while name in used:
        suffix = str(counter)
        name = base[:10 - len(suffix)] + suffix
        counter += 1
    used.add(name)
    return name


def _byte_len(value, encoding):
    """计算文本按指定编码编码后的字节长度

    参数:
        value: 值
        encoding: 编码

    返回:
        int: 字节长度
    """
    try:
        return len(str(value).encode(encoding, errors="replace"))
    except Exception:
        return len(str(value))


def _clip_text(text, max_bytes, encoding):
    """按字节数裁剪文本（保证编码后不超过字段宽度）

    参数:
        text: 原始文本
        max_bytes: 最大字节数
        encoding: 编码

    返回:
        str: 裁剪后的文本
    """
    data = text.encode(encoding, errors="replace")
    if len(data) <= max_bytes:
        return data.decode(encoding, errors="replace")
    data = data[:max_bytes]
    while data:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            data = data[:-1]
    return ""


def _to_dbf_value(value, spec, type_char, encoding):
    """把值转换为 DBF 可写入的形式

    参数:
        value: 原始值
        spec: 字段定义（如 NAME C(20)）
        type_char: 字段类型字符
        encoding: 文本编码

    返回:
        转换后的值
    """
    if value is None:
        return "" if type_char == 'C' else None

    if type_char == 'N':
        try:
            number = Decimal(str(value))
        except Exception:
            return None
        match = re.search(r'N\((\d+),(\d+)\)', spec)
        precision = int(match.group(2)) if match else 0
        int_digits = (int(match.group(1)) if match else 20) - precision
        # 超出字段可表示范围时置空, 避免整行写入失败
        if abs(number) >= Decimal(10) ** int_digits:
            return None
        return number

    if type_char == 'D':
        if isinstance(value, datetime.datetime):
            return value.date()
        if isinstance(value, datetime.date):
            return value
        return None

    if type_char == 'L':
        return bool(value)

    text = _clean_text(str(value))
    match = re.search(r'C\((\d+)\)', spec)
    limit = int(match.group(1)) if match else DBF_MAX_CHARS
    return _clip_text(text, limit, encoding)


def _clip_record_value(value, spec, type_char, encoding):
    """整行写入失败时的兜底处理: 文本按字节重裁, 其它类型置空

    参数:
        value: 字段值
        spec: 字段定义
        type_char: 字段类型
        encoding: 编码

    返回:
        处理后的值
    """
    if type_char == 'C':
        match = re.search(r'C\((\d+)\)', spec)
        limit = int(match.group(1)) if match else DBF_MAX_CHARS
        return _clip_text(_clean_text(str(value or "")), limit, encoding)
    return value


# ==================== 文本与 Excel 值处理 ====================
# 不可见控制字符（换行、制表符单独处理）
_ILLEGAL_CTRL_CHARS = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')


def _clean_text(text):
    """清洗文本中的不可见控制字符, 换行/制表符替换为空格

    参数:
        text: 原始文本

    返回:
        str: 清洗后的文本
    """
    text = _ILLEGAL_CTRL_CHARS.sub('', text)
    return text.replace('\r\n', ' ').replace('\r', ' ').replace('\n', ' ').replace('\t', ' ')


def _to_excel_value(value):
    """将值转换为 Excel 可写入的类型

    参数:
        value: 原始值

    返回:
        可写入 Excel 的值
    """
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value
    if isinstance(value, (bytes, bytearray)):
        return f"<二进制 {len(value)} 字节>"
    if isinstance(value, (list, tuple, dict)):
        return str(value)
    if isinstance(value, str):
        text = _ILLEGAL_CTRL_CHARS.sub('', value)
        # Excel 单元格最多 32767 字符
        return text[:32767]
    return value


def _safe_sheet_name(name):
    """清洗 Excel 工作表名（非法字符与长度限制）

    参数:
        name: 原始名称

    返回:
        str: 合法工作表名
    """
    cleaned = re.sub(r'[\\/*?:\[\]]', "_", str(name)).strip() or "Sheet1"
    return cleaned[:31]


def default_export_path(table, fmt):
    """生成默认导出文件名

    参数:
        table: 表名
        fmt: 导出格式

    返回:
        str: 建议文件名
    """
    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    ext = "xlsx" if fmt == FORMAT_XLSX else "dbf"
    safe_table = re.sub(r'[\\/*?:\[\]"<>|]', "_", str(table))
    return f"{safe_table}_{stamp}.{ext}"
