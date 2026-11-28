# -*- coding: utf-8 -*-
"""
通用 SQL 脚本备份与还原模块
不依赖数据库自带导出工具，通过生成标准 SQL（CREATE TABLE + INSERT）实现
Oracle / MySQL / SQL Server 的库表备份，并通过执行脚本完成还原。
作者: user-lwl
时间: 2026-11-22 18:50
"""

import datetime
import re
from decimal import Decimal

from core.db_client import DB_ORACLE, DB_MYSQL, DB_SQLSERVER


def backup_database(client, schema, tables=None, output_path=None, progress_cb=None,
                    should_cancel=None):
    """备份整个库或指定表为 SQL 脚本文件

    参数:
        client: 数据库客户端
        schema: 库名或 Schema 名
        tables: 表名列表（None 表示整个库）
        output_path: 输出脚本路径
        progress_cb: 进度回调（当前, 总数, 文本）
        should_cancel: 取消检查回调, 返回 True 时中止备份

    返回:
        tuple: (是否成功, 提示信息, 输出路径)
    """
    db_type = client.db_type

    try:
        target_tables = list(tables) if tables else client.list_tables(schema)
    except Exception as e:
        return False, f"获取表列表失败: {e}", None

    if not target_tables:
        return False, "没有可备份的表", None

    try:
        with open(output_path, 'w', encoding='utf-8') as f:
            # 脚本头
            f.write(f"-- DatabaseHelper 备份脚本\n")
            f.write(f"-- 数据库类型: {db_type}\n")
            f.write(f"-- 源库/Schema: {schema}\n")
            f.write(f"-- 生成时间: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"-- 表数量: {len(target_tables)}\n\n")

            for idx, table in enumerate(target_tables, start=1):
                # 用户取消: 保留已写入内容并中止后续表
                if should_cancel and should_cancel():
                    return False, f"备份已取消（已完成 {idx - 1} 张表）", output_path

                if progress_cb:
                    progress_cb(idx, len(target_tables), f"备份表 {table}")

                if db_type == DB_MYSQL:
                    f.write(f"SET FOREIGN_KEY_CHECKS = 0;\n")

                columns = client.get_columns(schema, table)
                if not columns:
                    f.write(f"-- 跳过无法读取字段的表: {schema}.{table}\n\n")
                    continue

                # 建表语句（先删后建, 保证还原可重复执行）
                f.write(f"-- ---------- 表: {table} ----------\n")
                f.write(build_drop_table_sql(db_type, schema, table) + "\n")
                f.write(build_create_table_sql(db_type, schema, table, columns) + "\n")

                # 数据插入（分批读取, 避免大表占满内存）
                try:
                    offset = 0
                    batch_size = 1000
                    total_written = 0
                    while True:
                        if should_cancel and should_cancel():
                            return False, f"备份已取消（表 {table} 已写入 {total_written} 行）", output_path

                        page = client.fetch_rows(schema, table, offset, batch_size)
                        rows = page['rows']
                        if not rows:
                            break

                        col_names = [c['name'] for c in page['columns']]
                        for row in rows:
                            f.write(build_insert_sql(db_type, schema, table, col_names, row) + "\n")

                        total_written += len(rows)
                        offset += len(rows)

                        if progress_cb and total_written % 5000 == 0:
                            progress_cb(idx, len(target_tables), f"备份表 {table} ({total_written} 行)")

                        if offset >= page['total']:
                            break

                    f.write(f"\n")
                except Exception as e:
                    f.write(f"-- 备份表 {table} 数据时出错: {e}\n\n")

        return True, f"备份完成: {len(target_tables)} 张表 -> {output_path}", output_path
    except PermissionError:
        return False, "输出文件被占用或无写入权限", None
    except Exception as e:
        return False, f"备份失败: {e}", None


def build_drop_table_sql(db_type, schema, table):
    """构造删除表语句（还原时先清理旧表）

    参数:
        db_type: 数据库类型
        schema: 库名或 Schema 名
        table: 表名

    返回:
        str: DROP TABLE 语句
    """
    full = full_table_name(db_type, schema, table)
    if db_type == DB_MYSQL:
        return f"DROP TABLE IF EXISTS {full};"
    if db_type == DB_SQLSERVER:
        return (f"IF OBJECT_ID('{schema}.dbo.{table}', 'U') IS NOT NULL "
                f"DROP TABLE {full};")
    # Oracle: 用 PL/SQL 块忽略不存在错误
    return (f"BEGIN EXECUTE IMMEDIATE 'DROP TABLE {full}'; "
            f"EXCEPTION WHEN OTHERS THEN IF SQLCODE != -942 THEN RAISE; END IF; END;")


def build_create_table_sql(db_type, schema, table, columns):
    """根据字段信息构造建表语句（类型透传, 适用于同库还库场景）

    参数:
        db_type: 数据库类型
        schema: 库名或 Schema 名
        table: 表名
        columns: 字段列表 [{'name','type','nullable'}]

    返回:
        str: CREATE TABLE 语句
    """
    full = full_table_name(db_type, schema, table)
    lines = []
    for col in columns:
        name = quote_name(db_type, col['name'])
        type_text = normalize_type(db_type, col.get('type', ''))
        nullable = "" if col.get('nullable', True) else " NOT NULL"
        lines.append(f"    {name} {type_text}{nullable}")

    return f"CREATE TABLE {full} (\n" + ",\n".join(lines) + "\n);"


def normalize_type(db_type, type_text):
    """规范化字段类型文本为当前数据库可接受的写法

    参数:
        db_type: 数据库类型
        type_text: 原始类型文本（可能带有其他数据库特有写法）

    返回:
        str: 规范化后的类型
    """
    text = str(type_text or "").strip()
    upper = text.upper()

    if not text:
        # 类型缺失时按方言给一个安全默认类型
        if db_type == DB_ORACLE:
            return "VARCHAR2(255)"
        if db_type == DB_SQLSERVER:
            return "NVARCHAR(255)"
        return "VARCHAR(255)"

    if db_type == DB_ORACLE:
        # Oracle 不识别 MySQL/SQLServer 特有类型
        mapping = {
            "INT": "NUMBER(10)", "INTEGER": "NUMBER(10)", "BIGINT": "NUMBER(19)",
            "SMALLINT": "NUMBER(5)", "TINYINT": "NUMBER(3)",
            "BIT": "NUMBER(1)", "BOOLEAN": "NUMBER(1)",
            "DATETIME": "DATE", "TIMESTAMP": "TIMESTAMP",
            "DOUBLE": "BINARY_DOUBLE", "FLOAT": "BINARY_FLOAT",
            "TEXT": "CLOB", "LONGTEXT": "CLOB", "MEDIUMTEXT": "CLOB",
            "BLOB": "BLOB", "LONGBLOB": "BLOB",
            "NVARCHAR": "NVARCHAR2", "VARCHAR": "VARCHAR2", "CHAR": "CHAR",
        }
        base = upper.split('(')[0].strip()
        if base in mapping:
            suffix = text[text.find('('):] if '(' in text else ""
            return mapping[base] + suffix if base not in ("TEXT", "LONGTEXT", "MEDIUMTEXT", "BLOB", "LONGBLOB", "DATETIME", "BIT", "BOOLEAN") else mapping[base]
        return text

    if db_type == DB_MYSQL:
        mapping = {
            "VARCHAR2": "VARCHAR", "NVARCHAR2": "VARCHAR", "NCHAR": "CHAR",
            "NUMBER": "DECIMAL", "BINARY_DOUBLE": "DOUBLE", "BINARY_FLOAT": "FLOAT",
            "CLOB": "LONGTEXT", "NCLOB": "LONGTEXT", "BLOB": "LONGBLOB",
            "RAW": "VARBINARY", "DATE": "DATETIME", "BOOLEAN": "TINYINT(1)",
            "INT": "INT", "INTEGER": "INT", "BIGINT": "BIGINT",
        }
        base = upper.split('(')[0].strip()
        if base in mapping:
            suffix = text[text.find('('):] if '(' in text else ""
            # 无长度限制的类型直接替换
            if base in ("CLOB", "NCLOB", "BLOB", "BINARY_DOUBLE", "BINARY_FLOAT",
                        "DATE", "BOOLEAN", "INT", "INTEGER", "BIGINT", "NUMBER"):
                return mapping[base]
            return mapping[base] + suffix
        return text

    if db_type == DB_SQLSERVER:
        mapping = {
            "VARCHAR2": "VARCHAR", "NVARCHAR2": "NVARCHAR", "NCHAR": "NCHAR",
            "NUMBER": "DECIMAL", "BINARY_DOUBLE": "FLOAT", "BINARY_FLOAT": "REAL",
            "CLOB": "NVARCHAR(MAX)", "NCLOB": "NVARCHAR(MAX)", "BLOB": "VARBINARY(MAX)",
            "RAW": "VARBINARY", "DATE": "DATETIME", "TIMESTAMP": "DATETIME",
            "BOOLEAN": "BIT", "INT": "INT", "INTEGER": "INT",
            "TINYINT": "TINYINT", "SMALLINT": "SMALLINT", "BIGINT": "BIGINT",
        }
        base = upper.split('(')[0].strip()
        if base in mapping:
            if base in ("CLOB", "NCLOB", "BLOB", "BINARY_DOUBLE", "BINARY_FLOAT",
                        "DATE", "TIMESTAMP", "BOOLEAN", "NUMBER"):
                return mapping[base]
            suffix = text[text.find('('):] if '(' in text else ""
            return mapping[base] + suffix
        return text

    return text


def build_insert_sql(db_type, schema, table, col_names, row):
    """构造单行 INSERT 语句

    参数:
        db_type: 数据库类型
        schema: 库名或 Schema 名
        table: 表名
        col_names: 列名列表
        row: 行数据

    返回:
        str: INSERT 语句
    """
    full = full_table_name(db_type, schema, table)
    cols = ", ".join(quote_name(db_type, c) for c in col_names)
    values = ", ".join(sql_literal(v, db_type) for v in row)
    return f"INSERT INTO {full} ({cols}) VALUES ({values});"


def sql_literal(value, db_type):
    """将 Python 值转换为 SQL 字面量

    参数:
        value: 值
        db_type: 数据库类型

    返回:
        str: SQL 字面量文本
    """
    if value is None:
        return "NULL"

    if isinstance(value, bool):
        if db_type == DB_MYSQL:
            return "1" if value else "0"
        if db_type == DB_SQLSERVER:
            return "1" if value else "0"
        return "1" if value else "0"

    if isinstance(value, (int,)):
        return str(value)
    if isinstance(value, (float, Decimal)):
        return str(value)

    if isinstance(value, datetime.datetime):
        text = value.strftime('%Y-%m-%d %H:%M:%S')
        if db_type == DB_ORACLE:
            return f"TO_DATE('{text}', 'YYYY-MM-DD HH24:MI:SS')"
        if db_type == DB_SQLSERVER:
            return f"CONVERT(DATETIME, '{text}', 120)"
        return f"'{text}'"

    if isinstance(value, datetime.date):
        text = value.strftime('%Y-%m-%d')
        if db_type == DB_ORACLE:
            return f"TO_DATE('{text}', 'YYYY-MM-DD')"
        return f"'{text}'"

    if isinstance(value, (bytes, bytearray)):
        hex_text = value.hex().upper()
        if db_type == DB_ORACLE:
            return f"HEXTORAW('{hex_text}')"
        if db_type == DB_SQLSERVER:
            return f"0x{hex_text}"
        return f"0x{hex_text}"

    # 字符串: 单引号双写转义, 反斜杠在 MySQL 下额外转义
    text = str(value)
    if db_type == DB_MYSQL:
        text = text.replace("\\", "\\\\")
    text = text.replace("'", "''")
    return f"'{text}'"


def full_table_name(db_type, schema, table):
    """生成带限定的完整表名

    参数:
        db_type: 数据库类型
        schema: 库名或 Schema 名
        table: 表名

    返回:
        str: 完整表名
    """
    if db_type == DB_MYSQL:
        return f"`{schema}`.`{table}`"
    if db_type == DB_SQLSERVER:
        return f"[{schema}].[dbo].[{table}]"
    return f'"{str(schema).upper()}"."{str(table).upper()}"'


def quote_name(db_type, name):
    """按方言给标识符加引号

    参数:
        db_type: 数据库类型
        name: 标识符

    返回:
        str: 加引号后的标识符
    """
    if db_type == DB_MYSQL:
        return f"`{name}`"
    if db_type == DB_SQLSERVER:
        return f"[{name}]"
    return f'"{name}"'


def is_plsql_block_open(text):
    """判断 Oracle PL/SQL 块是否尚未结束

    BEGIN / DECLARE 开头的块内部允许出现分号（如 EXECUTE IMMEDIATE '...'; END IF;）,
    只有遇到块尾的 END 才算语句结束, 否则脚本会被切分成多条无效语句。

    参数:
        text: 已累积的语句文本（不含当前分号）

    返回:
        bool: 仍未闭合返回 True

    作者: user-lwl
    时间: 2026-11-24 10:40
    """
    if not is_plsql_block(text):
        return False
    return re.search(r'\bEND\s*$', text.strip(), re.IGNORECASE) is None


def is_plsql_block(text):
    """判断语句是否为 Oracle PL/SQL 块（BEGIN / DECLARE 开头）

    参数:
        text: 语句文本

    返回:
        bool: 是 PL/SQL 块返回 True

    作者: user-lwl
    时间: 2026-11-24 10:45
    """
    upper = str(text or '').strip().upper()
    return upper.startswith('BEGIN') or upper.startswith('DECLARE')


def split_sql_statements(script):
    """将 SQL 脚本切分为可逐条执行的语句

    正确处理单引号字符串、双引号标识符、-- 行注释、/* */ 块注释中的分号。
    参数:
        script: 完整脚本文本

    返回:
        list: 语句列表（去除空白与纯注释项）
    """
    statements = []
    buffer = []
    i = 0
    length = len(script)
    in_single = False
    in_double = False
    in_line_comment = False
    in_block_comment = False

    while i < length:
        ch = script[i]
        nxt = script[i + 1] if i + 1 < length else ""

        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                buffer.append(ch)
            i += 1
            continue

        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue

        if in_single:
            buffer.append(ch)
            if ch == "'":
                if nxt == "'":
                    buffer.append(nxt)
                    i += 2
                    continue
                in_single = False
            i += 1
            continue

        if in_double:
            buffer.append(ch)
            if ch == '"':
                in_double = False
            i += 1
            continue

        # 正常状态
        if ch == "-" and nxt == "-":
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch == "'":
            in_single = True
            buffer.append(ch)
            i += 1
            continue
        if ch == '"':
            in_double = True
            buffer.append(ch)
            i += 1
            continue
        if ch == ";":
            statement = "".join(buffer).strip()
            # Oracle 的 BEGIN...END 块内部也含分号, 未到块尾时不能切分
            if is_plsql_block_open(statement):
                buffer.append(ch)
                i += 1
                continue
            if statement:
                # Oracle 的 PL/SQL 块必须以 END; 结尾; 普通语句不能带分号(ORA-00911)
                statements.append(statement + ';' if is_plsql_block(statement) else statement)
            buffer = []
            i += 1
            continue

        buffer.append(ch)
        i += 1

    # 处理结尾无分号的语句
    tail = "".join(buffer).strip()
    if tail:
        statements.append(tail)

    # 过滤纯注释/空语句与 Oracle 的 "/" 分隔符
    result = []
    for stmt in statements:
        cleaned = stmt.strip()
        if not cleaned or cleaned == "/":
            continue
        if cleaned.startswith("--") and "\n" not in cleaned:
            continue
        result.append(cleaned)
    return result


def parse_source_schema(script):
    """从脚本头解析源库/Schema 名

    备份脚本首部会写入 `-- 源库/Schema: xxx`, 还原到其它库时以此作为替换依据。

    参数:
        script: 脚本内容

    返回:
        str: 源库名（未找到返回空串）

    作者: user-lwl
    时间: 2026-11-24 10:05
    """
    match = re.search(r'^--\s*源库/Schema:\s*(\S+)\s*$', script, re.MULTILINE)
    return match.group(1) if match else ''


# 脚本中的表块标记: -- ---------- 表: T_NAME ----------
TABLE_BLOCK_MARKER = re.compile(r'^--\s*-+\s*表:\s*(.+?)\s*-+\s*$')


def split_script_blocks(script):
    """把脚本按"表"切块

    备份脚本中每张表前都有 `-- ---------- 表: xxx ----------` 标记,
    按标记切块后即可实现"只还原选中的表"。

    参数:
        script: 脚本内容

    返回:
        list: [(表名或 None, 文本片段)]

    作者: user-lwl
    时间: 2026-11-24 11:20
    """
    blocks = []
    current_name = None
    buffer = []

    for line in script.splitlines(keepends=True):
        match = TABLE_BLOCK_MARKER.match(line.strip())
        if match:
            if buffer:
                blocks.append((current_name, ''.join(buffer)))
            current_name = match.group(1)
            buffer = [line]
        else:
            buffer.append(line)

    if buffer:
        blocks.append((current_name, ''.join(buffer)))
    return blocks


def parse_script_tables(script):
    """解析脚本包含的表名（按出现顺序去重）

    参数:
        script: 脚本内容

    返回:
        list: 表名列表

    作者: user-lwl
    时间: 2026-11-24 11:20
    """
    names = []
    for name, _text in split_script_blocks(script):
        if name and name not in names:
            names.append(name)
    return names


def filter_script_by_tables(script, tables):
    """只保留选中表的脚本片段

    表块之外的全局语句（如 SET FOREIGN_KEY_CHECKS）会一并保留。

    参数:
        script: 原始脚本
        tables: 要保留的表名集合

    返回:
        str: 过滤后的脚本

    作者: user-lwl
    时间: 2026-11-24 11:20
    """
    wanted = {str(name) for name in (tables or [])}
    if not wanted:
        return script

    parts = []
    for name, text in split_script_blocks(script):
        if name is None or name in wanted:
            parts.append(text)
    return ''.join(parts)


def statement_kind(statement):
    """判断语句类型

    参数:
        statement: 单条 SQL

    返回:
        str: drop / create / insert / other

    作者: user-lwl
    时间: 2026-11-24 11:20
    """
    upper = str(statement or '').lstrip().upper()
    if upper.startswith('DROP'):
        return 'drop'
    # SQL Server 的删表语句是 IF OBJECT_ID(...) IS NOT NULL DROP TABLE ...
    if upper.startswith('IF') and 'DROP TABLE' in upper:
        return 'drop'
    if upper.startswith('CREATE'):
        return 'create'
    if upper.startswith('INSERT'):
        return 'insert'
    # Oracle 的删表语句是 PL/SQL 块: BEGIN EXECUTE IMMEDIATE 'DROP TABLE ...'
    if upper.startswith('BEGIN') and 'DROP TABLE' in upper:
        return 'drop'
    return 'other'


def is_exists_error(exc):
    """判断异常是否为"对象已存在"

    参数:
        exc: 异常对象

    返回:
        bool: 已存在返回 True

    作者: user-lwl
    时间: 2026-11-24 11:20
    """
    message = str(exc).upper()
    keywords = ('ALREADY EXISTS', 'ORA-00955', '1050', '42S01', 'EXISTING OBJECT')
    return any(keyword in message for keyword in keywords)


def swap_statement_schema(statement, source, target, db_type):
    """把语句中的源库前缀替换为目标库

    备份脚本里的表名都带库前缀（`库`.`表` / [库].[dbo].[表] / "库"."表"）,
    只切换会话的当前库不会改变这些已限定的对象, 因此需要做前缀替换。

    参数:
        statement: 单条 SQL 语句
        source: 源库名
        target: 目标库名
        db_type: 数据库类型

    返回:
        str: 替换后的语句

    作者: user-lwl
    时间: 2026-11-24 10:05
    """
    if not source or not target or source.lower() == target.lower():
        return statement

    quoted_source = re.escape(source)
    pattern = re.compile(
        r'(?<![\w$#])'
        r'(?:"' + quoted_source + r'"|`' + quoted_source + r'`|\['
        + quoted_source + r'\]|' + quoted_source + r')(\s*\.)',
        re.IGNORECASE)
    new_name = str(target).upper() if db_type == DB_ORACLE else str(target)

    def _replace(match):
        """按原语句的引号风格替换

        例如 SQL Server 的 OBJECT_ID('a.dbo.t') 里是裸库名,
        替换后也必须保持裸名, 否则会变成 '[b].dbo.t' 而导致对象找不到。
        """
        matched = match.group(0)[:len(match.group(0)) - len(match.group(1))]
        if matched.startswith('"'):
            return f'"{new_name}"' + match.group(1)
        if matched.startswith('`'):
            return f'`{new_name}`' + match.group(1)
        if matched.startswith('['):
            return f'[{new_name}]' + match.group(1)
        return new_name + match.group(1)

    return pattern.sub(_replace, statement)


def current_schema(client):
    """读取连接当前所在的库/Schema

    参数:
        client: 数据库客户端

    返回:
        str: 库名（读取失败返回空串）

    作者: user-lwl
    时间: 2026-11-24 10:05
    """
    sql = {
        DB_MYSQL: "SELECT DATABASE()",
        DB_SQLSERVER: "SELECT DB_NAME()",
        DB_ORACLE: "SELECT SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA') FROM DUAL",
    }.get(client.db_type)
    if not sql:
        return ''
    try:
        cursor = client.connection.cursor()
        try:
            cursor.execute(sql)
            row = cursor.fetchone()
            return str(row[0]) if row and row[0] else ''
        finally:
            cursor.close()
    except Exception:
        return ''


def switch_schema(client, schema):
    """把会话切换到目标库/Schema

    参数:
        client: 数据库客户端
        schema: 库名/Schema 名

    返回:
        tuple: (是否成功, 提示信息)

    作者: user-lwl
    时间: 2026-11-24 10:05
    """
    if not schema:
        return True, ''
    if client.db_type == DB_ORACLE:
        sql = f"ALTER SESSION SET CURRENT_SCHEMA = {quote_name(client.db_type, schema)}"
    else:
        sql = f"USE {quote_name(client.db_type, schema)}"

    try:
        # USE / ALTER SESSION 不能在未提交的事务里执行
        client.connection.commit()
    except Exception:
        pass

    cursor = client.connection.cursor()
    try:
        cursor.execute(sql)
        client.connection.commit()
        return True, ''
    except Exception as e:
        return False, f"切换目标库失败: {e}"
    finally:
        cursor.close()


def restore_from_script(client, script_path, progress_cb=None, should_cancel=None,
                        target_schema=None, mode='overwrite', tables=None):
    """执行 SQL 脚本完成还原

    参数:
        client: 数据库客户端
        script_path: 脚本文件路径
        progress_cb: 进度回调（当前, 总数, 文本）
        should_cancel: 取消检查回调, 返回 True 时中止还原
        target_schema: 目标库/Schema; 与脚本源库不同时, 会把语句里的库前缀替换掉
        mode: 还原模式; overwrite=先删后建(覆盖), append=保留已有表只追加数据
        tables: 只还原这些表（None 表示全部）

    返回:
        tuple: (是否成功, 结果摘要)
    """
    try:
        with open(script_path, 'r', encoding='utf-8') as f:
            script = f.read()
    except Exception as e:
        return False, f"读取脚本失败: {e}"

    # 只还原勾选的表: 按表块裁剪脚本
    if tables:
        script = filter_script_by_tables(script, tables)

    statements = split_sql_statements(script)
    if not statements:
        return False, "脚本中没有可执行的 SQL 语句"

    # 目标库与脚本源库不一致时: 替换库前缀 + 切换会话当前库
    source_schema = parse_source_schema(script)
    restore_schema = (target_schema or '').strip()
    original_schema = ''
    if restore_schema:
        statements = [swap_statement_schema(stmt, source_schema, restore_schema, client.db_type)
                      for stmt in statements]
        original_schema = current_schema(client)
        ok, message = switch_schema(client, restore_schema)
        if not ok:
            return False, message

    cursor = client.connection.cursor()
    errors = []
    executed = 0
    skipped = 0
    append_mode = str(mode).lower() == 'append'

    try:
        for idx, stmt in enumerate(statements, start=1):
            if should_cancel and should_cancel():
                try:
                    client.connection.commit()
                except Exception:
                    pass
                return False, f"还原已取消: 已完成 {executed}/{len(statements)} 条语句"

            if progress_cb and idx % 20 == 0:
                progress_cb(idx, len(statements), "执行脚本")

            kind = statement_kind(stmt)
            # 追加模式: 不动已有表, 只插入数据
            if append_mode and kind == 'drop':
                skipped += 1
                continue

            try:
                cursor.execute(stmt)
                executed += 1
            except Exception as e:
                # 追加模式下建表遇到"已存在"属正常情况, 跳过即可
                if append_mode and kind == 'create' and is_exists_error(e):
                    skipped += 1
                    continue

                message = str(e).replace("\n", " ")
                if len(message) > 200:
                    message = message[:200] + "..."
                errors.append(f"第{idx}条: {message}")
                # 事务型数据库在单条失败后可能需要回滚才能继续
                if client.db_type in (DB_MYSQL, DB_SQLSERVER):
                    try:
                        client.connection.rollback()
                    except Exception:
                        pass

        try:
            client.connection.commit()
        except Exception:
            pass
    finally:
        cursor.close()
        # 还原结束后切回原库, 避免影响共享连接上其它页面的操作
        if restore_schema and original_schema:
            switch_schema(client, original_schema)

    skipped_text = f", 跳过 {skipped} 条" if skipped else ''
    if errors:
        summary = (f"执行 {executed}/{len(statements)} 条语句, "
                   f"{len(errors)} 条失败{skipped_text}")
        detail = "\n".join(errors[:5])
        if len(errors) > 5:
            detail += f"\n... 另有 {len(errors) - 5} 条失败"
        return False, f"{summary}\n{detail}"

    return True, f"还原完成: 成功执行 {executed} 条语句{skipped_text}"
