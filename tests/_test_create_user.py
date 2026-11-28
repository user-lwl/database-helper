# -*- coding: utf-8 -*-
"""Oracle 新建用户回归测试

覆盖:
    1. 三种客户端对「新建用户」的支持标记
    2. Oracle 建用户 SQL 生成（用户名大写、表空间、角色、配额）
    3. 表空间列表与默认值读取
    4. 新建用户对话框：默认值、输入校验、提交
    5. 主窗口入口：合并为「新建数据库/用户」后按库类型分别打开对应对话框

作者: user-lwl
时间: 2026-11-24 19:00
"""

import os
import sys
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtCore import QPoint
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from core.db_client import MySQLClient, OracleClient, SQLServerClient

app = QApplication.instance() or QApplication(sys.argv)

RESULTS = []


def check(name, cond, detail=''):
    """记录单条断言结果

    参数:
        name: 断言名称
        cond: 断言结果
        detail: 失败时的补充信息
    """
    ok = bool(cond)
    RESULTS.append((name, ok))
    print(('  [OK]   ' if ok else '  [FAIL] ') + name +
          ('' if ok or not detail else f' -> {detail}'))


def settle(ms=350):
    """等待后台任务完成"""
    QTest.qWait(ms)


def make_oracle_client():
    """构造一个不连库的 OracleClient 替身（只测 SQL 生成）

    返回:
        OracleClient: 实例，quote / _run_ddl / _fetch 已被替换
    """
    client = object.__new__(OracleClient)
    client.conn_info = {}
    client.db_type = 'oracle'
    client.executed = []

    def fake_quote(name):
        return '"' + str(name).replace('"', '""') + '"'

    def fake_run_ddl(statements):
        client.executed.append(list(statements))
        return True, '已执行 %d 条结构变更语句' % len(statements)

    client.quote = fake_quote
    client._run_ddl = fake_run_ddl
    return client


# ==================== 1. 支持标记 ====================
def test_supports_flag():
    """只有 Oracle 支持界面新建用户"""
    print('\n[1] 新建用户支持标记')
    check('Oracle 支持新建用户', OracleClient.supports_create_user(object.__new__(OracleClient)) is True)
    check('MySQL 不支持新建用户', MySQLClient.supports_create_user(object.__new__(MySQLClient)) is False)
    check('SQL Server 不支持新建用户',
          SQLServerClient.supports_create_user(object.__new__(SQLServerClient)) is False)


# ==================== 2. 建用户 SQL ====================
def test_create_user_sql():
    """用户名大写、表空间、角色与配额"""
    print('\n[2] 建用户 SQL 生成')
    client = make_oracle_client()
    ok, message = client.create_user('scott', 'tiger', 'USERS', 'TEMP',
                                     ['CONNECT', 'RESOURCE'])
    check('创建成功', ok, message)
    check('执行两批语句（建用户 + 配额）', len(client.executed) == 2, str(client.executed))

    first = client.executed[0]
    create_sql = first[0]
    check('用户名转大写', '"SCOTT"' in create_sql, create_sql)
    check('密码带引号', 'IDENTIFIED BY "tiger"' in create_sql, create_sql)
    check('默认表空间', 'DEFAULT TABLESPACE "USERS"' in create_sql, create_sql)
    check('临时表空间', 'TEMPORARY TABLESPACE "TEMP"' in create_sql, create_sql)
    check('授予 CONNECT', 'GRANT CONNECT TO "SCOTT"' in first, str(first))
    check('授予 RESOURCE', 'GRANT RESOURCE TO "SCOTT"' in first, str(first))

    quota_sql = client.executed[1][0]
    check('放开表空间配额', 'QUOTA UNLIMITED ON "USERS"' in quota_sql, quota_sql)

    # 显式带引号的用户名保留原样（支持大小写混合）
    client2 = make_oracle_client()
    client2.create_user('"myUser"', 'pwd')
    check('带引号的用户名保持原样', '"myUser"' in client2.executed[0][0],
          client2.executed[0][0])
    check('未指定表空间时不拼表空间子句',
          'TABLESPACE' not in client2.executed[0][0], client2.executed[0][0])

    # 参数校验
    client3 = make_oracle_client()
    ok, message = client3.create_user('', 'pwd')
    check('空用户名被拒绝', not ok and '用户名' in message, message)
    ok, message = client3.create_user('scott', '')
    check('空密码被拒绝', not ok and '密码' in message, message)
    check('校验失败不执行 DDL', not client3.executed, str(client3.executed))


def test_tablespaces():
    """表空间列表与默认值"""
    print('\n[3] 表空间读取')
    client = object.__new__(OracleClient)
    client.conn_info = {}

    def fake_fetch(sql, params=None):
        if 'dba_tablespaces' in sql:
            if "contents = 'TEMPORARY'" in sql:
                return [('TEMP',), ('TEMP_TBS',)]
            return [('SYSTEM',), ('USERS',), ('USERS_DATA',)]
        if 'database_properties' in sql:
            return [('DEFAULT_PERMANENT_TABLESPACE', 'USERS'),
                    ('DEFAULT_TEMP_TABLESPACE', 'TEMP')]
        return []

    client._fetch = fake_fetch
    permanent = client.list_tablespaces(False)
    temporary = client.list_tablespaces(True)
    check('永久表空间列出', 'USERS' in permanent and 'SYSTEM' in permanent, str(permanent))
    check('USERS 排在最前', permanent[0] == 'USERS', str(permanent))
    check('临时表空间列出', 'TEMP' in temporary, str(temporary))
    check('TEMP 排在最前', temporary[0] == 'TEMP', str(temporary))

    defaults = client.get_default_tablespaces()
    check('读取默认表空间', defaults == ('USERS', 'TEMP'), str(defaults))

    def broken_fetch(sql, params=None):
        raise RuntimeError('权限不足')

    client._fetch = broken_fetch
    check('读取失败回退 USERS/TEMP',
          client.get_default_tablespaces() == ('USERS', 'TEMP'))


# ==================== 4. 对话框 ====================
class FakeOracleClient:
    """对话框用的 Oracle 客户端替身"""

    db_type = 'oracle'

    def __init__(self):
        self.created = None

    def supports_create_user(self):
        return True

    def supports_database_ddl(self):
        # 模拟 Oracle: 不支持界面建库
        return False

    def list_tablespaces(self, temporary=False):
        return ['TEMP', 'TEMP_TBS'] if temporary else ['SYSTEM', 'USERS']

    def get_default_tablespaces(self):
        return ('USERS', 'TEMP')

    def create_user(self, name, pwd, default_ts, temp_ts, roles):
        self.created = (name, pwd, default_ts, temp_ts, roles)
        return True, '用户创建成功'


def test_dialog():
    """默认值、校验与提交"""
    print('\n[4] 新建用户对话框')
    import ui.create_user_dialog as cud

    fake = FakeOracleClient()
    dlg = cud.CreateUserDialog(fake, {'name': 'local@ORCL'})
    dlg.show()
    settle(500)

    check('默认表空间默认 USERS', dlg.default_ts_combo.currentText() == 'USERS',
          dlg.default_ts_combo.currentText())
    check('临时表空间默认 TEMP', dlg.temp_ts_combo.currentText() == 'TEMP',
          dlg.temp_ts_combo.currentText())
    check('默认勾选授予角色', dlg.grant_check.isChecked())

    captured = []
    with patch.object(cud, 'warning', lambda parent, title, text, *a, **k: captured.append(text)):
        dlg.name_edit.setText('')
        dlg.submit()
        check('空用户名被拦截', captured and '用户名' in captured[-1], str(captured))

        captured.clear()
        dlg.name_edit.setText('1bad')
        dlg.pwd_edit.setText('pwd')
        dlg.pwd2_edit.setText('pwd')
        dlg.submit()
        check('非法用户名被拦截', captured and '字母' in captured[-1], str(captured))

        captured.clear()
        dlg.name_edit.setText('scott')
        dlg.pwd_edit.setText('pwd')
        dlg.pwd2_edit.setText('pwd2')
        dlg.submit()
        check('两次密码不一致被拦截', captured and '不一致' in captured[-1], str(captured))

    with patch.object(cud, 'success', lambda *a, **k: None), \
            patch.object(cud, 'show_error', lambda *a, **k: None):
        dlg.name_edit.setText('scott')
        dlg.pwd_edit.setText('tiger')
        dlg.pwd2_edit.setText('tiger')
        dlg.submit()
        settle(600)

    check('调用了建用户接口', fake.created is not None, str(fake.created))
    check('用户名透传', fake.created and fake.created[0] == 'scott', str(fake.created))
    check('表空间透传', fake.created and fake.created[2] == 'USERS' and
          fake.created[3] == 'TEMP', str(fake.created))
    check('默认授予角色', fake.created and fake.created[4] == ['CONNECT', 'RESOURCE'],
          str(fake.created))
    check('记录创建的用户名大写', dlg.created_user == 'SCOTT', dlg.created_user)


# ==================== 5. 主窗口入口 ====================
class FakeMysqlClient:
    """主窗口用的 MySQL 客户端替身"""

    db_type = 'mysql'

    def supports_create_user(self):
        return False

    def supports_database_ddl(self):
        return True

    def list_schemas(self):
        return ['demo']


def test_main_window_entry():
    """合并入口: 按库类型分别打开新建数据库 / 新建用户对话框"""
    print('\n[5] 主窗口入口（新建数据库/用户）')
    import ui.main_window as mwmod

    try:
        window = mwmod.MainWindow()
    except Exception as e:
        check('主窗口可构造', False, repr(e))
        return

    opened_user = []
    opened_db = []
    try:
        class FakeUserDialog:
            Accepted = 1

            def __init__(self, *args, **kwargs):
                self.created_user = 'SCOTT'

            def exec_(self):
                opened_user.append(True)
                return self.Accepted

        class FakeDbDialog:
            Accepted = 1

            def __init__(self, *args, **kwargs):
                self.created_database = 'demo2'

            def exec_(self):
                opened_db.append(True)
                return self.Accepted

        # MySQL: 走新建数据库对话框
        window.clients['c-mysql'] = FakeMysqlClient()
        with patch('ui.create_database_dialog.CreateDatabaseDialog', FakeDbDialog), \
                patch.object(window, 'load_schemas', lambda *a, **k: None):
            window.new_database_or_user('c-mysql')
        check('MySQL 打开新建数据库对话框', opened_db == [True], str(opened_db))

        # Oracle: 走新建用户对话框
        window.clients['c-ora'] = FakeOracleClient()
        with patch('ui.create_user_dialog.CreateUserDialog', FakeUserDialog), \
                patch.object(window, 'load_schemas', lambda *a, **k: None):
            window.new_database_or_user('c-ora')
        check('Oracle 打开新建用户对话框', opened_user == [True], str(opened_user))

        # 直接调用 new_database 时 Oracle 兜底转新建用户
        calls = []
        with patch.object(window, 'new_user', lambda cid=None: calls.append(cid)):
            window.new_database('c-ora')
        check('Oracle 走 new_database 时转为新建用户', calls == ['c-ora'], str(calls))

        check('工具栏按钮文案合并',
              '新建数据库/用户' in window.btn_user.text(), window.btn_user.text())
    finally:
        window.close()


def main():
    """执行全部用例

    返回:
        int: 进程退出码（0 表示全部通过）
    """
    print('=' * 60)
    print('Oracle 新建用户回归测试')
    print('=' * 60)

    test_supports_flag()
    test_create_user_sql()
    test_tablespaces()
    test_dialog()
    test_main_window_entry()

    failed = [name for name, ok in RESULTS if not ok]
    print('\n' + '=' * 60)
    print(f'共 {len(RESULTS)} 项, 通过 {len(RESULTS) - len(failed)} 项, 失败 {len(failed)} 项')
    if failed:
        for name in failed:
            print('  失败: ' + name)
        print('结果: 存在失败')
        return 1
    print('结果: 全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
