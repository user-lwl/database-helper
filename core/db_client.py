# -*- coding: utf-8 -*-
"""
多数据库统一驱动层
统一封装 Oracle / MySQL / SQL Server 的连接、库表列举、分页查询与行更新能力。
所有客户端实现同一套接口，UI 层无需关心具体数据库方言。
作者: user-lwl
时间: 2026-11-22 18:20
"""

import functools
import re
import threading

# 数据库类型常量
DB_ORACLE = "oracle"
DB_MYSQL = "mysql"
DB_SQLSERVER = "sqlserver"

# 类型显示名
DB_TYPE_LABELS = {
    DB_ORACLE: "Oracle",
    DB_MYSQL: "MySQL",
    DB_SQLSERVER: "SQL Server",
}

# 各数据库默认端口
DEFAULT_PORTS = {
    DB_ORACLE: 1521,
    DB_MYSQL: 3306,
    DB_SQLSERVER: 1433,
}

# 系统库过滤（MySQL / SQL Server 默认不展示）
MYSQL_SYSTEM_DBS = {
    "information_schema", "mysql", "performance_schema", "sys",
}
MSSQL_SYSTEM_DBS = {
    "master", "tempdb", "model", "msdb",
}

# 每类数据库的备份方式（显示文字, 方式标识）
# 备份对话框与定时任务共用这一份定义, 避免两处各写一套导致选项不一致
BACKUP_METHODS = {
    DB_ORACLE: ("Oracle 数据泵 (.dmp)", "dump"),
    DB_MYSQL: ("mysqldump 导出 (.sql)", "mysqldump"),
    DB_SQLSERVER: ("SQL Server 原生备份 (.bak)", "native"),
}

# 查询窗口单次最多返回的行数
MAX_QUERY_ROWS = 5000

# Oracle 单条 SQL 的 IN 列表最多 1000 项（ORA-01795）, 按 ROWID 取数时需分块
ORACLE_IN_BATCH = 1000


def is_password_expired_error(message):
    """判断连接失败信息是否为登录密码已过期

    参数:
        message: 连接失败提示文本

    返回:
        bool: 密码已过期返回 True

    作者: user-lwl
    时间: 2026-12-24 10:20
    """
    text = str(message or '')
    return 'ORA-28001' in text.upper() or 'password has expired' in text.lower()


def default_backup_method(db_type):
    """获取指定数据库类型的备份方式

    每类数据库只保留一种官方备份方式: Oracle 用 expdp 生成 .dmp,
    MySQL 用 mysqldump 生成 .sql, SQL Server 用原生备份生成 .bak;
    未知类型退回通用 SQL 脚本方式。

    参数:
        db_type: 数据库类型（oracle / mysql / sqlserver）

    返回:
        tuple: (显示文字, 方式标识)

    作者: user-lwl
    时间: 2026-11-26 21:59
    """
    return BACKUP_METHODS.get(str(db_type or '').lower(),
                              ("SQL 脚本 (.sql)", "sql"))


def backup_method_suffix(method):
    """获取备份方式对应的文件后缀

    参数:
        method: 备份方式标识（dump / mysqldump / native / sql）

    返回:
        str: 文件后缀, 如 .dmp / .bak / .sql

    作者: user-lwl
    时间: 2026-11-26 21:59
    """
    return {
        "dump": ".dmp", "exp": ".dmp", "native": ".bak",
        "mysqldump": ".sql", "sql": ".sql",
    }.get(str(method or ''), ".sql")


class DatabaseError(Exception):
    """数据库操作异常（统一错误类型）"""
    pass


def synchronized(method):
    """串行化同一连接上的数据库访问

    同一个连接可能被界面后台任务、备份/还原线程、定时任务同时使用，
    ODBC 驱动会直接报 "连接繁忙导致另一个命令"（HY000），因此对执行入口加锁。
    锁是可重入的，内部方法互相调用不会死锁。

    参数:
        method: 被装饰的方法

    返回:
        function: 包装后的方法

    作者: user-lwl
    时间: 2026-11-24 10:55
    """
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        lock = getattr(self, '_lock', None)
        if lock is None:
            return method(self, *args, **kwargs)
        with lock:
            return method(self, *args, **kwargs)

    return wrapper


class BaseClient:
    """数据库客户端基类

    定义统一的库表浏览与数据操作接口，子类实现具体方言细节。
    """

    db_type = ""

    def __init__(self, conn_info):
        """初始化客户端

        参数:
            conn_info: 连接信息字典（host/port/username/password/database/sid 等）
        """
        self.conn_info = conn_info or {}
        self.connection = None
        # 表主键缓存: {(schema, table): [col, ...]}
        self._pk_cache = {}
        # 连接级可重入锁: 避免多线程同时操作同一连接时报"连接繁忙"
        self._lock = threading.RLock()

    # ================= 连接管理 =================
    @synchronized
    def connect(self):
        """建立连接（子类实现）

        返回:
            tuple: (是否成功, 提示信息)
        """
        raise NotImplementedError

    @synchronized
    def close(self):
        """关闭连接"""
        if self.connection is not None:
            try:
                self.connection.close()
            except Exception:
                pass
            finally:
                self.connection = None

    def is_connected(self):
        """判断当前是否已连接

        返回:
            bool: 已连接返回 True
        """
        return self.connection is not None

    @classmethod
    def test_connection(cls, conn_info):
        """测试连接可用性（建立后立即关闭）

        参数:
            conn_info: 连接信息字典

        返回:
            tuple: (是否成功, 提示信息)
        """
        client = cls(conn_info)
        try:
            ok, msg = client.connect()
            return ok, msg
        finally:
            client.close()

    # ================= 元数据 =================
    def list_schemas(self):
        """列出可浏览的库/Schema

        返回:
            list: 库名或 Schema 名列表
        """
        raise NotImplementedError

    def list_tables(self, schema):
        """列出指定库/Schema 下的表名

        参数:
            schema: 库名或 Schema 名

        返回:
            list: 表名列表
        """
        raise NotImplementedError

    def get_columns(self, schema, table):
        """获取表字段信息

        参数:
            schema: 库名或 Schema 名
            table: 表名

        返回:
            list: [{'name': 列名, 'type': 类型文本, 'nullable': bool}, ...]
        """
        raise NotImplementedError

    def empty_select_sql(self, schema, table):
        """构造只取列结构、不返回数据的查询

        用于数据字典查不到列时的兜底（默认 WHERE 1=0, Oracle 等不支持该写法的
        子类可覆写）。

        参数:
            schema: 库名或 Schema 名
            table: 表名

        返回:
            str: 查询 SQL
        """
        return f"SELECT * FROM {self.quote(schema)}.{self.quote(table)} WHERE 1=0"

    def describe_columns(self, schema, table):
        """用游标描述信息兜底获取列名

        数据字典查询（get_columns）在某些情况下会返回空（表名大小写不一致、
        视图/同义词等）, 此时若直接按空列渲染, 表格表头会退化成 1、2、3、4、5。
        这里查询 0 行, 用驱动返回的 description 拿到真实列名。

        参数:
            schema: 库名或 Schema 名
            table: 表名

        返回:
            list: [{'name','type','nullable'}, ...]; 读取失败返回空列表
        """
        if self.connection is None:
            return []
        cursor = None
        try:
            cursor = self.connection.cursor()
            cursor.execute(self.empty_select_sql(schema, table))
            if not cursor.description:
                return []
            return [{'name': str(item[0]), 'type': '', 'nullable': True}
                    for item in cursor.description]
        except Exception:
            return []
        finally:
            if cursor is not None:
                try:
                    cursor.close()
                except Exception:
                    pass

    def _columns_with_fallback(self, schema, table):
        """获取列定义, 数据字典为空时用游标描述兜底

        参数:
            schema: 库名或 Schema 名
            table: 表名

        返回:
            list: 列定义列表
        """
        columns = self.get_columns(schema, table)
        if not columns:
            columns = self.describe_columns(schema, table)
        return columns

    def get_primary_keys(self, schema, table):
        """获取表主键列（带缓存）

        参数:
            schema: 库名或 Schema 名
            table: 表名

        返回:
            list: 主键列名列表（无主键返回空列表）
        """
        key = (schema, table)
        if key not in self._pk_cache:
            self._pk_cache[key] = self._query_primary_keys(schema, table)
        return self._pk_cache[key]

    def _query_primary_keys(self, schema, table):
        """查询表主键列（子类实现）

        参数:
            schema: 库名或 Schema 名
            table: 表名

        返回:
            list: 主键列名列表
        """
        return []

    # ================= 数据查询与更新 =================
    def fetch_rows(self, schema, table, offset, limit):
        """分页读取表数据

        参数:
            schema: 库名或 Schema 名
            table: 表名
            offset: 起始行（从0开始）
            limit: 每页行数

        返回:
            dict: {
                'columns': [{'name','type'}, ...],
                'rows': [[值, ...], ...],
                'key_columns': [定位列名, ...],
                'key_values': [[定位值, ...], ...],
                'total': 总行数,
                'editable': 是否可编辑
            }
        """
        raise NotImplementedError

    @synchronized
    def update_row(self, schema, table, key_columns, key_values, changes, key_mode='pk'):
        """更新一行数据

        参数:
            schema: 库名或 Schema 名
            table: 表名
            key_columns: 定位列名列表（Oracle 为 ROWID）
            key_values: 定位值列表
            changes: {列名: 新值}
            key_mode: 定位方式 pk（主键/ROWID）或 row（无主键时按整行值匹配）

        返回:
            tuple: (是否成功, 提示信息)
        """
        raise NotImplementedError

    # ================= 通用 SQL 执行（查询窗口使用） =================
    @synchronized
    def execute_sql(self, sql):
        """执行单条 SQL 并返回结果

        用于「新建查询」窗口: SELECT 返回列与行, DML 返回影响行数。
        不自动提交, 由调用方显式 commit / rollback 控制事务。

        参数:
            sql: 单条 SQL 语句

        返回:
            tuple: (是否成功, 结果字典或错误信息)
        """
        if self.connection is None:
            return False, "连接已断开"

        cursor = None
        try:
            cursor = self.connection.cursor()
            cursor.execute(sql)
            if cursor.description:
                columns = [str(item[0]) for item in cursor.description]
                # 限制返回行数, 避免大表把内存撑爆
                rows = [list(row) for row in cursor.fetchmany(MAX_QUERY_ROWS)]
                return True, {
                    'columns': columns,
                    'rows': rows,
                    'rowcount': len(rows),
                    'is_select': True,
                    'truncated': len(rows) >= MAX_QUERY_ROWS,
                }

            affected = cursor.rowcount
            return True, {
                'columns': [],
                'rows': [],
                'rowcount': affected if affected is not None and affected >= 0 else 0,
                'is_select': False,
            }
        except Exception as e:
            return False, _friendly_error(e)
        finally:
            if cursor is not None:
                try:
                    cursor.close()
                except Exception:
                    pass

    @synchronized
    def commit(self):
        """提交当前事务

        返回:
            tuple: (是否成功, 提示信息)
        """
        try:
            self.connection.commit()
            return True, "事务已提交"
        except Exception as e:
            return False, f"提交失败: {_friendly_error(e)}"

    @synchronized
    def rollback(self):
        """回滚当前事务

        返回:
            tuple: (是否成功, 提示信息)
        """
        try:
            self.connection.rollback()
            return True, "事务已回滚"
        except Exception as e:
            return False, f"回滚失败: {_friendly_error(e)}"

    def count_rows(self, schema, table):
        """统计表总行数（子类实现）

        参数:
            schema: 库名或 Schema 名
            table: 表名

        返回:
            int: 行数
        """
        raise NotImplementedError

    # ================= 表结构（设计表） =================
    def get_table_structure(self, schema, table):
        """读取表字段的详细结构（子类实现）

        参数:
            schema: 库名或 Schema 名
            table: 表名

        返回:
            list: [{'name','type','length','decimal','nullable','default','is_pk'}, ...]
        """
        raise NotImplementedError

    def get_indexes(self, schema, table):
        """读取表的普通索引（不含主键索引, 子类实现）

        参数:
            schema: 库名或 Schema 名
            table: 表名

        返回:
            list: [{'name': 索引名, 'columns': [列名, ...], 'unique': bool}, ...]
        """
        return []

    def alter_table(self, schema, table, add_columns=None, modify_columns=None,
                    drop_columns=None, primary_key=None, add_indexes=None,
                    drop_indexes=None):
        """修改表结构（子类实现）

        参数:
            schema: 库名或 Schema 名
            table: 表名
            add_columns: 新增字段定义列表
            modify_columns: 修改后的字段定义列表（按 name 匹配原字段）
            drop_columns: 要删除的字段名列表
            primary_key: 变更后的主键列名列表; None 表示不修改主键, 空列表表示删除主键
            add_indexes: 需要新建的索引列表
            drop_indexes: 需要删除的索引名列表

        返回:
            tuple: (是否成功, 提示信息)
        """
        raise NotImplementedError

    @synchronized
    def _run_ddl(self, statements):
        """依次执行 DDL 语句

        参数:
            statements: SQL 语句列表

        返回:
            tuple: (是否成功, 提示信息)
        """
        if not statements:
            return True, "没有结构变更"

        cursor = self.connection.cursor()
        executed = 0
        try:
            for sql in statements:
                cursor.execute(sql)
                executed += 1
            self.connection.commit()
            # 主键与表结构变化后清空主键缓存, 避免数据页继续使用旧主键
            self._pk_cache.clear()
            return True, f"已执行 {executed} 条结构变更语句"
        except Exception as e:
            try:
                self.connection.rollback()
            except Exception:
                pass
            return False, f"第 {executed + 1} 条变更失败: {_friendly_error(e)}"
        finally:
            cursor.close()

    # ================= 库/表管理（新建与删除） =================
    def qualified_name(self, schema, table):
        """构造带库/Schema 前缀的完整表名

        参数:
            schema: 库名或 Schema 名
            table: 表名

        返回:
            str: 完整表名（标识符已按方言加引号）
        """
        return f"{self.quote(schema)}.{self.quote(table)}"

    def supports_database_ddl(self):
        """是否支持在界面中新建/删除数据库

        Oracle 的 Schema 与数据库用户绑定, 没有独立的"库"概念, 由子类覆写为 False。

        返回:
            bool: 支持返回 True
        """
        return True

    def supports_create_user(self):
        """是否支持在界面中新建数据库用户

        Oracle 的 Schema 与数据库用户绑定, 新建用户等价于新建 Schema, 由子类覆写为 True;
        MySQL / SQL Server 的用户权限模型不同, 不提供图形化建用户。

        返回:
            bool: 支持返回 True, 默认 False
        """
        return False

    def list_tablespaces(self, temporary=False):
        """列出可用的表空间

        参数:
            temporary: True 返回临时表空间, False 返回永久表空间

        返回:
            list: 表空间名列表
        """
        return []

    def get_default_tablespaces(self):
        """读取实例默认的表空间

        返回:
            tuple: (默认永久表空间, 默认临时表空间)
        """
        return '', ''

    def create_user(self, name, password, default_tablespace='',
                    temp_tablespace='', grant_roles=None):
        """新建数据库用户

        参数:
            name: 用户名
            password: 密码
            default_tablespace: 默认表空间
            temp_tablespace: 临时表空间
            grant_roles: 需要授予的角色列表

        返回:
            tuple: (是否成功, 提示信息)
        """
        return False, "当前数据库不支持在界面中新建用户"

    def drop_user(self, name, cascade=True):
        """删除数据库用户

        参数:
            name: 用户名
            cascade: 是否连同该用户下的对象一起删除

        返回:
            tuple: (是否成功, 提示信息)
        """
        return False, "当前数据库不支持在界面中删除用户"

    def list_charsets(self):
        """列出可用的字符集

        MySQL 通过 information_schema 读取, 其它数据库没有该概念, 返回空列表。

        返回:
            list: [{'name': 字符集名, 'default_collation': 默认排序规则}, ...]
        """
        return []

    def list_collations(self, charset=''):
        """列出可用的排序规则

        参数:
            charset: 只返回该字符集的排序规则, 为空返回全部

        返回:
            list: [{'name': 排序规则名, 'charset': 所属字符集, 'is_default': 是否默认}, ...]
        """
        return []

    def create_database(self, name, charset='', collation=''):
        """新建数据库

        参数:
            name: 库名
            charset: 字符集（MySQL 生效, 其它数据库忽略）
            collation: 排序规则（MySQL 生效, 其它数据库忽略）

        返回:
            tuple: (是否成功, 提示信息)
        """
        return self._run_ddl([f"CREATE DATABASE {self.quote(name)}"])

    def drop_database(self, name):
        """删除数据库

        参数:
            name: 库名

        返回:
            tuple: (是否成功, 提示信息)
        """
        return self._run_ddl([f"DROP DATABASE {self.quote(name)}"])

    def drop_table(self, schema, table):
        """删除表

        参数:
            schema: 库名或 Schema 名
            table: 表名

        返回:
            tuple: (是否成功, 提示信息)
        """
        return self._run_ddl([f"DROP TABLE {self.qualified_name(schema, table)}"])

    def _create_column_sql(self, column):
        """建表时使用的列定义（追加非空约束）

        参数:
            column: {'name','type','length','decimal','nullable','is_pk'}
                    is_pk 为 True 的字段属于主键, 必须非空

        返回:
            str: 列定义
        """
        sql = self._column_sql(column)
        if column.get('nullable', True) is False or column.get('is_pk'):
            sql += " NOT NULL"
        return sql

    # ================= 建表与批量导入 =================
    @synchronized
    def create_table(self, schema, table, columns, indexes=None):
        """按字段定义创建表（子类实现）

        参数:
            schema: 库名或 Schema 名
            table: 表名
            columns: [{'name','type','length','decimal','is_pk'}, ...]
                     type 取 C（字符）/ N（数值）/ D（日期）/ L（逻辑）
            indexes: 建表后同时创建的普通索引列表

        返回:
            tuple: (是否成功, 提示信息)
        """
        raise NotImplementedError

    @synchronized
    def insert_rows(self, schema, table, columns, rows):
        """批量插入数据（子类实现）

        参数:
            schema: 库名或 Schema 名
            table: 表名
            columns: 字段定义列表（与 rows 的列顺序一致）
            rows: 值列表的列表

        返回:
            tuple: (是否成功, 提示信息)
        """
        raise NotImplementedError

    def fetch_all(self, schema, table, batch_size=2000, progress_cb=None):
        """分批读取整表数据（供导出/备份使用）

        参数:
            schema: 库名或 Schema 名
            table: 表名
            batch_size: 单批行数
            progress_cb: 进度回调（已读取行数）

        返回:
            dict: {'columns': [...], 'rows': [[...], ...], 'key_columns': [...], 'key_values': [...]}
        """
        first = self.fetch_rows(schema, table, 0, batch_size)
        columns = first['columns']
        rows = list(first['rows'])
        key_columns = first['key_columns']
        key_values = list(first['key_values'])
        total = first['total']

        while len(rows) < total:
            page = self.fetch_rows(schema, table, len(rows), batch_size)
            if not page['rows']:
                break
            rows.extend(page['rows'])
            key_values.extend(page['key_values'])
            if progress_cb:
                progress_cb(len(rows), total)

        return {
            'columns': columns,
            'rows': rows,
            'key_columns': key_columns,
            'key_values': key_values,
            'total': total,
        }

    # ================= SQL 片段构造（便于单元测试） =================
    def quote(self, name):
        """对标识符加引号（子类实现）

        参数:
            name: 标识符

        返回:
            str: 加引号后的标识符
        """
        raise NotImplementedError

    def build_page_sql(self, schema, table, offset, limit):
        """构造分页查询 SQL（子类实现）

        参数:
            schema: 库名或 Schema 名
            table: 表名
            offset: 起始行
            limit: 每页行数

        返回:
            tuple: (SQL 文本, 参数列表)
        """
        raise NotImplementedError

    def build_update_sql(self, schema, table, key_columns, changes):
        """构造 UPDATE SQL（子类实现）

        参数:
            schema: 库名或 Schema 名
            table: 表名
            key_columns: 定位列名列表
            changes: {列名: 新值}

        返回:
            tuple: (SQL 文本, 参数列表)
        """
        raise NotImplementedError

    def build_count_sql(self, schema, table):
        """构造统计行数 SQL（子类实现）

        参数:
            schema: 库名或 Schema 名
            table: 表名

        返回:
            tuple: (SQL 文本, 参数列表)
        """
        raise NotImplementedError


# ======================================================================
# Oracle 客户端
# ======================================================================
# thick 模式初始化状态缓存: 避免每次连接都重复扫描客户端目录
_THICK_STATE = {"checked": False, "ok": False, "lib_dir": None}


def _candidate_client_dirs():
    """列出可能包含 Oracle 客户端库（oci.dll / libclntsh）的目录

    依次收集 ORACLE_HOME、PATH、Windows 注册表、Linux 常见安装路径。
    注意: 只是定位客户端库文件位置，不会读取 tnsnames.ora / sqlnet.ora。

    返回:
        list: 去重后的目录列表（找不到时为空列表）
    """
    import os

    dirs = []

    def _add(path):
        if path and path not in dirs and os.path.isdir(path):
            dirs.append(path)

    # 1. ORACLE_HOME 及其 bin 目录
    oracle_home = os.environ.get("ORACLE_HOME")
    if oracle_home:
        _add(oracle_home)
        _add(os.path.join(oracle_home, "bin"))

    # 2. PATH 中确实含客户端库的目录（Windows 为 oci.dll, Linux 为 libclntsh.so）
    for entry in (os.environ.get("PATH") or "").split(os.pathsep):
        if not entry:
            continue
        if (os.path.exists(os.path.join(entry, "oci.dll"))
                or os.path.exists(os.path.join(entry, "libclntsh.so"))):
            _add(entry)

    # 3. Windows 注册表中的 ORACLE_HOME
    if os.name == "nt":
        try:
            import winreg
        except ImportError:
            winreg = None
        if winreg is not None:
            for root_path in ("SOFTWARE\\ORACLE", "SOFTWARE\\WOW6432Node\\ORACLE"):
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root_path) as root_key:
                        index = 0
                        while True:
                            try:
                                sub_name = winreg.EnumKey(root_key, index)
                            except OSError:
                                break
                            index += 1
                            try:
                                with winreg.OpenKey(root_key, sub_name) as sub_key:
                                    try:
                                        home = winreg.QueryValueEx(sub_key, "ORACLE_HOME")[0]
                                    except OSError:
                                        continue
                                    _add(home)
                                    _add(os.path.join(home, "bin"))
                            except OSError:
                                continue
                except OSError:
                    continue

    # 4. Linux Instant Client 常见路径
    if os.name != "nt":
        import glob
        for pattern in ("/usr/lib/oracle/*/client64/lib", "/usr/lib/oracle/*/client/lib",
                        "/opt/oracle/instantclient*"):
            for path in glob.glob(pattern):
                _add(path)

    return dirs


class OracleClient(BaseClient):
    """Oracle 客户端

    特点: 使用 ROWID 定位行（无需主键即可编辑），兼容 Oracle 11g 分页语法。
    连接默认使用 python-oracledb 的 thin 模式（纯 Python 协议实现），
    直接按主机/端口/服务名连接，不读取 tnsnames.ora、sqlnet.ora，也不依赖 ORACLE_HOME。
    """

    db_type = DB_ORACLE

    # thin 模式无法完成连接的错误码（例如 Oracle 11g 的旧认证算法），需要 thick 模式
    _THICK_REQUIRED_MARKS = ("DPY-3010", "DPY-3011", "DPY-3012", "DPY-3013",
                             "DPY-3014", "DPY-3015", "DPY-3016", "DPY-3017")
    # 通常是"把 SID 当成服务名"导致的错误，可换用 SID 描述符再试
    _SERVICE_NAME_ERROR_MARKS = ("ORA-12505", "ORA-12514")

    @synchronized
    def connect(self, new_password=None):
        """建立 Oracle 连接（thin 直连，不依赖本地客户端配置）

        连接参数全部来自界面配置：
            host      主机地址
            port      监听端口（默认 1521）
            sid       SID 或服务名，也可直接填完整连接描述符
            username  用户名
            password  密码
            new_password 登录密码已过期时通过 newpassword 参数传入新密码,
                         认证成功的同时由数据库完成密码修改

        返回:
            tuple: (是否成功, 提示信息)
        """
        try:
            import oracledb as driver
        except ImportError:
            try:
                import cx_Oracle as driver
            except ImportError:
                return False, "缺少 Oracle 驱动，请安装 oracledb"

        self._driver = driver
        self._driver_error = driver.DatabaseError

        info = self.conn_info
        host = (info.get('host') or '').strip()
        port = int(info.get('port') or 1521)
        sid = (info.get('sid') or info.get('database') or '').strip()
        user = (info.get('username') or '').strip()
        password = info.get('password') or ''

        if not host or not sid or not user:
            return False, "主机、SID/服务名、用户名不能为空"

        # 依次尝试: 服务名（EZConnect） -> SID 描述符
        dsns = [self.build_dsn(host, port, sid)]
        try:
            sid_dsn = driver.makedsn(host, port, sid=sid)
            if sid_dsn not in dsns:
                dsns.append(sid_dsn)
        except Exception:
            # makedsn 不可用（例如 cx_Oracle 较老版本）时只保留 EZConnect
            pass

        connect_kwargs = {"user": user, "password": password}
        if new_password:
            # python-oracledb 使用 newpassword 参数; cx_Oracle 使用 new_password
            if getattr(driver, '__name__', '') == 'cx_Oracle':
                connect_kwargs['new_password'] = new_password
            else:
                connect_kwargs['newpassword'] = new_password

        last_error = None
        for dsn in dsns:
            # 注意: oracledb 2.x 起 connect() 只允许 dsn 一个位置参数,
            # 用户名/密码必须用关键字传递, 否则会报 "takes 0 to 1 positional arguments"
            try:
                self.connection = driver.connect(dsn=dsn, **connect_kwargs)
                return True, f"连接成功: {user}@{dsn}"
            except Exception as e:
                last_error = e

            # Oracle 11g 等旧库不支持 thin 模式: 本机若装有客户端库则切 thick 重试一次
            if self.need_thick_mode(last_error):
                if self.init_thick_mode(driver):
                    try:
                        self.connection = driver.connect(dsn=dsn, **connect_kwargs)
                        return True, f"连接成功(thick 模式): {user}@{dsn}"
                    except Exception as e:
                        last_error = e

            # 只有服务名/SID 相关错误才值得换另一种描述符重试
            if not self.is_service_name_error(last_error):
                break

        self.connection = None
        return False, f"连接失败: {self.describe_error(last_error)}"

    @staticmethod
    def build_dsn(host, port, sid):
        """拼接连接描述符（EZConnect 形式，无需 tnsnames.ora）

        参数:
            host: 主机地址
            port: 监听端口
            sid: SID 或服务名；若填入完整描述符/URL 则原样使用

        返回:
            str: 连接描述符
        """
        text = str(sid).strip()
        # 用户直接填了完整描述符或 //host:port/service 形式，原样使用
        if text.startswith("(") or text.startswith("//") or "/" in text or ":" in text:
            return text
        return f"{host}:{port}/{text}"

    @staticmethod
    def need_thick_mode(exc):
        """判断异常是否表示需要 thick 模式

        参数:
            exc: 连接异常

        返回:
            bool: 需要 thick 模式返回 True
        """
        text = str(exc or "")
        return any(mark in text for mark in OracleClient._THICK_REQUIRED_MARKS)

    @staticmethod
    def is_service_name_error(exc):
        """判断异常是否属于"服务名/SID 不匹配"

        参数:
            exc: 连接异常

        返回:
            bool: 换用另一种描述符可能成功时返回 True
        """
        text = str(exc or "")
        return any(mark in text for mark in OracleClient._SERVICE_NAME_ERROR_MARKS)

    @staticmethod
    def init_thick_mode(driver):
        """尝试初始化 thick 模式（仅在 thin 不可用时作为兜底）

        先让驱动按 PATH / ORACLE_HOME 自行查找，失败后再逐个尝试扫描到的
        客户端目录（注册表、ORACLE_HOME、Instant Client 常见路径）。
        只定位库文件，不读取 tnsnames.ora 等配置。

        参数:
            driver: oracledb / cx_Oracle 模块

        返回:
            bool: 初始化成功返回 True
        """
        if _THICK_STATE["checked"]:
            return _THICK_STATE["ok"]

        _THICK_STATE["checked"] = True

        # 1. 驱动自行查找（PATH / ORACLE_HOME / LD_LIBRARY_PATH）
        try:
            driver.init_oracle_client()
            _THICK_STATE.update(ok=True, lib_dir=None)
            return True
        except Exception:
            pass

        # 2. 逐个候选目录显式指定 lib_dir
        for lib_dir in _candidate_client_dirs():
            try:
                driver.init_oracle_client(lib_dir=lib_dir)
                _THICK_STATE.update(ok=True, lib_dir=lib_dir)
                return True
            except Exception:
                continue

        _THICK_STATE.update(ok=False, lib_dir=None)
        return False

    @staticmethod
    def describe_error(exc):
        """把 Oracle 连接异常转换为带排查建议的提示

        参数:
            exc: 原始异常

        返回:
            str: 提示文本
        """
        if exc is None:
            return "未知错误"

        text = _friendly_error(exc)
        hints = (
            ("DPY-3010", "该库为 11g 及更早版本，只能用 thick 模式；"
                         "本机未找到可用的 Oracle 客户端库（需 11.2 以上），请安装 Instant Client"),
            ("DPY-3016", "缺少 cryptography 依赖，thin 模式不可用；"
                         "程序已尝试自动切换 thick 模式，若仍失败请安装 Oracle 客户端库"),
            ("DPI-1050", "本机 Oracle 客户端版本过低（oracledb 4.x 需 19.1+），"
                         "请安装 19c 及以上客户端，或改用 oracledb 3.x"),
            ("ORA-12154", "无法解析连接标识符，请检查主机/端口/服务名"),
            ("ORA-12541", "监听程序未启动，或端口填写错误"),
            ("ORA-12514", "监听程序不认识该服务名，请确认填的是服务名还是 SID"),
            ("ORA-12505", "监听程序不认识该 SID，请确认填的是 SID 还是服务名"),
            ("ORA-01017", "用户名或密码错误"),
            ("ORA-28001", "登录密码已过期，请按提示输入新密码完成修改"),
            ("ORA-28040", "数据库与客户端认证协议不匹配，请检查数据库 SQLNET.ALLOWED_LOGON_VERSION 设置"),
            ("DPY-6005", "无法连接数据库，请检查网络、防火墙与主机地址"),
            ("DPY-6000", "无法连接数据库，请检查主机与端口"),
            ("DPY-6001", "连接被拒绝，请确认监听端口是否正确"),
        )
        for code, hint in hints:
            if code in text:
                return f"{text}（{hint}）"
        return text

    def quote(self, name):
        """Oracle 标识符加双引号

        参数:
            name: 标识符

        返回:
            str: 加引号后的标识符
        """
        return '"' + str(name).replace('"', '""') + '"'

    @synchronized
    def _fetch(self, sql, params=None):
        """执行查询并返回全部行

        参数:
            sql: SQL 文本
            params: 参数

        返回:
            list: 行列表
        """
        cursor = self.connection.cursor()
        try:
            cursor.execute(sql, params or [])
            return cursor.fetchall()
        finally:
            cursor.close()

    def list_directories(self):
        """列出当前账号可用的目录对象（数据泵使用）

        数据泵在数据库服务器端读写文件, 通过 DIRECTORY 对象把服务器路径
        映射成名称, 列出后用户可以直接选, 不必记对象名。

        返回:
            list: [{'name': 目录名, 'path': 服务器路径}]

        作者: user-lwl
        时间: 2026-11-24 11:40
        """
        try:
            rows = self._fetch(
                "SELECT directory_name, directory_path FROM all_directories "
                "ORDER BY directory_name")
        except Exception:
            return []
        return [{'name': row[0], 'path': row[1]} for row in rows]

    def list_schemas(self):
        """列出当前账号可访问的 Schema

        普通账号只返回登录用户自己的 Schema（与 PL/SQL 的"我的对象"一致）;
        具备 DBA / SELECT ANY TABLE 等权限的账号（如 system、sys）才列出全部用户,
        避免普通用户看到一堆无权访问的其他用户。

        返回:
            list: Schema 名列表（当前用户排在最前）
        """
        current = ''
        try:
            rows = self._fetch("SELECT USER FROM dual")
            current = rows[0][0] if rows else ''
        except Exception:
            current = str(self.conn_info.get('username') or '').upper()

        privileged = False
        try:
            rows = self._fetch(
                "SELECT COUNT(*) FROM session_privs WHERE privilege IN "
                "('SELECT ANY TABLE', 'SELECT ANY DICTIONARY', 'DBA', 'SYSDBA')")
            privileged = bool(rows and rows[0][0])
        except Exception:
            privileged = False

        if not privileged:
            return [current] if current else []

        rows = self._fetch("SELECT username FROM all_users ORDER BY username")
        names = [r[0] for r in rows]
        if current in names:
            names.remove(current)
            names.insert(0, current)
        return names

    def list_tables(self, schema):
        """列出指定 Schema 下的表

        参数:
            schema: Schema 名

        返回:
            list: 表名列表
        """
        rows = self._fetch(
            "SELECT table_name FROM all_tables WHERE owner = :1 ORDER BY table_name",
            [schema.upper()])
        return [r[0] for r in rows]

    def get_columns(self, schema, table):
        """获取 Oracle 表字段信息

        参数:
            schema: Schema 名
            table: 表名

        返回:
            list: 字段列表
        """
        rows = self._fetch(
            "SELECT column_name, data_type, data_length, data_precision, data_scale, nullable "
            "FROM all_tab_columns WHERE owner = :1 AND table_name = :2 ORDER BY column_id",
            [schema.upper(), table.upper()])
        columns = []
        for name, dtype, dlen, prec, scale, nullable in rows:
            type_text = self._format_type(dtype, dlen, prec, scale)
            columns.append({
                'name': name,
                'type': type_text,
                'nullable': (nullable == 'Y'),
            })
        return columns

    def empty_select_sql(self, schema, table):
        """构造 Oracle 的零行查询（Oracle 不支持 WHERE 1=0）

        参数:
            schema: Schema 名
            table: 表名

        返回:
            str: 查询 SQL
        """
        return (f"SELECT * FROM {self.quote(schema)}.{self.quote(table)} "
                f"WHERE ROWNUM <= 0")

    @staticmethod
    def _format_type(dtype, dlen, prec, scale):
        """将 Oracle 类型描述拼接为可读类型文本

        参数:
            dtype: 数据类型
            dlen: 长度
            prec: 精度
            scale: 小数位

        返回:
            str: 类型文本（如 VARCHAR2(20)）
        """
        dtype = (dtype or "").upper()
        if dtype in ("VARCHAR2", "VARCHAR", "CHAR", "NCHAR", "NVARCHAR2", "RAW"):
            return f"{dtype}({dlen})"
        if dtype == "NUMBER" and prec:
            if scale:
                return f"NUMBER({prec},{scale})"
            return f"NUMBER({prec})"
        if dtype in ("CLOB", "BLOB", "NCLOB", "DATE", "TIMESTAMP", "FLOAT", "LONG"):
            return dtype
        return dtype

    def _query_primary_keys(self, schema, table):
        """查询 Oracle 主键列

        参数:
            schema: Schema 名
            table: 表名

        返回:
            list: 主键列名列表
        """
        rows = self._fetch(
            "SELECT acc.column_name FROM all_constraints ac "
            "JOIN all_cons_columns acc ON ac.owner = acc.owner AND ac.constraint_name = acc.constraint_name "
            "WHERE ac.owner = :1 AND ac.table_name = :2 AND ac.constraint_type = 'P' "
            "ORDER BY acc.position",
            [schema.upper(), table.upper()])
        return [r[0] for r in rows]

    def build_count_sql(self, schema, table):
        """构造 Oracle 计数 SQL

        参数:
            schema: Schema 名
            table: 表名

        返回:
            tuple: (SQL 文本, 参数列表)
        """
        sql = f"SELECT COUNT(*) FROM {self.quote(schema)}.{self.quote(table)}"
        return sql, []

    def count_rows(self, schema, table):
        """统计 Oracle 表行数

        参数:
            schema: Schema 名
            table: 表名

        返回:
            int: 行数
        """
        sql, params = self.build_count_sql(schema, table)
        rows = self._fetch(sql, params)
        return int(rows[0][0]) if rows else 0

    def build_page_sql(self, schema, table, offset, limit):
        """构造 Oracle 11g 兼容的分页 ROWID 查询

        参数:
            schema: Schema 名
            table: 表名
            offset: 起始行
            limit: 每页行数

        返回:
            tuple: (SQL 文本, 参数列表)
        """
        full = f"{self.quote(schema)}.{self.quote(table)}"
        sql = (
            "SELECT rid FROM ("
            "  SELECT ROWID rid, ROWNUM rn FROM ("
            f"    SELECT ROWID FROM {full} ORDER BY ROWID"
            "  ) WHERE ROWNUM <= :1"
            ") WHERE rn > :2"
        )
        return sql, [offset + limit, offset]

    def fetch_rows(self, schema, table, offset, limit):
        """分页读取 Oracle 表数据（ROWID 定位，支持无主键表编辑）

        参数:
            schema: Schema 名
            table: 表名
            offset: 起始行
            limit: 每页行数

        返回:
            dict: 数据页结果
        """
        total = self.count_rows(schema, table)
        columns = self._columns_with_fallback(schema, table)

        if total == 0:
            return {
                'columns': columns,
                'rows': [],
                'key_columns': ['ROWID'],
                'key_values': [],
                'total': 0,
                'editable': True,
            }

        # 第一步: 分页取 ROWID
        rowid_sql, rowid_params = self.build_page_sql(schema, table, offset, limit)
        rowid_rows = self._fetch(rowid_sql, rowid_params)
        rowids = [r[0] for r in rowid_rows]

        if not rowids:
            return {
                'columns': columns,
                'rows': [],
                'key_columns': ['ROWID'],
                'key_values': [],
                'total': total,
                'editable': True,
            }

        # 第二步: 按 ROWID 取整行数据
        # Oracle 单条 SQL 的 IN 列表最多 1000 项, 导出等场景一页可能取几千行,
        # 必须按 1000 个 ROWID 分块查询, 否则报 ORA-01795
        full = f"{self.quote(schema)}.{self.quote(table)}"
        data_by_rowid = {}
        for start in range(0, len(rowids), ORACLE_IN_BATCH):
            chunk = rowids[start:start + ORACLE_IN_BATCH]
            binds = {f"r{i}": rid for i, rid in enumerate(chunk)}
            in_clause = ", ".join(f":r{i}" for i in range(len(chunk)))
            data_sql = (
                f"SELECT t.*, t.ROWID AS \"__RID__\" FROM {full} t "
                f"WHERE t.ROWID IN ({in_clause})"
            )
            for data_row in self._fetch(data_sql, binds):
                values = list(data_row)
                rid = values.pop()  # 最后一列是 ROWID
                data_by_rowid[str(rid)] = (rid, values)

        # 按第一步的 ROWID 顺序还原行, 保证翻页顺序稳定
        rows = []
        key_values = []
        for rid in rowids:
            item = data_by_rowid.get(str(rid))
            if item is None:
                continue
            rows.append(item[1])
            key_values.append([item[0]])

        return {
            'columns': columns,
            'rows': rows,
            'key_columns': ['ROWID'],
            'key_values': key_values,
            'total': total,
            'editable': True,
        }

    def build_update_sql(self, schema, table, key_columns, changes):
        """构造 Oracle UPDATE SQL（按 ROWID 定位）

        参数:
            schema: Schema 名
            table: 表名
            key_columns: 定位列（ROWID）
            changes: {列名: 新值}

        返回:
            tuple: (SQL 文本, 参数列表)
        """
        sets = ", ".join(f"{self.quote(col)} = :v{i}" for i, col in enumerate(changes))
        sql = f"UPDATE {self.quote(schema)}.{self.quote(table)} SET {sets} WHERE ROWID = :rid"
        params = list(changes.values()) + [key_columns]
        return sql, params

    @synchronized
    def update_row(self, schema, table, key_columns, key_values, changes, key_mode='pk'):
        """更新 Oracle 单行数据

        参数:
            schema: Schema 名
            table: 表名
            key_columns: ['ROWID']
            key_values: [rowid]
            changes: {列名: 新值}
            key_mode: 定位方式（Oracle 统一用 ROWID, 此参数保持接口一致）

        返回:
            tuple: (是否成功, 提示信息)
        """
        if not changes:
            return True, "无变更"

        sets = ", ".join(f"{self.quote(col)} = :v{i}" for i, col in enumerate(changes))
        sql = f"UPDATE {self.quote(schema)}.{self.quote(table)} SET {sets} WHERE ROWID = :rid"

        cursor = self.connection.cursor()
        try:
            binds = {f"v{i}": val for i, val in enumerate(changes.values())}
            binds['rid'] = key_values[0]
            cursor.execute(sql, binds)
            affected = cursor.rowcount
            self.connection.commit()
            return True, f"已更新 {affected} 行"
        except Exception as e:
            try:
                self.connection.rollback()
            except Exception:
                pass
            return False, f"更新失败: {_friendly_error(e)}"
        finally:
            cursor.close()

    # ================= 表结构（设计表） =================
    def get_table_structure(self, schema, table):
        """读取 Oracle 表字段结构

        参数:
            schema: Schema 名
            table: 表名

        返回:
            list: [{'name','type','length','decimal','nullable','default','is_pk'}, ...]
        """
        sql = (
            "SELECT c.column_name, c.data_type, c.data_length, c.char_length, "
            "c.data_precision, c.data_scale, c.nullable, c.data_default, "
            "(SELECT COUNT(*) FROM all_constraints k JOIN all_cons_columns cc "
            "  ON k.owner = cc.owner AND k.constraint_name = cc.constraint_name "
            "  WHERE k.constraint_type = 'P' AND k.owner = c.owner "
            "    AND k.table_name = c.table_name AND cc.column_name = c.column_name) AS is_pk "
            "FROM all_tab_columns c "
            "WHERE c.owner = :1 AND c.table_name = :2 "
            "ORDER BY c.column_id")
        rows = self._fetch(sql, [schema.upper(), table.upper()])

        result = []
        for row in rows:
            (name, data_type, data_length, char_length, precision, scale,
             nullable, default, is_pk) = row
            type_text = str(data_type).upper()
            default_text = str(default).strip() if default is not None else ''

            if 'DATE' in type_text or 'TIMESTAMP' in type_text:
                field_type, length, decimal = 'D', 8, 0
            elif any(key in type_text for key in ('NUMBER', 'FLOAT', 'INT', 'DECIMAL')):
                field_type = 'N'
                length = int(precision or data_length or 20)
                decimal = int(scale or 0)
            else:
                # 字符型优先用字符长度, 避免 AL32UTF8 下字节长度翻倍
                field_type = 'C'
                length = int(char_length or data_length or 200)
                decimal = 0

            result.append({
                'name': str(name),
                'type': field_type,
                'length': length,
                'decimal': decimal,
                'nullable': str(nullable).upper() == 'Y',
                'default': default_text,
                'is_pk': int(is_pk or 0) > 0,
                'source_type': f"{data_type}({data_length})",
            })
        return result

    def get_indexes(self, schema, table):
        """读取 Oracle 表普通索引（不含主键/唯一约束自动生成的索引）

        参数:
            schema: Schema 名
            table: 表名

        返回:
            list: [{'name','columns':[...],'unique':bool}, ...]

        作者: user-lwl
        时间: 2026-12-24 10:35
        """
        sql = (
            "SELECT i.index_name, i.uniqueness, ic.column_position, ic.column_name "
            "FROM all_indexes i "
            "JOIN all_ind_columns ic ON i.owner = ic.index_owner "
            "  AND i.index_name = ic.index_name "
            "WHERE i.table_owner = :1 AND i.table_name = :2 "
            "AND i.index_type NOT IN ('LOB', 'DOMAIN', 'IOT - TOP') "
            "AND i.index_type NOT LIKE 'FUNCTION-BASED%' "
            "AND NOT EXISTS (SELECT 1 FROM all_constraints c "
            "  WHERE c.owner = i.owner AND c.index_name = i.index_name "
            "  AND c.constraint_type IN ('P', 'U')) "
            "ORDER BY i.index_name, ic.column_position")
        rows = self._fetch(sql, [schema.upper(), table.upper()])
        result = []
        mapping = {}
        for row in rows:
            name, uniqueness, _pos, column = row
            key = str(name)
            item = mapping.get(key)
            if item is None:
                item = {'name': key, 'columns': [],
                        'unique': str(uniqueness).upper() == 'UNIQUE'}
                mapping[key] = item
                result.append(item)
            if column is not None:
                item['columns'].append(str(column))
        return result

    def alter_table(self, schema, table, add_columns=None, modify_columns=None,
                    drop_columns=None, primary_key=None, add_indexes=None,
                    drop_indexes=None):
        """修改 Oracle 表结构（字段 / 主键 / 普通索引）

        参数:
            schema: Schema 名
            table: 表名
            add_columns: 新增字段定义
            modify_columns: 修改后的字段定义（按 name 匹配）
            drop_columns: 要删除的字段名
            primary_key: 变更后的主键列名列表; None 不修改, 空列表删除主键
            add_indexes: 需要新建的普通索引
            drop_indexes: 需要删除的索引名列表

        返回:
            tuple: (是否成功, 提示信息)
        """
        full = f"{self.quote(schema)}.{self.quote(table)}"
        statements = []

        if add_columns:
            defs = []
            for column in add_columns:
                null_sql = "" if column.get('nullable', True) else " NOT NULL"
                defs.append(self._column_sql(column) + null_sql)
            statements.append(f"ALTER TABLE {full} ADD ({', '.join(defs)})")

        # 主键变化时先删旧主键: 否则旧主键字段改可空/改类型会被约束挡住
        pk_changed = False
        if primary_key is not None:
            current_pk = self._query_primary_keys(schema, table)
            desired_pk = [str(col) for col in primary_key]
            pk_changed = ([c.upper() for c in current_pk]
                          != [c.upper() for c in desired_pk])
            if pk_changed and current_pk:
                statements.append(f"ALTER TABLE {full} DROP PRIMARY KEY")

        for column in modify_columns or []:
            # Oracle 的 MODIFY 中显式写 NULL 会报 ORA-01451, 允许空时只能省略
            suffix = "" if column.get('nullable', True) else " NOT NULL"
            statements.append(
                f"ALTER TABLE {full} MODIFY ({self._column_sql(column)}{suffix})")

        for name in drop_indexes or []:
            statements.append(f"DROP INDEX {self.quote(schema)}.{self.quote(name)}")

        for name in drop_columns or []:
            statements.append(f"ALTER TABLE {full} DROP COLUMN {self.quote(name)}")

        if pk_changed and primary_key:
            cols = ", ".join(self.quote(col) for col in primary_key)
            statements.append(f"ALTER TABLE {full} ADD PRIMARY KEY ({cols})")

        for index in add_indexes or []:
            unique = "UNIQUE " if index.get('unique') else ""
            cols = ", ".join(self.quote(col) for col in (index.get('columns') or []))
            statements.append(
                f"CREATE {unique}INDEX {self.quote(schema)}.{self.quote(index['name'])} "
                f"ON {full} ({cols})")

        return self._run_ddl(statements)

    # ================= 库管理 =================
    def supports_database_ddl(self):
        """Oracle 不支持在界面里新建/删除数据库

        返回:
            bool: 固定返回 False
        """
        return False

    def supports_create_user(self):
        """Oracle 支持界面新建用户（Schema 即用户）

        返回:
            bool: 固定返回 True
        """
        return True

    def list_tablespaces(self, temporary=False):
        """列出当前实例的表空间

        参数:
            temporary: True 返回临时表空间, False 返回永久表空间

        返回:
            list: 表空间名（USERS / TEMP 排在最前）
        """
        try:
            if temporary:
                rows = self._fetch(
                    "SELECT tablespace_name FROM dba_tablespaces "
                    "WHERE contents = 'TEMPORARY' ORDER BY tablespace_name")
            else:
                rows = self._fetch(
                    "SELECT tablespace_name FROM dba_tablespaces "
                    "WHERE contents IN ('PERMANENT', 'UNDO') ORDER BY tablespace_name")
            names = [str(r[0]) for r in rows]
        except Exception:
            # 无 DBA 权限时退回当前账号可见的表空间, 至少让界面能填
            try:
                rows = self._fetch(
                    "SELECT tablespace_name FROM user_tablespaces ORDER BY tablespace_name")
                names = [str(r[0]) for r in rows]
            except Exception:
                return []

        preferred = 'TEMP' if temporary else 'USERS'
        if preferred in names:
            names.remove(preferred)
            names.insert(0, preferred)
        return names

    def get_default_tablespaces(self):
        """读取数据库默认的永久/临时表空间

        返回:
            tuple: (默认永久表空间, 默认临时表空间), 读取失败时回退 USERS / TEMP
        """
        permanent, temporary = 'USERS', 'TEMP'
        try:
            rows = self._fetch(
                "SELECT property_name, property_value FROM database_properties "
                "WHERE property_name IN ('DEFAULT_PERMANENT_TABLESPACE', "
                "'DEFAULT_TEMP_TABLESPACE')")
            for name, value in rows:
                key = str(name).upper()
                if key == 'DEFAULT_PERMANENT_TABLESPACE' and value:
                    permanent = str(value)
                elif key == 'DEFAULT_TEMP_TABLESPACE' and value:
                    temporary = str(value)
        except Exception:
            pass
        return permanent, temporary

    def create_user(self, name, password, default_tablespace='',
                    temp_tablespace='', grant_roles=None):
        """新建 Oracle 用户（即 Schema）

        参数:
            name: 用户名
            password: 密码
            default_tablespace: 默认表空间（为空则不指定）
            temp_tablespace: 临时表空间（为空则不指定）
            grant_roles: 需要授予的角色（如 CONNECT / RESOURCE）

        返回:
            tuple: (是否成功, 提示信息)
        """
        raw = str(name or '').strip()
        pwd = str(password or '')
        if not raw:
            return False, "用户名不能为空"
        # Oracle 中未加引号的用户名等价于大写, 这里统一转大写;
        # 显式写成 "xxx" 时保留原样, 支持创建大小写混合的用户
        if raw.startswith('"') and raw.endswith('"') and len(raw) > 2:
            user = raw[1:-1]
        else:
            user = raw.upper()
        if not pwd:
            return False, "密码不能为空"

        sql = f"CREATE USER {self.quote(user)} IDENTIFIED BY {self.quote(pwd)}"
        if default_tablespace:
            sql += f" DEFAULT TABLESPACE {self.quote(default_tablespace)}"
        if temp_tablespace:
            sql += f" TEMPORARY TABLESPACE {self.quote(temp_tablespace)}"

        statements = [sql]
        for role in (grant_roles or []):
            role_name = str(role).strip().upper()
            if role_name:
                statements.append(f"GRANT {role_name} TO {self.quote(user)}")

        ok, message = self._run_ddl(statements)
        if not ok:
            return False, message

        # 不设配额时新用户建表会报 ORA-01950, 这里顺手放开; 失败不视为整体失败
        notes = []
        if default_tablespace:
            quota_ok, quota_msg = self._run_ddl([
                f"ALTER USER {self.quote(user)} QUOTA UNLIMITED ON "
                f"{self.quote(default_tablespace)}"])
            if not quota_ok:
                notes.append(f"表空间配额未设置（{quota_msg}）")
        detail = "用户创建成功"
        if notes:
            detail += ", " + "; ".join(notes)
        return True, detail

    def drop_user(self, name, cascade=True):
        """删除 Oracle 用户（连同该用户下的所有对象）

        参数:
            name: 用户名
            cascade: 是否加 CASCADE（会删除用户下所有表、视图与数据）

        返回:
            tuple: (是否成功, 提示信息)
        """
        raw = str(name or '').strip()
        if not raw:
            return False, "用户名不能为空"
        if raw.startswith('"') and raw.endswith('"') and len(raw) > 2:
            user = raw[1:-1]
        else:
            user = raw.upper()
        sql = f"DROP USER {self.quote(user)}"
        if cascade:
            sql += " CASCADE"
        return self._run_ddl([sql])

    def create_database(self, name, charset='', collation=''):
        """Oracle 新建 Schema 需要 DBA 权限与表空间, 此处不提供

        参数:
            name: Schema/用户名
            charset: 字符集（Oracle 不支持, 忽略）
            collation: 排序规则（Oracle 不支持, 忽略）

        返回:
            tuple: (是否成功, 提示信息)
        """
        return False, "Oracle 的 Schema 与数据库用户绑定, 请用 CREATE USER 或 SQL 窗口创建"

    def drop_database(self, name):
        """Oracle 删除 Schema 等价于删除用户, 风险过高, 此处不提供

        参数:
            name: Schema/用户名

        返回:
            tuple: (是否成功, 提示信息)
        """
        return False, "Oracle 不支持在此删除 Schema, 请用 SQL 窗口执行 DROP USER ... CASCADE"

    # ================= 建表与批量导入 =================
    def _column_sql(self, column):
        """把统一字段定义转换为 Oracle 列定义

        参数:
            column: {'name','type','length','decimal'}

        返回:
            str: 列定义
        """
        name = self.quote(column['name'])
        field_type = str(column.get('type') or 'C').upper()
        length = max(1, int(column.get('length') or 1))
        decimal = max(0, int(column.get('decimal') or 0))

        if field_type == 'N':
            length = max(1, min(38, length))
            decimal = min(decimal, max(0, length - 1))
            return f"{name} NUMBER({length},{decimal})" if decimal else f"{name} NUMBER({length})"
        if field_type == 'D':
            return f"{name} DATE"
        if field_type == 'L':
            return f"{name} NUMBER(1)"
        # 字符型按字符数声明, 保证 GBK 中文导入后不被截断
        return f"{name} VARCHAR2({min(4000, length)} CHAR)"

    @synchronized
    def create_table(self, schema, table, columns, indexes=None):
        """创建 Oracle 表（可同时设置主键与普通索引）

        参数:
            schema: Schema 名
            table: 表名
            columns: 字段定义列表
            indexes: 建表后同时创建的普通索引列表

        返回:
            tuple: (是否成功, 提示信息)
        """
        if not columns:
            return False, "没有可导入的字段"

        column_defs = [self._create_column_sql(column) for column in columns]
        pk_columns = [column['name'] for column in columns if column.get('is_pk')]
        if pk_columns:
            column_defs.append(
                "PRIMARY KEY (" + ", ".join(self.quote(c) for c in pk_columns) + ")")
        full = f"{self.quote(schema)}.{self.quote(table)}"
        statements = [f"CREATE TABLE {full} ({', '.join(column_defs)})"]
        for index in indexes or []:
            unique = "UNIQUE " if index.get('unique') else ""
            cols = ", ".join(self.quote(c) for c in (index.get('columns') or []))
            statements.append(
                f"CREATE {unique}INDEX {self.quote(schema)}.{self.quote(index['name'])} "
                f"ON {full} ({cols})")

        cursor = self.connection.cursor()
        try:
            for statement in statements:
                cursor.execute(statement)
            self.connection.commit()
            self._pk_cache.clear()
            return True, "表创建成功"
        except Exception as e:
            try:
                self.connection.rollback()
            except Exception:
                pass
            return False, f"建表失败: {_friendly_error(e)}"
        finally:
            cursor.close()

    @synchronized
    def insert_rows(self, schema, table, columns, rows):
        """批量插入数据到 Oracle 表

        参数:
            schema: Schema 名
            table: 表名
            columns: 字段定义列表
            rows: 值列表的列表

        返回:
            tuple: (是否成功, 提示信息)
        """
        if not rows:
            return True, "没有数据"

        names = ", ".join(self.quote(column['name']) for column in columns)
        holders = ", ".join(f":{index + 1}" for index in range(len(columns)))
        sql = (f"INSERT INTO {self.quote(schema)}.{self.quote(table)} "
               f"({names}) VALUES ({holders})")

        cursor = self.connection.cursor()
        try:
            cursor.executemany(sql, rows)
            self.connection.commit()
            return True, f"已插入 {len(rows)} 行"
        except Exception as e:
            try:
                self.connection.rollback()
            except Exception:
                pass
            return False, f"插入失败: {_friendly_error(e)}"
        finally:
            cursor.close()


# ======================================================================
# MySQL 客户端
# ======================================================================
class MySQLClient(BaseClient):
    """MySQL 客户端

    特点: 按主键定位行（无主键表只读），LIMIT/OFFSET 分页。
    """

    db_type = DB_MYSQL

    @synchronized
    def connect(self):
        """建立 MySQL 连接

        返回:
            tuple: (是否成功, 提示信息)
        """
        try:
            import pymysql
        except ImportError:
            return False, "缺少 MySQL 驱动，请安装 pymysql"

        info = self.conn_info
        host = info.get('host', '').strip()
        port = int(info.get('port') or 3306)
        user = info.get('username', '').strip()
        password = info.get('password', '')
        database = (info.get('database') or '').strip()

        if not host or not user:
            return False, "主机、用户名不能为空"

        try:
            self.connection = pymysql.connect(
                host=host, port=port, user=user, password=password,
                database=database or None, charset='utf8mb4',
                cursorclass=pymysql.cursors.Cursor,
                autocommit=False,
                connect_timeout=8,
            )
            return True, f"连接成功: {user}@{host}:{port}"
        except Exception as e:
            self.connection = None
            return False, f"连接失败: {_friendly_error(e)}"

    def quote(self, name):
        """MySQL 标识符加反引号

        参数:
            name: 标识符

        返回:
            str: 加引号后的标识符
        """
        return "`" + str(name).replace("`", "``") + "`"

    @synchronized
    def _fetch(self, sql, params=None):
        """执行查询并返回全部行

        参数:
            sql: SQL 文本
            params: 参数

        返回:
            list: 行列表
        """
        cursor = self.connection.cursor()
        try:
            cursor.execute(sql, params or ())
            return cursor.fetchall()
        finally:
            cursor.close()

    def list_schemas(self):
        """列出可浏览的 MySQL 数据库

        连接配置里填了数据库名时只返回该库（用户预期是"只连这一个库"）,
        未填时才返回账号可访问的全部库并过滤系统库。

        返回:
            list: 数据库名列表

        作者: user-lwl
        时间: 2026-11-26 21:50
        """
        current = (self.conn_info.get('database') or '').strip()
        if current:
            # 指定了库: 只暴露该库, 不再展示实例上的其它库
            return [current]

        rows = self._fetch("SHOW DATABASES")
        return [r[0] for r in rows if r[0].lower() not in MYSQL_SYSTEM_DBS]

    def list_tables(self, schema):
        """列出指定数据库下的表

        参数:
            schema: 数据库名

        返回:
            list: 表名列表
        """
        rows = self._fetch(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = %s AND table_type = 'BASE TABLE' ORDER BY table_name",
            (schema,))
        return [r[0] for r in rows]

    def get_columns(self, schema, table):
        """获取 MySQL 表字段信息

        参数:
            schema: 数据库名
            table: 表名

        返回:
            list: 字段列表
        """
        rows = self._fetch(
            "SELECT column_name, column_type, is_nullable FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
            (schema, table))
        return [{
            'name': r[0],
            'type': str(r[1]).upper(),
            'nullable': (str(r[2]).upper() == 'YES'),
        } for r in rows]

    def _query_primary_keys(self, schema, table):
        """查询 MySQL 主键列

        参数:
            schema: 数据库名
            table: 表名

        返回:
            list: 主键列名列表
        """
        # Linux 上的 MySQL 库名大小写敏感（lower_case_table_names=0）,
        # 下拉里拿到的是实际库名, 但用户手工输入时大小写可能不同, 这里对库名宽松匹配
        rows = self._fetch(
            "SELECT column_name FROM information_schema.key_column_usage "
            "WHERE LOWER(table_schema) = LOWER(%s) AND table_name = %s "
            "AND constraint_name = 'PRIMARY' "
            "ORDER BY ordinal_position",
            (schema, table))
        return [r[0] for r in rows]

    def build_count_sql(self, schema, table):
        """构造 MySQL 计数 SQL

        参数:
            schema: 数据库名
            table: 表名

        返回:
            tuple: (SQL 文本, 参数列表)
        """
        return f"SELECT COUNT(*) FROM {self.quote(schema)}.{self.quote(table)}", []

    def count_rows(self, schema, table):
        """统计 MySQL 表行数

        参数:
            schema: 数据库名
            table: 表名

        返回:
            int: 行数
        """
        sql, params = self.build_count_sql(schema, table)
        rows = self._fetch(sql, params)
        return int(rows[0][0]) if rows else 0

    def build_page_sql(self, schema, table, offset, limit):
        """构造 MySQL 分页 SQL（有主键按主键排序）

        参数:
            schema: 数据库名
            table: 表名
            offset: 起始行
            limit: 每页行数

        返回:
            tuple: (SQL 文本, 参数列表)
        """
        pk = self.get_primary_keys(schema, table)
        order = ""
        if pk:
            order = " ORDER BY " + ", ".join(self.quote(c) for c in pk)
        sql = f"SELECT * FROM {self.quote(schema)}.{self.quote(table)}{order} LIMIT %s OFFSET %s"
        return sql, [limit, offset]

    def fetch_rows(self, schema, table, offset, limit):
        """分页读取 MySQL 表数据

        参数:
            schema: 数据库名
            table: 表名
            offset: 起始行
            limit: 每页行数

        返回:
            dict: 数据页结果
        """
        columns = self._columns_with_fallback(schema, table)
        pk = self.get_primary_keys(schema, table)
        total = self.count_rows(schema, table)

        sql, params = self.build_page_sql(schema, table, offset, limit)
        data_rows = self._fetch(sql, params)

        col_names = [c['name'] for c in columns]
        pk_indexes = [col_names.index(c) for c in pk if c in col_names]

        rows = [list(r) for r in data_rows]

        if pk:
            key_columns = pk
            key_values = [[row[i] for i in pk_indexes] for row in rows]
            key_mode = 'pk'
        else:
            # 无主键: 用整行当前值定位, 更新时以 <=> 比较并 LIMIT 1,
            # 保证单元格始终可编辑; 完全相同的重复行只会更新其中一行
            key_columns = col_names
            key_values = [list(row) for row in rows]
            key_mode = 'row'

        return {
            'columns': columns,
            'rows': rows,
            'key_columns': key_columns,
            'key_values': key_values,
            'key_mode': key_mode,
            'total': total,
            'editable': True,
        }

    def build_update_sql(self, schema, table, key_columns, changes):
        """构造 MySQL UPDATE SQL

        参数:
            schema: 数据库名
            table: 表名
            key_columns: 主键列
            changes: {列名: 新值}

        返回:
            tuple: (SQL 文本, 参数列表)
        """
        sets = ", ".join(f"{self.quote(col)} = %s" for col in changes)
        where = " AND ".join(f"{self.quote(col)} = %s" for col in key_columns)
        sql = f"UPDATE {self.quote(schema)}.{self.quote(table)} SET {sets} WHERE {where}"
        return sql, list(changes.values())

    @synchronized
    def update_row(self, schema, table, key_columns, key_values, changes, key_mode='pk'):
        """更新 MySQL 单行数据

        参数:
            schema: 数据库名
            table: 表名
            key_columns: 主键列名列表（无主键时为全部列）
            key_values: 主键值列表（无主键时为整行当前值）
            changes: {列名: 新值}
            key_mode: pk（主键定位）或 row（整行匹配，兼容 NULL）

        返回:
            tuple: (是否成功, 提示信息)
        """
        if not changes:
            return True, "无变更"

        sets = ", ".join(f"{self.quote(col)} = %s" for col in changes)
        if key_mode == 'row':
            # 无主键: <=> 可正确比较 NULL, LIMIT 1 保证只更新一行
            where = " AND ".join(f"{self.quote(col)} <=> %s" for col in key_columns)
            sql = (f"UPDATE {self.quote(schema)}.{self.quote(table)} "
                   f"SET {sets} WHERE {where} LIMIT 1")
        else:
            where = " AND ".join(f"{self.quote(col)} = %s" for col in key_columns)
            sql = f"UPDATE {self.quote(schema)}.{self.quote(table)} SET {sets} WHERE {where}"

        cursor = self.connection.cursor()
        try:
            cursor.execute(sql, list(changes.values()) + list(key_values))
            affected = cursor.rowcount
            self.connection.commit()
            return True, f"已更新 {affected} 行"
        except Exception as e:
            try:
                self.connection.rollback()
            except Exception:
                pass
            return False, f"更新失败: {_friendly_error(e)}"
        finally:
            cursor.close()

    # ================= 表结构（设计表） =================
    def get_table_structure(self, schema, table):
        """读取 MySQL 表字段结构

        参数:
            schema: 数据库名
            table: 表名

        返回:
            list: [{'name','type','length','decimal','nullable','default','is_pk'}, ...]
        """
        sql = (
            "SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH, NUMERIC_PRECISION, "
            "NUMERIC_SCALE, IS_NULLABLE, COLUMN_DEFAULT, COLUMN_KEY, COLUMN_TYPE "
            "FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s ORDER BY ORDINAL_POSITION")
        rows = self._fetch(sql, [schema, table])

        result = []
        for row in rows:
            (name, data_type, char_length, precision, scale,
             nullable, default, column_key, column_type) = row
            type_text = str(data_type).lower()
            default_text = '' if default is None else str(default)

            if type_text in ('date', 'datetime', 'timestamp', 'time', 'year'):
                field_type, length, decimal = 'D', 8, 0
            elif type_text in ('tinyint', 'smallint', 'mediumint', 'int', 'integer',
                               'bigint', 'decimal', 'numeric', 'float', 'double',
                               'real', 'bit'):
                field_type = 'N'
                length = int(precision or 20)
                decimal = int(scale or 0)
            else:
                field_type = 'C'
                length = int(char_length or 255)
                decimal = 0

            result.append({
                'name': str(name),
                'type': field_type,
                'length': length,
                'decimal': decimal,
                'nullable': str(nullable).upper() == 'YES',
                'default': default_text,
                'is_pk': str(column_key).upper() == 'PRI',
                'source_type': str(column_type),
            })
        return result

    def get_indexes(self, schema, table):
        """读取 MySQL 表普通索引（不含 PRIMARY 主键索引）

        参数:
            schema: 数据库名
            table: 表名

        返回:
            list: [{'name','columns':[...],'unique':bool}, ...]

        作者: user-lwl
        时间: 2026-12-24 10:35
        """
        sql = (
            "SELECT INDEX_NAME, COLUMN_NAME, NON_UNIQUE, SEQ_IN_INDEX "
            "FROM information_schema.STATISTICS "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND INDEX_NAME <> 'PRIMARY' "
            "ORDER BY INDEX_NAME, SEQ_IN_INDEX")
        rows = self._fetch(sql, (schema, table))
        result = []
        mapping = {}
        for name, column, non_unique, _seq in rows:
            key = str(name)
            item = mapping.get(key)
            if item is None:
                item = {'name': key, 'columns': [],
                        'unique': int(non_unique or 0) == 0}
                mapping[key] = item
                result.append(item)
            if column is not None:
                item['columns'].append(str(column))
        return result

    def alter_table(self, schema, table, add_columns=None, modify_columns=None,
                    drop_columns=None, primary_key=None, add_indexes=None,
                    drop_indexes=None):
        """修改 MySQL 表结构（字段 / 主键 / 普通索引）

        参数:
            schema: 数据库名
            table: 表名
            add_columns: 新增字段定义
            modify_columns: 修改后的字段定义（按 name 匹配）
            drop_columns: 要删除的字段名
            primary_key: 变更后的主键列名列表; None 不修改, 空列表删除主键
            add_indexes: 需要新建的普通索引
            drop_indexes: 需要删除的索引名列表

        返回:
            tuple: (是否成功, 提示信息)
        """
        full = f"{self.quote(schema)}.{self.quote(table)}"
        statements = []

        for column in add_columns or []:
            null_sql = "NULL" if column.get('nullable', True) else "NOT NULL"
            statements.append(
                f"ALTER TABLE {full} ADD COLUMN {self._column_sql(column)} {null_sql}")

        # 主键变化时先删旧主键: 否则旧主键字段改类型/可空会被主键约束挡住
        pk_changed = False
        if primary_key is not None:
            current_pk = self._query_primary_keys(schema, table)
            desired_pk = [str(col) for col in primary_key]
            pk_changed = ([c.lower() for c in current_pk]
                          != [c.lower() for c in desired_pk])
            if pk_changed and current_pk:
                statements.append(f"ALTER TABLE {full} DROP PRIMARY KEY")

        for column in modify_columns or []:
            null_sql = "NULL" if column.get('nullable', True) else "NOT NULL"
            statements.append(
                f"ALTER TABLE {full} MODIFY COLUMN {self._column_sql(column)} {null_sql}")

        for name in drop_indexes or []:
            statements.append(f"DROP INDEX {self.quote(name)} ON {full}")

        for name in drop_columns or []:
            statements.append(f"ALTER TABLE {full} DROP COLUMN {self.quote(name)}")

        if pk_changed and primary_key:
            cols = ", ".join(self.quote(col) for col in primary_key)
            statements.append(f"ALTER TABLE {full} ADD PRIMARY KEY ({cols})")

        for index in add_indexes or []:
            unique = "UNIQUE " if index.get('unique') else ""
            cols = ", ".join(self.quote(col) for col in (index.get('columns') or []))
            statements.append(
                f"CREATE {unique}INDEX {self.quote(index['name'])} ON {full} ({cols})")

        return self._run_ddl(statements)

    # ================= 库管理 =================
    def list_charsets(self):
        """列出 MySQL 支持的字符集

        返回:
            list: [{'name': 字符集名, 'default_collation': 默认排序规则}, ...]

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        ok, result = self.execute_sql(
            "select character_set_name, default_collate_name "
            "from information_schema.character_sets order by character_set_name")
        if not ok:
            return []
        items = []
        for row in result.get('rows') or []:
            if not row:
                continue
            items.append({'name': str(row[0]), 'default_collation': str(row[1] or '')})
        return items

    def list_collations(self, charset=''):
        """列出 MySQL 的排序规则

        参数:
            charset: 只返回该字符集的排序规则, 为空返回全部

        返回:
            list: [{'name': 排序规则名, 'charset': 字符集, 'is_default': 是否默认}, ...]

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        sql = ("select collation_name, character_set_name, is_default "
               "from information_schema.collations")
        # 字符集名只会来自服务端列表, 仍按白名单校验后再拼接
        if charset and re.match(r'^[A-Za-z0-9_]+$', charset):
            sql += f" where character_set_name = '{charset}'"
        sql += " order by character_set_name, collation_name"
        ok, result = self.execute_sql(sql)
        if not ok:
            return []
        items = []
        for row in result.get('rows') or []:
            if not row:
                continue
            items.append({'name': str(row[0]), 'charset': str(row[1]),
                          'is_default': str(row[2]).upper() == 'YES'})
        return items

    def create_database(self, name, charset='', collation=''):
        """新建 MySQL 数据库

        字符集与排序规则由界面传入; 未指定时沿用 utf8mb4 + utf8mb4_general_ci,
        避免旧版本 MySQL 不支持 utf8mb4 默认排序规则时建库失败。

        参数:
            name: 数据库名
            charset: 字符集, 如 utf8mb4
            collation: 排序规则, 如 utf8mb4_general_ci

        返回:
            tuple: (是否成功, 提示信息)

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        charset = (charset or 'utf8mb4').strip()
        collation = (collation or '').strip()
        # utf8mb4 未指定排序规则时沿用 general_ci, 兼容 MySQL 5.7 且与旧行为一致
        if not collation and charset == 'utf8mb4':
            collation = 'utf8mb4_general_ci'
        # 字符集/排序规则只能由服务端预定义, 先用白名单字符校验再拼进 SQL
        safe = re.compile(r'^[A-Za-z0-9_]+$')
        parts = [f"CREATE DATABASE {self.quote(name)}"]
        if safe.match(charset):
            parts.append(f"DEFAULT CHARACTER SET {charset}")
        if collation and safe.match(collation):
            parts.append(f"COLLATE {collation}")
        return self._run_ddl([' '.join(parts)])

    # ================= 建表与批量导入 =================
    def _column_sql(self, column):
        """把统一字段定义转换为 MySQL 列定义

        参数:
            column: {'name','type','length','decimal'}

        返回:
            str: 列定义
        """
        name = self.quote(column['name'])
        field_type = str(column.get('type') or 'C').upper()
        length = max(1, int(column.get('length') or 1))
        decimal = max(0, int(column.get('decimal') or 0))

        if field_type == 'N':
            length = max(1, min(65, length))
            decimal = min(decimal, max(0, length - 1))
            return f"{name} DECIMAL({length},{decimal})" if decimal else f"{name} DECIMAL({length})"
        if field_type == 'D':
            return f"{name} DATE"
        if field_type == 'L':
            return f"{name} TINYINT(1)"
        return f"{name} VARCHAR({min(4000, length)})"

    @synchronized
    def create_table(self, schema, table, columns, indexes=None):
        """创建 MySQL 表（可同时设置主键与普通索引）

        参数:
            schema: 数据库名
            table: 表名
            columns: 字段定义列表
            indexes: 建表后同时创建的普通索引列表

        返回:
            tuple: (是否成功, 提示信息)
        """
        if not columns:
            return False, "没有可导入的字段"

        column_defs = [self._create_column_sql(column) for column in columns]
        pk_columns = [column['name'] for column in columns if column.get('is_pk')]
        if pk_columns:
            column_defs.append(
                "PRIMARY KEY (" + ", ".join(self.quote(c) for c in pk_columns) + ")")
        full = f"{self.quote(schema)}.{self.quote(table)}"
        statements = [
            f"CREATE TABLE {full} ({', '.join(column_defs)}) "
            f"ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"]
        for index in indexes or []:
            unique = "UNIQUE " if index.get('unique') else ""
            cols = ", ".join(self.quote(c) for c in (index.get('columns') or []))
            statements.append(
                f"CREATE {unique}INDEX {self.quote(index['name'])} ON {full} ({cols})")

        cursor = self.connection.cursor()
        try:
            for statement in statements:
                cursor.execute(statement)
            self.connection.commit()
            self._pk_cache.clear()
            return True, "表创建成功"
        except Exception as e:
            try:
                self.connection.rollback()
            except Exception:
                pass
            return False, f"建表失败: {_friendly_error(e)}"
        finally:
            cursor.close()

    @synchronized
    def insert_rows(self, schema, table, columns, rows):
        """批量插入数据到 MySQL 表

        参数:
            schema: 数据库名
            table: 表名
            columns: 字段定义列表
            rows: 值列表的列表

        返回:
            tuple: (是否成功, 提示信息)
        """
        if not rows:
            return True, "没有数据"

        names = ", ".join(self.quote(column['name']) for column in columns)
        holders = ", ".join("%s" for _ in columns)
        sql = (f"INSERT INTO {self.quote(schema)}.{self.quote(table)} "
               f"({names}) VALUES ({holders})")

        cursor = self.connection.cursor()
        try:
            cursor.executemany(sql, rows)
            self.connection.commit()
            return True, f"已插入 {len(rows)} 行"
        except Exception as e:
            try:
                self.connection.rollback()
            except Exception:
                pass
            return False, f"插入失败: {_friendly_error(e)}"
        finally:
            cursor.close()


# ======================================================================
# SQL Server 客户端
# ======================================================================
class SQLServerClient(BaseClient):
    """SQL Server 客户端

    支持 SQL 账号与 Windows 集成认证；按主键定位行；OFFSET/FETCH 分页。
    """

    db_type = DB_SQLSERVER

    @synchronized
    def connect(self):
        """建立 SQL Server 连接

        返回:
            tuple: (是否成功, 提示信息)
        """
        try:
            import pyodbc
        except ImportError:
            return False, "缺少 SQL Server 驱动，请安装 pyodbc"

        info = self.conn_info
        host = info.get('host', '').strip()
        port = int(info.get('port') or 1433)
        instance = (info.get('instance') or '').strip()
        database = (info.get('database') or '').strip()
        user = info.get('username', '').strip()
        password = info.get('password', '')
        windows_auth = bool(info.get('windows_auth'))

        if not host:
            return False, "主机不能为空"

        server = f"{host},{port}" if not instance else f"{host}\\{instance}"

        parts = [
            "DRIVER={ODBC Driver 17 for SQL Server}",
            f"SERVER={server}",
            "TrustServerCertificate=yes",
        ]
        if database:
            parts.append(f"DATABASE={database}")

        if windows_auth:
            parts.append("Trusted_Connection=yes")
        else:
            if not user:
                return False, "用户名不能为空（或勾选 Windows 身份验证）"
            parts.append(f"UID={user}")
            parts.append(f"PWD={password}")

        conn_str = ";".join(parts) + ";"

        try:
            self.connection = pyodbc.connect(conn_str, timeout=8, autocommit=False)
            return True, f"连接成功: {host}:{port}/{database or '默认库'}"
        except Exception as e:
            self.connection = None
            return False, f"连接失败: {_friendly_error(e)}"

    def quote(self, name):
        """SQL Server 标识符加方括号

        参数:
            name: 标识符

        返回:
            str: 加括号后的标识符
        """
        return "[" + str(name).replace("]", "]]") + "]"

    @synchronized
    def _fetch(self, sql, params=None):
        """执行查询并返回全部行

        参数:
            sql: SQL 文本
            params: 参数

        返回:
            list: 行列表
        """
        cursor = self.connection.cursor()
        try:
            cursor.execute(sql, params or [])
            return cursor.fetchall()
        finally:
            cursor.close()

    def list_schemas(self):
        """列出可浏览的 SQL Server 数据库

        连接配置里填了数据库名时只返回该库（与连接的 DATABASE 参数一致）;
        未填时才列出当前账号可访问的其它库。

        sys.databases 会返回实例上的全部库（含无权访问的库）,
        这里用 HAS_DBACCESS 过滤: sa 返回全部, 普通账号只返回已授权的库。

        返回:
            list: 数据库名列表

        作者: user-lwl
        时间: 2026-11-26 21:50
        """
        current = (self.conn_info.get('database') or '').strip()
        if current:
            # 指定了库: 只暴露该库, 不再展示实例上的其它库
            return [current]

        rows = self._fetch(
            "SELECT name FROM sys.databases WHERE HAS_DBACCESS(name) = 1 ORDER BY name")
        return [r[0] for r in rows if r[0].lower() not in MSSQL_SYSTEM_DBS]

    def get_default_backup_dir(self):
        """查询实例默认备份目录（供原生 .bak 备份自动填充路径）

        返回:
            str: 服务器端目录（查询失败返回空串）
        """
        try:
            rows = self._fetch(
                "SELECT CAST(SERVERPROPERTY('InstanceDefaultBackupPath') AS NVARCHAR(400))")
            return (rows[0][0] or '').strip() if rows else ''
        except Exception:
            return ''

    def list_tables(self, schema):
        """列出指定数据库下的表（跨库查询, 不依赖当前连接的默认库）

        参数:
            schema: 数据库名

        返回:
            list: 表名列表
        """
        # INFORMATION_SCHEMA 只包含当前库, 必须用三部分名访问目标库的系统视图
        db = self.quote(schema)
        rows = self._fetch(
            f"SELECT t.name FROM {db}.sys.tables t "
            f"WHERE t.is_ms_shipped = 0 ORDER BY t.name")
        return [r[0] for r in rows]

    def get_columns(self, schema, table):
        """获取 SQL Server 表字段信息

        参数:
            schema: 数据库名
            table: 表名

        返回:
            list: 字段列表
        """
        db = self.quote(schema)
        rows = self._fetch(
            f"SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH, "
            f"NUMERIC_PRECISION, NUMERIC_SCALE, IS_NULLABLE "
            f"FROM {db}.INFORMATION_SCHEMA.COLUMNS "
            f"WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = ? ORDER BY ORDINAL_POSITION",
            [table])
        columns = []
        for name, dtype, char_len, prec, scale, nullable in rows:
            dtype = (dtype or "").lower()
            if dtype in ("varchar", "char", "nvarchar", "nchar", "varbinary", "binary"):
                length = "max" if char_len in (-1, None) else char_len
                type_text = f"{dtype.upper()}({length})"
            elif dtype in ("decimal", "numeric") and prec:
                type_text = f"{dtype.upper()}({prec},{scale or 0})"
            else:
                type_text = dtype.upper()
            columns.append({
                'name': name,
                'type': type_text,
                'nullable': (str(nullable).upper() == 'YES'),
            })
        return columns

    def _query_primary_keys(self, schema, table):
        """查询 SQL Server 主键列

        参数:
            schema: 数据库名
            table: 表名

        返回:
            list: 主键列名列表
        """
        db = self.quote(schema)
        rows = self._fetch(
            f"SELECT c.name FROM {db}.sys.indexes i "
            f"JOIN {db}.sys.index_columns ic ON i.object_id = ic.object_id AND i.index_id = ic.index_id "
            f"JOIN {db}.sys.columns c ON ic.object_id = c.object_id AND ic.column_id = c.column_id "
            f"JOIN {db}.sys.tables t ON i.object_id = t.object_id "
            f"JOIN {db}.sys.schemas s ON t.schema_id = s.schema_id "
            f"WHERE i.is_primary_key = 1 AND t.name = ? "
            f"ORDER BY CASE WHEN s.name = 'dbo' THEN 0 ELSE 1 END, ic.key_ordinal",
            [table])
        return [r[0] for r in rows]

    def build_count_sql(self, schema, table):
        """构造 SQL Server 计数 SQL

        参数:
            schema: 数据库名
            table: 表名

        返回:
            tuple: (SQL 文本, 参数列表)
        """
        return (f"SELECT COUNT(*) FROM {self.quote(schema)}.{self.quote('dbo')}.{self.quote(table)}", [])

    def count_rows(self, schema, table):
        """统计 SQL Server 表行数

        参数:
            schema: 数据库名
            table: 表名

        返回:
            int: 行数
        """
        sql, params = self.build_count_sql(schema, table)
        rows = self._fetch(sql, params)
        return int(rows[0][0]) if rows else 0

    def build_page_sql(self, schema, table, offset, limit):
        """构造 SQL Server 分页 SQL（需 ORDER BY）

        参数:
            schema: 数据库名
            table: 表名
            offset: 起始行
            limit: 每页行数

        返回:
            tuple: (SQL 文本, 参数列表)
        """
        pk = self.get_primary_keys(schema, table)
        if pk:
            order = ", ".join(self.quote(c) for c in pk)
        else:
            # 无主键时按第一列排序保证分页稳定
            cols = self.get_columns(schema, table)
            order = self.quote(cols[0]['name']) if cols else "(SELECT NULL)"
        sql = (f"SELECT * FROM {self.quote(schema)}.{self.quote('dbo')}.{self.quote(table)} "
               f"ORDER BY {order} OFFSET ? ROWS FETCH NEXT ? ROWS ONLY")
        return sql, [offset, limit]

    def fetch_rows(self, schema, table, offset, limit):
        """分页读取 SQL Server 表数据

        参数:
            schema: 数据库名
            table: 表名
            offset: 起始行
            limit: 每页行数

        返回:
            dict: 数据页结果
        """
        columns = self._columns_with_fallback(schema, table)
        pk = self.get_primary_keys(schema, table)
        total = self.count_rows(schema, table)

        sql, params = self.build_page_sql(schema, table, offset, limit)
        data_rows = self._fetch(sql, params)

        col_names = [c['name'] for c in columns]
        pk_indexes = [col_names.index(c) for c in pk if c in col_names]

        rows = [list(r) for r in data_rows]

        if pk:
            key_columns = pk
            key_values = [[row[i] for i in pk_indexes] for row in rows]
            key_mode = 'pk'
        else:
            # 无主键: 用整行当前值定位, 更新时以 CTE + TOP 1 只改一行
            key_columns = col_names
            key_values = [list(row) for row in rows]
            key_mode = 'row'

        return {
            'columns': columns,
            'rows': rows,
            'key_columns': key_columns,
            'key_values': key_values,
            'key_mode': key_mode,
            'total': total,
            'editable': True,
        }

    def build_update_sql(self, schema, table, key_columns, changes):
        """构造 SQL Server UPDATE SQL

        参数:
            schema: 数据库名
            table: 表名
            key_columns: 主键列
            changes: {列名: 新值}

        返回:
            tuple: (SQL 文本, 参数列表)
        """
        sets = ", ".join(f"{self.quote(col)} = ?" for col in changes)
        where = " AND ".join(f"{self.quote(col)} = ?" for col in key_columns)
        sql = (f"UPDATE {self.quote(schema)}.{self.quote('dbo')}.{self.quote(table)} "
               f"SET {sets} WHERE {where}")
        return sql, list(changes.values())

    @synchronized
    def update_row(self, schema, table, key_columns, key_values, changes, key_mode='pk'):
        """更新 SQL Server 单行数据

        参数:
            schema: 数据库名
            table: 表名
            key_columns: 主键列名列表（无主键时为全部列）
            key_values: 主键值列表（无主键时为整行当前值）
            changes: {列名: 新值}
            key_mode: pk（主键定位）或 row（整行匹配）

        返回:
            tuple: (是否成功, 提示信息)
        """
        if not changes:
            return True, "无变更"

        table_name = (f"{self.quote(schema)}.{self.quote('dbo')}.{self.quote(table)}")
        sets = ", ".join(f"{self.quote(col)} = ?" for col in changes)

        if key_mode == 'row':
            # 无主键: CTE 取 TOP 1 后更新, 每列用 = 或双 NULL 判断兼容空值
            select_cols = ", ".join(
                self.quote(col) for col in dict.fromkeys(list(changes) + list(key_columns)))
            conditions = []
            where_params = []
            for index, col in enumerate(key_columns):
                quoted = self.quote(col)
                conditions.append(f"({quoted} = ? OR ({quoted} IS NULL AND ? IS NULL))")
                where_params.append(key_values[index])
                where_params.append(key_values[index])
            sql = (f"WITH target AS (SELECT TOP 1 {select_cols} FROM {table_name} "
                   f"WHERE {' AND '.join(conditions)}) UPDATE target SET {sets}")
            params = where_params + list(changes.values())
        else:
            where = " AND ".join(f"{self.quote(col)} = ?" for col in key_columns)
            sql = f"UPDATE {table_name} SET {sets} WHERE {where}"
            params = list(changes.values()) + list(key_values)

        cursor = self.connection.cursor()
        try:
            cursor.execute(sql, params)
            affected = cursor.rowcount
            self.connection.commit()
            return True, f"已更新 {affected} 行"
        except Exception as e:
            try:
                self.connection.rollback()
            except Exception:
                pass
            return False, f"更新失败: {_friendly_error(e)}"
        finally:
            cursor.close()

    # ================= 表结构（设计表） =================
    def get_table_structure(self, schema, table):
        """读取 SQL Server 表字段结构

        参数:
            schema: 数据库名
            table: 表名

        返回:
            list: [{'name','type','length','decimal','nullable','default','is_pk'}, ...]
        """
        # 系统视图只包含当前库, 必须用三段式名访问目标库的 sys 视图
        db = self.quote(schema)
        sql = (
            f"SELECT c.name, t.name, c.max_length, c.precision, c.scale, c.is_nullable, "
            f"(SELECT COUNT(*) FROM {db}.sys.index_columns ic "
            f"  JOIN {db}.sys.indexes i ON ic.object_id = i.object_id "
            f"    AND ic.index_id = i.index_id "
            f"  WHERE i.is_primary_key = 1 AND ic.object_id = c.object_id "
            f"    AND ic.column_id = c.column_id) AS is_pk "
            f"FROM {db}.sys.columns c "
            f"JOIN {db}.sys.types t ON c.user_type_id = t.user_type_id "
            f"JOIN {db}.sys.tables tb ON c.object_id = tb.object_id "
            f"JOIN {db}.sys.schemas s ON tb.schema_id = s.schema_id "
            f"WHERE tb.name = ? AND s.name = 'dbo' ORDER BY c.column_id")
        rows = self._fetch(sql, [table])

        result = []
        for row in rows:
            name, type_name, max_length, precision, scale, nullable, is_pk = row
            type_text = str(type_name).lower()
            max_length = int(max_length or 0)

            if type_text in ('date', 'datetime', 'datetime2', 'smalldatetime', 'time'):
                field_type, length, decimal = 'D', 8, 0
            elif type_text in ('int', 'bigint', 'smallint', 'tinyint', 'decimal',
                               'numeric', 'float', 'real', 'money', 'smallmoney'):
                field_type = 'N'
                length = int(precision or 20)
                decimal = int(scale or 0)
            elif type_text == 'bit':
                field_type, length, decimal = 'L', 1, 0
            else:
                field_type = 'C'
                # nvarchar/nchar 的 max_length 是字节数, 需折算为字符数
                if type_text.startswith('n') and max_length > 0:
                    length = max(1, max_length // 2)
                else:
                    length = max_length if max_length > 0 else 255
                decimal = 0

            result.append({
                'name': str(name),
                'type': field_type,
                'length': length,
                'decimal': decimal,
                'nullable': bool(nullable),
                'default': '',
                'is_pk': int(is_pk or 0) > 0,
                'source_type': type_text,
            })
        return result

    def get_indexes(self, schema, table):
        """读取 SQL Server 表普通索引（不含主键与唯一约束）

        参数:
            schema: 数据库名
            table: 表名

        返回:
            list: [{'name','columns':[...],'unique':bool}, ...]

        作者: user-lwl
        时间: 2026-12-24 10:35
        """
        db = self.quote(schema)
        sql = (
            f"SELECT i.name, c.name, i.is_unique, ic.key_ordinal "
            f"FROM {db}.sys.indexes i "
            f"JOIN {db}.sys.index_columns ic ON i.object_id = ic.object_id "
            f"  AND i.index_id = ic.index_id "
            f"JOIN {db}.sys.columns c ON ic.object_id = c.object_id "
            f"  AND ic.column_id = c.column_id "
            f"JOIN {db}.sys.tables t ON i.object_id = t.object_id "
            f"JOIN {db}.sys.schemas s ON t.schema_id = s.schema_id "
            f"WHERE t.name = ? AND s.name = 'dbo' AND i.index_id > 0 "
            f"AND i.is_primary_key = 0 AND i.is_unique_constraint = 0 "
            f"AND i.is_hypothetical = 0 AND ic.is_included_column = 0 "
            f"ORDER BY i.name, ic.key_ordinal")
        rows = self._fetch(sql, [table])
        result = []
        mapping = {}
        for name, column, is_unique, _ordinal in rows:
            key = str(name)
            item = mapping.get(key)
            if item is None:
                item = {'name': key, 'columns': [], 'unique': bool(is_unique)}
                mapping[key] = item
                result.append(item)
            if column is not None:
                item['columns'].append(str(column))
        return result

    def _primary_key_constraint_name(self, schema, table):
        """读取 SQL Server 主键约束名称（删除主键时需要）

        参数:
            schema: 数据库名
            table: 表名

        返回:
            str: 约束名; 无主键返回空串

        作者: user-lwl
        时间: 2026-12-24 10:40
        """
        db = self.quote(schema)
        rows = self._fetch(
            f"SELECT kc.name FROM {db}.sys.key_constraints kc "
            f"JOIN {db}.sys.tables t ON kc.parent_object_id = t.object_id "
            f"JOIN {db}.sys.schemas s ON t.schema_id = s.schema_id "
            f"WHERE kc.type = 'PK' AND t.name = ? AND s.name = 'dbo'", [table])
        return str(rows[0][0]) if rows else ''

    def alter_table(self, schema, table, add_columns=None, modify_columns=None,
                    drop_columns=None, primary_key=None, add_indexes=None,
                    drop_indexes=None):
        """修改 SQL Server 表结构（字段 / 主键 / 普通索引）

        参数:
            schema: 数据库名
            table: 表名
            add_columns: 新增字段定义
            modify_columns: 修改后的字段定义（按 name 匹配）
            drop_columns: 要删除的字段名
            primary_key: 变更后的主键列名列表; None 不修改, 空列表删除主键
            add_indexes: 需要新建的普通索引
            drop_indexes: 需要删除的索引名列表

        返回:
            tuple: (是否成功, 提示信息)
        """
        full = f"{self.quote(schema)}.{self.quote('dbo')}.{self.quote(table)}"
        statements = []

        for column in add_columns or []:
            null_sql = "NULL" if column.get('nullable', True) else "NOT NULL"
            statements.append(
                f"ALTER TABLE {full} ADD {self._column_sql(column)} {null_sql}")

        # 主键变化时先删旧主键: 否则旧主键字段修改类型/可空会被主键约束挡住
        pk_changed = False
        if primary_key is not None:
            current_pk = self._query_primary_keys(schema, table)
            desired_pk = [str(col) for col in primary_key]
            pk_changed = ([c.lower() for c in current_pk]
                          != [c.lower() for c in desired_pk])
            if pk_changed and current_pk:
                pk_name = self._primary_key_constraint_name(schema, table)
                if pk_name:
                    statements.append(
                        f"ALTER TABLE {full} DROP CONSTRAINT {self.quote(pk_name)}")

        for column in modify_columns or []:
            null_sql = "NULL" if column.get('nullable', True) else "NOT NULL"
            statements.append(
                f"ALTER TABLE {full} ALTER COLUMN {self._column_sql(column)} {null_sql}")

        for name in drop_indexes or []:
            statements.append(f"DROP INDEX {self.quote(name)} ON {full}")

        for name in drop_columns or []:
            statements.append(f"ALTER TABLE {full} DROP COLUMN {self.quote(name)}")

        if pk_changed and primary_key:
            cols = ", ".join(self.quote(col) for col in primary_key)
            statements.append(f"ALTER TABLE {full} ADD PRIMARY KEY ({cols})")

        for index in add_indexes or []:
            unique = "UNIQUE " if index.get('unique') else ""
            cols = ", ".join(self.quote(col) for col in (index.get('columns') or []))
            statements.append(
                f"CREATE {unique}INDEX {self.quote(index['name'])} ON {full} ({cols})")

        return self._run_ddl(statements)

    # ================= 库/表管理 =================
    def qualified_name(self, schema, table):
        """构造 SQL Server 三段式表名（库.dbo.表）

        参数:
            schema: 数据库名
            table: 表名

        返回:
            str: 完整表名
        """
        return (f"{self.quote(schema)}.{self.quote('dbo')}.{self.quote(table)}")

    def _run_ddl_autocommit(self, statements):
        """在自动提交模式下执行 DDL

        SQL Server 的 CREATE / ALTER / DROP DATABASE 不允许出现在多语句事务中,
        而 pyodbc 连接默认关闭自动提交, 因此这里临时打开 autocommit。

        参数:
            statements: SQL 语句列表

        返回:
            tuple: (是否成功, 提示信息)

        作者: user-lwl
        时间: 2026-11-23 19:00
        """
        if not statements:
            return True, "没有结构变更"

        old_autocommit = getattr(self.connection, 'autocommit', False)
        cursor = self.connection.cursor()
        executed = 0
        try:
            self.connection.autocommit = True
            for sql in statements:
                cursor.execute(sql)
                executed += 1
            return True, f"已执行 {executed} 条结构变更语句"
        except Exception as e:
            return False, f"第 {executed + 1} 条变更失败: {_friendly_error(e)}"
        finally:
            try:
                cursor.close()
            finally:
                try:
                    self.connection.autocommit = old_autocommit
                except Exception:
                    pass

    def create_database(self, name, charset='', collation=''):
        """新建 SQL Server 数据库

        参数:
            name: 数据库名
            charset: 字符集（SQL Server 无此选项, 忽略）
            collation: 排序规则（语法与 MySQL 不同, 这里不拼接）

        返回:
            tuple: (是否成功, 提示信息)
        """
        return self._run_ddl_autocommit([f"CREATE DATABASE {self.quote(name)}"])

    def _database_state(self, name):
        """读取数据库状态

        参数:
            name: 数据库名

        返回:
            str: ONLINE / RESTORING / ...（不存在返回空串）
        """
        sql = "SELECT state_desc FROM sys.databases WHERE name = ?"
        try:
            rows = self._fetch(sql, [name])
        except Exception:
            return ''
        return str(rows[0][0]) if rows else ''

    def drop_database(self, name):
        """删除 SQL Server 数据库（先断开其它会话再删除）

        RESTORING 状态的库不允许 ALTER DATABASE, 这类库直接 DROP。

        参数:
            name: 数据库名

        返回:
            tuple: (是否成功, 提示信息)
        """
        quoted = self.quote(name)
        statements = []
        if self._database_state(name) != 'RESTORING':
            statements.append(
                f"ALTER DATABASE {quoted} SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
        statements.append(f"DROP DATABASE {quoted}")
        return self._run_ddl_autocommit(statements)

    # ================= 建表与批量导入 =================
    def _column_sql(self, column):
        """把统一字段定义转换为 SQL Server 列定义

        参数:
            column: {'name','type','length','decimal'}

        返回:
            str: 列定义
        """
        name = self.quote(column['name'])
        field_type = str(column.get('type') or 'C').upper()
        length = max(1, int(column.get('length') or 1))
        decimal = max(0, int(column.get('decimal') or 0))

        if field_type == 'N':
            length = max(1, min(38, length))
            decimal = min(decimal, max(0, length - 1))
            return f"{name} DECIMAL({length},{decimal})" if decimal else f"{name} DECIMAL({length})"
        if field_type == 'D':
            return f"{name} DATE"
        if field_type == 'L':
            return f"{name} BIT"
        return f"{name} NVARCHAR({min(4000, length)})"

    @synchronized
    def create_table(self, schema, table, columns, indexes=None):
        """创建 SQL Server 表（统一放在 dbo 架构下, 可同时设置主键与索引）

        参数:
            schema: 数据库名
            table: 表名
            columns: 字段定义列表
            indexes: 建表后同时创建的普通索引列表

        返回:
            tuple: (是否成功, 提示信息)
        """
        if not columns:
            return False, "没有可导入的字段"

        column_defs = [self._create_column_sql(column) for column in columns]
        pk_columns = [column['name'] for column in columns if column.get('is_pk')]
        if pk_columns:
            column_defs.append(
                "PRIMARY KEY (" + ", ".join(self.quote(c) for c in pk_columns) + ")")
        full = f"{self.quote(schema)}.{self.quote('dbo')}.{self.quote(table)}"
        statements = [f"CREATE TABLE {full} ({', '.join(column_defs)})"]
        for index in indexes or []:
            unique = "UNIQUE " if index.get('unique') else ""
            cols = ", ".join(self.quote(c) for c in (index.get('columns') or []))
            statements.append(
                f"CREATE {unique}INDEX {self.quote(index['name'])} ON {full} ({cols})")

        cursor = self.connection.cursor()
        try:
            for statement in statements:
                cursor.execute(statement)
            self.connection.commit()
            self._pk_cache.clear()
            return True, "表创建成功"
        except Exception as e:
            try:
                self.connection.rollback()
            except Exception:
                pass
            return False, f"建表失败: {_friendly_error(e)}"
        finally:
            cursor.close()

    @synchronized
    def insert_rows(self, schema, table, columns, rows):
        """批量插入数据到 SQL Server 表

        参数:
            schema: 数据库名
            table: 表名
            columns: 字段定义列表
            rows: 值列表的列表

        返回:
            tuple: (是否成功, 提示信息)
        """
        if not rows:
            return True, "没有数据"

        names = ", ".join(self.quote(column['name']) for column in columns)
        holders = ", ".join("?" for _ in columns)
        sql = (f"INSERT INTO {self.quote(schema)}.{self.quote('dbo')}."
               f"{self.quote(table)} ({names}) VALUES ({holders})")

        cursor = self.connection.cursor()
        try:
            cursor.executemany(sql, rows)
            self.connection.commit()
            return True, f"已插入 {len(rows)} 行"
        except Exception as e:
            try:
                self.connection.rollback()
            except Exception:
                pass
            return False, f"插入失败: {_friendly_error(e)}"
        finally:
            cursor.close()


# ======================================================================
# 工厂与工具函数
# ======================================================================
_CLIENTS = {
    DB_ORACLE: OracleClient,
    DB_MYSQL: MySQLClient,
    DB_SQLSERVER: SQLServerClient,
}


def create_client(conn_info):
    """根据连接信息创建对应数据库客户端

    参数:
        conn_info: 连接信息字典（需含 db_type）

    返回:
        BaseClient: 客户端实例
    """
    db_type = (conn_info or {}).get('db_type') or DB_ORACLE
    cls = _CLIENTS.get(db_type.lower(), OracleClient)
    return cls(conn_info)


def test_connection(conn_info):
    """测试连接（静态方法统一入口）

    参数:
        conn_info: 连接信息字典

    返回:
        tuple: (是否成功, 提示信息)
    """
    db_type = (conn_info or {}).get('db_type') or DB_ORACLE
    cls = _CLIENTS.get(db_type.lower(), OracleClient)
    return cls.test_connection(conn_info)


def _friendly_error(exc):
    """将底层异常转换为较友好的提示文本

    参数:
        exc: 异常对象

    返回:
        str: 友好错误文本
    """
    text = str(exc)
    # 去除多余换行与堆栈噪音
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 300:
        text = text[:300] + "..."
    return text


def get_table_display_name(schema, table):
    """生成表在树/标签页中展示的完整名称

    参数:
        schema: 库名或 Schema 名
        table: 表名

    返回:
        str: 完整限定名
    """
    return f"{schema}.{table}"
