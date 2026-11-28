# -*- coding: utf-8 -*-
"""
远程备份/还原相关回归测试（不需要真实数据库）

覆盖:
    - SQL Server 还原不再用本机路径判断 .bak 是否存在（远程服务器路径可用）
    - xp_fileexist 明确返回不存在时给出清晰错误
    - 定时任务执行器: 远程 Oracle 缺 SSH 配置时给出明确提示
    - 定时任务执行器: 连接信息以配置中的最新内容为准（含 SSH）

运行: python tests/test_remote_backup_restore.py
作者: user-lwl
时间: 2026-11-27 08:32
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import task_executor
from core.sqlserver_restore import restore_sqlserver_native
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


class FakeCursor:
    """按 SQL 返回固定结果的假游标"""

    def __init__(self, client):
        self.client = client
        self._rows = []

    def execute(self, sql):
        self.client.statements.append(sql)
        upper = sql.upper()
        if 'XP_FILEEXIST' in upper:
            self._rows = [(1 if self.client.file_exists else 0, 0, 1)]
        elif 'SERVERPROPERTY' in upper and 'INSTANCEDEFAULTDATAPATH' in upper:
            self._rows = [('C:\\Data', 'C:\\Log')]
        elif 'FILELISTONLY' in upper:
            self._rows = [['db_data', 'C:\\old.mdf', 'D'],
                          ['db_log', 'C:\\old.ldf', 'L']]
        else:
            self._rows = []

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)

    def nextset(self):
        return False

    def close(self):
        pass


class FakeConnection:
    """假数据库连接（只提供还原需要的最小能力）"""

    def __init__(self, client):
        self.client = client
        self.autocommit = False

    def cursor(self):
        return FakeCursor(self.client)

    def commit(self):
        pass


class FakeSQLServerClient:
    """假 SQL Server 客户端"""

    db_type = 'sqlserver'

    def __init__(self, file_exists=True):
        self.file_exists = file_exists
        self.statements = []
        self.connection = FakeConnection(self)

    def quote(self, name):
        return '[' + str(name) + ']'

    def _database_state(self, database):
        return 'ONLINE'


def test_sqlserver_remote_restore():
    """SQL Server 还原: 服务器端 .bak 路径不应被本机路径校验拦住"""
    # 故意用一个本机绝对不存在、但形如服务器路径的 .bak
    bak_path = 'D:\\Backup\\remote_demo.bak'
    check("测试用 .bak 本机确实不存在", not os.path.exists(bak_path))

    client = FakeSQLServerClient(file_exists=True)
    ok, message = restore_sqlserver_native(client, 'DemoDb', bak_path)
    check("服务器端存在的 .bak 可还原", ok, message)
    check("执行了 RESTORE DATABASE",
          any('RESTORE DATABASE' in sql for sql in client.statements),
          f"{client.statements[:2]}")

    client = FakeSQLServerClient(file_exists=False)
    ok, message = restore_sqlserver_native(client, 'DemoDb', bak_path)
    check("服务器端文件不存在时给出明确错误",
          not ok and '服务器端找不到备份文件' in message, message)


def test_task_remote_oracle_requires_ssh():
    """定时任务: 远程 Oracle 既无 exp 又无 SSH 时在连接前就报错"""
    from core import oracle_tools

    task = {
        'id': 't1',
        'method': 'dump',
        'backup_file': 'D:\\bak\\demo.dmp',
        'connection_info': {
            'db_type': 'oracle', 'host': '10.0.0.9', 'port': 1521,
            'sid': 'ORCL', 'username': 'system', 'password': 'p',
        },
    }

    # 模拟"本机只有 expdp、没有 exp、远程也没有 SSH"的环境, 避免真的去连库
    original_detect = oracle_tools.detect_tools
    oracle_tools.detect_tools = lambda force=False: {
        'exp': {'path': '', 'version': ''},
        'imp': {'path': '', 'version': ''},
        'expdp': {'path': 'C:\\oracle\\expdp.exe', 'version': '11.2.0.1.0'},
        'impdp': {'path': 'C:\\oracle\\impdp.exe', 'version': '11.2.0.1.0'},
    }
    try:
        try:
            task_executor.execute_backup_task(task)
        except Exception as e:
            message = str(e)
            check("缺 SSH 时明确提示", 'SSH' in message, message)
            check("提示可操作（配置 SSH 账号）", 'SSH 账号' in message, message)
        else:
            check("缺 SSH 时应当失败", False, '未抛出异常')

        # 连 expdp 也没有时, 应提示安装客户端
        oracle_tools.detect_tools = lambda force=False: {
            'exp': {'path': '', 'version': ''},
            'imp': {'path': '', 'version': ''},
            'expdp': {'path': '', 'version': ''},
            'impdp': {'path': '', 'version': ''},
        }
        try:
            task_executor.execute_backup_task(task)
        except Exception as e:
            check("工具全都缺失时明确报错", '未找到 expdp' in str(e), str(e))
        else:
            check("工具全都缺失时明确报错", False, '未抛出异常')
    finally:
        oracle_tools.detect_tools = original_detect


def test_fresh_connection_info():
    """定时任务: 连接信息以配置中的最新内容为准"""
    original = ConfigManager.get_connection

    def _fake_get_connection(self, connection_id):
        return {'id': connection_id, 'db_type': 'oracle', 'host': '10.0.0.2',
                'port': 1521, 'sid': 'ORCL', 'username': 'system',
                'password': 'new', 'ssh_host': '10.0.0.2', 'ssh_port': 22,
                'ssh_username': 'oracle', 'ssh_password': 'sshpwd'}

    ConfigManager.get_connection = _fake_get_connection
    try:
        merged = task_executor.fresh_connection_info({
            'connection_info': {'id': 'c1', 'host': '10.0.0.1',
                                'db_type': 'oracle', 'password': 'old'}})
        check("连接信息刷新为新配置", merged.get('ssh_username') == 'oracle', f"{merged}")
        check("旧快照被新配置覆盖", merged.get('host') == '10.0.0.2', f"{merged}")
        check("保留任务侧独有字段（无 id 时回退）",
              task_executor.fresh_connection_info(
                  {'connection_info': {'db_type': 'oracle', 'host': 'h'}}).get('host') == 'h')
    finally:
        ConfigManager.get_connection = original


def main():
    """执行全部远程备份/还原测试"""
    test_sqlserver_remote_restore()
    test_task_remote_oracle_requires_ssh()
    test_fresh_connection_info()

    print("=" * 50)
    if FAILED:
        print(f"失败 {len(FAILED)} 项: {', '.join(FAILED)}")
        sys.exit(1)
    print("全部通过")
    sys.exit(0)


if __name__ == '__main__':
    main()
