# -*- coding: utf-8 -*-
"""查询结果编辑辅助

「新建查询」的结果默认只读, 用户点「修改数据」后才解锁编辑:
    1. 判定 SQL 是否为单表查询（只有单表才能可靠定位到具体行）
    2. 生成带定位列的锁定查询
       - Oracle: ROWID
       - MySQL / SQL Server: 主键; 无主键时退化为"整行原始值"定位
    3. 提交时按定位值生成 UPDATE, 不自动提交, 交给查询窗口的事务控制

作者: user-lwl
时间: 2026-11-24 17:40
"""

import re

# 出现在 FROM 之后、表示"不是别名"的子句关键字
_CLAUSE_WORDS = {
    'where', 'order', 'for', 'connect', 'start', 'fetch', 'offset',
    'limit', 'having', 'group', 'union', 'window', 'qualify',
}

# 出现任意一个就说明不是单表简单查询, 不能可靠定位行
_BLOCK_PATTERNS = (
    r'\bjoin\b',
    r'\bunion\b',
    r'\bintersect\b',
    r'\bminus\b',
    r'\bexcept\b',
    r'\bgroup\s+by\b',
    r'\bhaving\b',
    r'\bdistinct\b',
)

# 定位列的别名（结果集中多出来的隐藏列）
_RID_ALIAS = '__RID__'


def strip_name(name):
    """去掉标识符两侧的引号

    参数:
        name: 原始标识符（可能带 " ` [ ] 引号）

    返回:
        str: 去引号后的名字
    """
    return str(name).strip().strip('"`[]')


def is_quoted(name):
    """判断标识符是否被引号包裹

    参数:
        name: 原始标识符

    返回:
        bool: 带引号返回 True
    """
    text = str(name).strip()
    if len(text) < 2:
        return False
    pairs = (('"', '"'), ('`', '`'), ('[', ']'))
    return any(text[0] == left and text[-1] == right for left, right in pairs)


def split_qualified(raw):
    """拆分 schema.table

    参数:
        raw: 原始表名（可能是 schema.table / "SCOTT"."EMP"）

    返回:
        tuple: (schema, table)，无 schema 时第一项为空串
    """
    parts = [p for p in str(raw).split('.') if p.strip()]
    clean = [strip_name(p) for p in parts]
    if not clean:
        return '', ''
    if len(clean) == 1:
        return '', clean[0]
    return clean[-2], clean[-1]


def parse_single_table(sql):
    """解析单表查询

    只接受 ``select ... from 单表 [where/order by ...]`` 这种形式;
    含 join / 子查询 / 聚合 / 多表 / union 的语句一律返回 None（不可编辑）。

    参数:
        sql: 单条 SQL

    返回:
        dict: 含 cols/table_raw/schema/table/alias/tail/ref 等, 不可编辑时返回 None
    """
    text = (sql or '').strip()
    while text.endswith(';'):
        text = text[:-1].rstrip()
    if not text:
        return None

    lower = text.lower()
    if lower.startswith('with'):
        return None
    for pattern in _BLOCK_PATTERNS:
        if re.search(pattern, lower):
            return None

    matched = re.match(
        r"^\s*select\s+(?P<cols>.+?)\s+from\s+(?P<table>[^\s,()]+)(?P<rest>.*)$",
        text, re.IGNORECASE | re.DOTALL)
    if not matched:
        return None

    cols = matched.group('cols').strip()
    table_raw = matched.group('table').strip()
    rest = matched.group('rest').strip()

    # select 列表里不能再嵌子查询
    if re.search(r'\bselect\b', cols, re.IGNORECASE):
        return None
    # from 后面跟逗号说明是多表
    if rest.startswith(','):
        return None
    # where / order by 里再嵌子查询（in (select ...)、exists(select ...)）同样无法定位行
    if re.search(r'\bselect\b', rest, re.IGNORECASE):
        return None

    # 解析可选的表别名（e / as e），排除 where、order by 这类子句关键字
    alias = None
    alias_match = re.match(r'^(?:as\s+)?([A-Za-z_][\w$#]*)\b', rest, re.IGNORECASE)
    if alias_match and alias_match.group(1).lower() not in _CLAUSE_WORDS:
        alias = alias_match.group(1)
        rest = rest[alias_match.end():].strip()

    # 去掉用户自己写的 for update, 由进入编辑时统一追加
    tail = re.sub(r'\bfor\s+update\b.*$', '', rest, flags=re.IGNORECASE).strip()

    schema, table = split_qualified(table_raw)
    if not table:
        return None

    # 记录标识符原本是否带引号: Oracle 里未加引号的名字等价于大写
    parts = [p for p in table_raw.split('.') if p.strip()]
    table_quoted = is_quoted(parts[-1]) if parts else False
    schema_quoted = is_quoted(parts[-2]) if len(parts) >= 2 else False

    return {
        'sql': text,
        'cols': cols,
        'table_raw': table_raw,
        'schema': schema,
        'table': table,
        'schema_quoted': schema_quoted,
        'table_quoted': table_quoted,
        'alias': alias,
        'tail': tail,
        'ref': alias or table_raw,
    }


def normalize_name(client, name, quoted=False):
    """按数据库方言规范化标识符

    Oracle 中未加引号的标识符等价大写, 用户写 ``td_kdm`` 时实际表名是 TD_KDM,
    直接拼成 ``"td_kdm"`` 会报 ORA-00942, 这里先对齐大小写。

    参数:
        client: 数据库客户端
        name: 标识符
        quoted: 原始语句里是否带引号

    返回:
        str: 用于拼接的标识符（未加引号）
    """
    db_type = str(getattr(client, 'db_type', '') or '').lower()
    if db_type == 'oracle' and not quoted:
        return str(name).upper()
    return str(name)


def _qualified(client, schema, table, schema_quoted=False, table_quoted=False):
    """按数据库方言拼出带引号的对象名

    参数:
        client: 数据库客户端
        schema: 库名或 Schema 名
        table: 表名
        schema_quoted: schema 在原语句里是否带引号
        table_quoted: 表名在原语句里是否带引号

    返回:
        str: 形如 "SCOTT"."EMP" / `db`.`t` / [dbo].[t]
    """
    db_type = str(getattr(client, 'db_type', '') or '').lower()
    table_part = client.quote(normalize_name(client, table, table_quoted))

    if db_type == 'sqlserver':
        # SQL Server 的库名由 USE 负责切换, 这里只需要 schema(默认 dbo)
        schema_name = schema or 'dbo'
        return f"{client.quote(schema_name)}.{table_part}"
    if schema:
        return f"{client.quote(normalize_name(client, schema, schema_quoted))}.{table_part}"
    return table_part


def build_locked_query(client, parsed, default_schema=''):
    """生成带定位列的锁定查询

    Oracle 追加 ROWID, MySQL / SQL Server 追加主键列; 表无主键时退化为整行定位。
    同时给语句加行锁（Oracle/MySQL 的 FOR UPDATE, SQL Server 的 UPDLOCK）。

    参数:
        client: 数据库客户端
        parsed: parse_single_table 的返回值
        default_schema: 未写 schema 时使用的当前库

    返回:
        dict: 含 sql/key_aliases/key_columns/use_all_columns/schema/table; 无法定位返回 None
    """
    if not parsed:
        return None

    db_type = str(getattr(client, 'db_type', '') or '').lower()
    ref = parsed['ref']
    cols = parsed['cols']
    # 星号必须带上表别名, 否则无法在 select 列表后追加定位列
    if cols.strip() == '*':
        cols = f"{ref}.*"

    table = parsed['table']
    tail = parsed['tail']

    # 主键查询用的 schema 是"库名", 与 UPDATE 语句里的 schema 不一定相同
    if db_type == 'sqlserver':
        pk_schema = default_schema
        update_schema = parsed['schema'] or 'dbo'
    else:
        pk_schema = parsed['schema'] or default_schema
        update_schema = pk_schema

    if db_type == 'oracle':
        key_columns = ['ROWID']
        key_aliases = [_RID_ALIAS]
        select_list = f"{cols}, {ref}.ROWID AS {client.quote(_RID_ALIAS)}"
        from_part = parsed['table_raw'] + (f" {parsed['alias']}" if parsed['alias'] else '')
        lock_suffix = ' FOR UPDATE'
        use_all_columns = False
    else:
        if not hasattr(client, 'get_primary_keys'):
            return None
        pk = client.get_primary_keys(pk_schema, table) or []
        use_all_columns = not pk

        if use_all_columns:
            # 无主键: 不追加定位列, 提交时用整行原始值做 WHERE 条件
            key_columns = []
            key_aliases = []
            select_list = cols
        else:
            key_columns = list(pk)
            key_aliases = []
            extras = []
            for index, column in enumerate(pk):
                alias = f'__KEY_{index}__'
                key_aliases.append(alias)
                extras.append(f"{ref}.{client.quote(column)} AS {client.quote(alias)}")
            select_list = f"{cols}, " + ", ".join(extras)

        from_part = parsed['table_raw']
        if parsed['alias']:
            from_part += f" {parsed['alias']}"
        if db_type == 'sqlserver':
            # 表提示必须写在别名之后: FROM t x WITH (UPDLOCK, ROWLOCK)
            from_part += ' WITH (UPDLOCK, ROWLOCK)'
            lock_suffix = ''
        else:
            lock_suffix = ' FOR UPDATE'

    sql = f"SELECT {select_list} FROM {from_part}"
    if tail:
        sql += f" {tail}"
    sql += lock_suffix

    return {
        'sql': sql,
        'key_aliases': key_aliases,
        'key_columns': key_columns,
        'use_all_columns': use_all_columns,
        'schema': update_schema,
        'table': table,
        'schema_quoted': parsed.get('schema_quoted', False),
        'table_quoted': parsed.get('table_quoted', False),
    }


def extract_keys(payload, key_aliases):
    """从查询结果里取出每行的定位值

    参数:
        payload: execute_sql 返回的结果字典
        key_aliases: 定位列别名列表（为空表示按整行定位, 由调用方处理）

    返回:
        list: 每行的定位值列表; 缺少定位列时返回 None
    """
    if not key_aliases:
        return []
    if not payload:
        return None
    columns = [str(name).upper() for name in payload.get('columns', [])]
    indexes = []
    for alias in key_aliases:
        try:
            indexes.append(columns.index(str(alias).upper()))
        except ValueError:
            return None
    return [[row[i] for i in indexes] for row in payload.get('rows', [])]


def build_update_statement(client, schema, table, key_columns, key_values, changes,
                           where_columns=None, where_values=None,
                           schema_quoted=False, table_quoted=False):
    """生成单行 UPDATE 语句（不执行、不提交）

    参数:
        client: 数据库客户端
        schema: 库/Schema
        table: 表名
        key_columns: 定位列（Oracle 为 ROWID）
        key_values: 定位值
        changes: {列名: 新值}
        where_columns: 无主键时用于定位的列（整行），优先于 key_columns
        where_values: 与 where_columns 对应的原始值
        schema_quoted: schema 在原语句里是否带引号
        table_quoted: 表名在原语句里是否带引号

    返回:
        tuple: (SQL 文本, 参数)
    """
    if not changes:
        return '', None

    db_type = str(getattr(client, 'db_type', '') or '').lower()
    target = _qualified(client, schema, table, schema_quoted, table_quoted)
    placeholder = {'mysql': '%s'}.get(db_type, '?' if db_type else ':v')

    # ---------- 构造 WHERE ----------
    if where_columns:
        # 无主键: 整行匹配, NULL 也要能匹配上
        if db_type == 'oracle':
            parts = []
            where_params = []
            for index, column in enumerate(where_columns):
                parts.append(f"({client.quote(column)} = :w{index} OR "
                             f"({client.quote(column)} IS NULL AND :w{index}n IS NULL))")
            where = " AND ".join(parts)
            where_params = {}
            for index, value in enumerate(where_values):
                where_params[f'w{index}'] = value
                where_params[f'w{index}n'] = value
        elif db_type == 'mysql':
            where = " AND ".join(f"{client.quote(c)} <=> %s" for c in where_columns)
            where_params = list(where_values)
        else:
            parts = []
            where_params = []
            for column in where_columns:
                parts.append(f"({client.quote(column)} = ? OR "
                             f"({client.quote(column)} IS NULL AND ? IS NULL))")
            where = " AND ".join(parts)
            for value in where_values:
                where_params.extend([value, value])
    elif key_columns:
        if db_type == 'oracle':
            where = "ROWID = :rid"
            where_params = {'rid': key_values[0]}
        else:
            where = " AND ".join(f"{client.quote(c)} = {placeholder}" for c in key_columns)
            where_params = list(key_values)
    else:
        return '', None

    # ---------- 构造 SET ----------
    if db_type == 'oracle':
        sets = ", ".join(f"{client.quote(col)} = :v{i}" for i, col in enumerate(changes))
        params = {f'v{i}': value for i, value in enumerate(changes.values())}
        if isinstance(where_params, dict):
            params.update(where_params)
        sql = f"UPDATE {target} SET {sets} WHERE {where}"
        return sql, params

    sets = ", ".join(f"{client.quote(col)} = {placeholder}" for col in changes)
    sql = f"UPDATE {target} SET {sets} WHERE {where}"
    if isinstance(where_params, dict):
        where_params = list(where_params.values())
    return sql, list(changes.values()) + where_params


def execute_update(client, sql, params):
    """执行一条 UPDATE（不提交, 由调用方决定 commit / rollback）

    参数:
        client: 数据库客户端
        sql: UPDATE 语句
        params: 绑定参数

    返回:
        tuple: (是否成功, 影响行数或错误信息)
    """
    if not sql:
        return True, 0
    cursor = client.connection.cursor()
    try:
        if params is None:
            cursor.execute(sql)
        else:
            cursor.execute(sql, params)
        affected = cursor.rowcount
        return True, affected if affected is not None and affected >= 0 else 0
    except Exception as e:
        return False, str(e)
    finally:
        try:
            cursor.close()
        except Exception:
            pass


def coerce_value(new_text, original_value):
    """按原值类型转换单元格文本, 避免数字/空值写回时类型错乱

    参数:
        new_text: 单元格里的新文本
        original_value: 该单元格原来的值

    返回:
        object: 转换后的值
    """
    if new_text != '' and original_value is None:
        return new_text
    if new_text == '':
        return None
    if isinstance(original_value, bool):
        return new_text.strip().lower() in ('1', 'true', '是', 'y', 'yes')
    if isinstance(original_value, int):
        try:
            return int(str(new_text).strip())
        except ValueError:
            return new_text
    if isinstance(original_value, float):
        try:
            return float(str(new_text).strip())
        except ValueError:
            return new_text
    return new_text
