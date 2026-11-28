# -*- coding: utf-8 -*-
"""
Oracle 连接与元数据管理器
负责建立/释放数据库连接, 读取表、字段、Schema 等元数据, 并提供简单查询能力。
作者: user-lwl
时间: 2026-11-26 10:40
"""

# 数据库驱动兼容导入: 优先使用传统 cx_Oracle, 未安装时回退到官方继任者 oracledb (API 完全兼容)
# 作者: user-lwl  2026-11-22 10:30
try:
    import cx_Oracle
except ImportError:
    import oracledb as cx_Oracle

from typing import List, Dict, Optional, Tuple
from utils.logger import Logger


class OracleManager:
    """Oracle 连接管理（早期实现, 供备份/还原页复用）"""

    def __init__(self):
        """初始化管理器, 此时尚未建立连接"""
        self.connection = None
        self.logger = Logger()

    def connect(self, host: str, port: str, sid: str, username: str, password: str) -> Tuple[bool, str]:
        """建立数据库连接

        参数:
            host: 主机名/IP
            port: 监听端口
            sid: 实例 SID
            username: 用户名
            password: 密码

        返回:
            tuple: (是否成功, 提示信息)
        """
        try:
            dsn = cx_Oracle.makedsn(host, int(port), sid=sid)
            self.connection = cx_Oracle.connect(username, password, dsn)
            self.logger.log_operation("CONNECTION", f"Connected to {host}:{port}/{sid} as {username}")
            return True, "连接成功"
        except cx_Oracle.DatabaseError as e:
            error, = e.args
            self.logger.log_operation("CONNECTION", f"Connection failed: {error.message}", "ERROR")
            return False, f"连接失败: {error.message}"
        except Exception as e:
            self.logger.log_operation("CONNECTION", f"Unexpected error: {str(e)}", "ERROR")
            return False, f"连接失败: {str(e)}"

    def disconnect(self):
        """关闭当前连接（未连接时静默返回）"""
        if self.connection:
            try:
                self.connection.close()
                self.logger.log_operation("CONNECTION", "Disconnected from database")
            except Exception as e:
                self.logger.log_operation("CONNECTION", f"Disconnect error: {str(e)}", "ERROR")
            finally:
                self.connection = None

    def is_connected(self) -> bool:
        """判断当前是否处于已连接状态

        返回:
            bool: 连接对象存在且未关闭时返回 True
        """
        return self.connection is not None and not self.connection.closed

    def test_connection(self, host: str, port: str, sid: str, username: str, password: str) -> Tuple[bool, str]:
        """用一次性连接测试账号是否可用（不影响当前连接）

        参数:
            host: 主机名/IP
            port: 监听端口
            sid: 实例 SID
            username: 用户名
            password: 密码

        返回:
            tuple: (是否成功, 提示信息)
        """
        try:
            dsn = cx_Oracle.makedsn(host, int(port), sid=sid)
            test_conn = cx_Oracle.connect(username, password, dsn)
            test_conn.close()
            return True, "连接测试成功"
        except cx_Oracle.DatabaseError as e:
            error, = e.args
            return False, f"连接测试失败: {error.message}"
        except Exception as e:
            return False, f"连接测试失败: {str(e)}"

    def get_tables(self, schema: Optional[str] = None) -> Tuple[bool, List[str], str]:
        """读取表名列表

        参数:
            schema: 指定 Schema, 为空则读当前用户下的表

        返回:
            tuple: (是否成功, 表名列表, 提示信息)
        """
        if not self.is_connected():
            return False, [], "数据库未连接"

        try:
            cursor = self.connection.cursor()

            if schema:
                query = """
                    SELECT table_name 
                    FROM all_tables 
                    WHERE owner = :schema
                    ORDER BY table_name
                """
                cursor.execute(query, {"schema": schema.upper()})
            else:
                query = """
                    SELECT table_name 
                    FROM user_tables 
                    ORDER BY table_name
                """
                cursor.execute(query)

            tables = [row[0] for row in cursor.fetchall()]
            cursor.close()

            self.logger.log_operation("DATABASE", f"Retrieved {len(tables)} tables")
            return True, tables, "获取表列表成功"

        except cx_Oracle.DatabaseError as e:
            error, = e.args
            self.logger.log_operation("DATABASE", f"Failed to get tables: {error.message}", "ERROR")
            return False, [], f"获取表列表失败: {error.message}"
        except Exception as e:
            self.logger.log_operation("DATABASE", f"Unexpected error: {str(e)}", "ERROR")
            return False, [], f"获取表列表失败: {str(e)}"

    def get_table_info(self, table_name: str, schema: Optional[str] = None) -> Tuple[bool, Dict, str]:
        """读取单表的行数与字段信息

        参数:
            table_name: 表名
            schema: 所属 Schema, 为空表示当前用户

        返回:
            tuple: (是否成功, {name/schema/row_count/columns}, 提示信息)
        """
        if not self.is_connected():
            return False, {}, "数据库未连接"

        try:
            cursor = self.connection.cursor()

            owner = schema.upper() if schema else None

            row_count_query = f"SELECT COUNT(*) FROM {owner + '.' if owner else ''}{table_name}"
            cursor.execute(row_count_query)
            row_count = cursor.fetchone()[0]

            table_info = {
                "name": table_name,
                "schema": schema,
                "row_count": row_count,
                "columns": []
            }

            columns_query = """
                SELECT column_name, data_type, data_length, nullable
                FROM all_tab_columns
                WHERE table_name = :table_name
                AND (:schema IS NULL OR owner = :schema)
                ORDER BY column_id
            """
            cursor.execute(columns_query, {"table_name": table_name.upper(), "schema": owner})

            for row in cursor.fetchall():
                table_info["columns"].append({
                    "name": row[0],
                    "type": row[1],
                    "length": row[2],
                    "nullable": row[3] == 'Y'
                })

            cursor.close()

            self.logger.log_operation("DATABASE", f"Retrieved info for table: {table_name}")
            return True, table_info, "获取表信息成功"

        except cx_Oracle.DatabaseError as e:
            error, = e.args
            self.logger.log_operation("DATABASE", f"Failed to get table info: {error.message}", "ERROR")
            return False, {}, f"获取表信息失败: {error.message}"
        except Exception as e:
            self.logger.log_operation("DATABASE", f"Unexpected error: {str(e)}", "ERROR")
            return False, {}, f"获取表信息失败: {str(e)}"

    def get_schemas(self) -> Tuple[bool, List[str], str]:
        """读取全部 Schema（用户）列表

        返回:
            tuple: (是否成功, Schema 列表, 提示信息)
        """
        if not self.is_connected():
            return False, [], "数据库未连接"

        try:
            cursor = self.connection.cursor()

            query = """
                SELECT username 
                FROM all_users 
                ORDER BY username
            """
            cursor.execute(query)

            schemas = [row[0] for row in cursor.fetchall()]
            cursor.close()

            self.logger.log_operation("DATABASE", f"Retrieved {len(schemas)} schemas")
            return True, schemas, "获取模式列表成功"

        except cx_Oracle.DatabaseError as e:
            error, = e.args
            self.logger.log_operation("DATABASE", f"Failed to get schemas: {error.message}", "ERROR")
            return False, [], f"获取模式列表失败: {error.message}"
        except Exception as e:
            self.logger.log_operation("DATABASE", f"Unexpected error: {str(e)}", "ERROR")
            return False, [], f"获取模式列表失败: {str(e)}"

    def execute_query(self, query: str) -> Tuple[bool, List, str]:
        """执行查询并返回全部结果行

        参数:
            query: SQL 文本（只读查询）

        返回:
            tuple: (是否成功, 结果行列表, 提示信息)
        """
        if not self.is_connected():
            return False, [], "数据库未连接"

        try:
            cursor = self.connection.cursor()
            cursor.execute(query)
            results = cursor.fetchall()
            cursor.close()

            self.logger.log_operation("DATABASE", f"Query executed successfully")
            return True, results, "查询执行成功"

        except cx_Oracle.DatabaseError as e:
            error, = e.args
            self.logger.log_operation("DATABASE", f"Query failed: {error.message}", "ERROR")
            return False, [], f"查询执行失败: {error.message}"
        except Exception as e:
            self.logger.log_operation("DATABASE", f"Unexpected error: {str(e)}", "ERROR")
            return False, [], f"查询执行失败: {str(e)}"

    def get_connection_info(self) -> Optional[Dict]:
        """读取当前连接的基本信息（版本、实例名、用户、DSN）

        返回:
            dict: 未连接或读取失败返回 None
        """
        if not self.is_connected():
            return None

        try:
            cursor = self.connection.cursor()

            version_query = "SELECT * FROM v$version WHERE rownum = 1"
            cursor.execute(version_query)
            version = cursor.fetchone()[0]

            instance_query = "SELECT instance_name FROM v$instance"
            cursor.execute(instance_query)
            instance = cursor.fetchone()[0]

            cursor.close()

            return {
                "version": version,
                "instance": instance,
                "user": self.connection.username,
                "dsn": self.connection.dsn
            }
        except Exception as e:
            self.logger.log_operation("DATABASE", f"Failed to get connection info: {str(e)}", "ERROR")
            return None
