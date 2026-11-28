# -*- coding: utf-8 -*-
"""新建数据库回归测试

覆盖:
    1. MySQL 建库 SQL 生成（字符集/排序规则可传入, 默认 utf8mb4_general_ci）
    2. 字符集/排序规则列表解析（information_schema）
    3. 新建数据库对话框: 字符集联动、默认值、名称校验、提交参数
    4. 主窗口右键菜单与工具栏: 合并为「新建数据库/用户」

作者: user-lwl
时间: 2026-11-26 10:20
"""

import os
import sys
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtWidgets import QApplication

import ui.create_database_dialog as cdd
import ui.main_window as mwmod
from core.db_client import BaseClient, MySQLClient, SQLServerClient

app = QApplication.instance() or QApplication(sys.argv)

PASSED = 0
FAILED = 0


def check(title, condition, detail=''):
    """断言并打印结果

    参数:
        title: 断言名称
        condition: 断言结果
        detail: 失败时的补充信息

    作者: user-lwl
    时间: 2026-11-26 10:20
    """
    global PASSED, FAILED
    if condition:
        PASSED += 1
        print(f'  [OK]   {title}')
    else:
        FAILED += 1
        print(f'  [FAIL] {title}' + (f' -> {detail}' if detail else ''))


def make_mysql_shell():
    """构造一个只做 SQL 拼接的 MySQL 客户端（不连库）

    返回:
        tuple: (客户端, 捕获到的语句列表)

    作者: user-lwl
    时间: 2026-11-26 10:20
    """
    client = object.__new__(MySQLClient)
    statements = []

    def fake_run_ddl(sqls):
        statements.extend(sqls)
        return True, '执行成功'

    client.quote = lambda name: f'`{name}`'
    client._run_ddl = fake_run_ddl
    return client, statements


def test_mysql_create_sql():
    """MySQL 建库 SQL: 字符集与排序规则可自定义"""
    print('\n[1] MySQL 建库 SQL')
    client, statements = make_mysql_shell()

    client.create_database('demo', 'utf8mb4', 'utf8mb4_bin')
    sql = statements[-1]
    check('自定义字符集生效', 'DEFAULT CHARACTER SET utf8mb4' in sql, sql)
    check('自定义排序规则生效', 'COLLATE utf8mb4_bin' in sql, sql)

    client.create_database('demo2')
    sql = statements[-1]
    check('不传参数时默认 utf8mb4', 'DEFAULT CHARACTER SET utf8mb4' in sql, sql)
    check('不传参数时默认 general_ci', 'COLLATE utf8mb4_general_ci' in sql, sql)

    client.create_database('demo3', 'gbk', 'gbk_chinese_ci')
    sql = statements[-1]
    check('可选 gbk 字符集', 'CHARACTER SET gbk' in sql and 'gbk_chinese_ci' in sql, sql)

    # 非法字符集/排序规则不能拼进 SQL（防注入）
    client.create_database('demo4', 'utf8mb4;drop database x', 'x;--')
    sql = statements[-1]
    check('非法字符集被忽略',
          'drop database' not in sql.lower() and 'CHARACTER SET' not in sql, sql)


def test_other_db_ignore_charset():
    """MySQL 之外的数据库忽略字符集参数"""
    print('\n[2] 其它数据库忽略字符集')

    base = object.__new__(BaseClient)
    captured = []
    base.quote = lambda name: f'"{name}"'
    base._run_ddl = lambda sqls: (captured.extend(sqls), (True, 'ok'))[1]
    base.create_database('demo', 'utf8mb4', 'utf8mb4_bin')
    check('通用建库 SQL 不含字符集', 'CHARACTER SET' not in captured[-1], captured[-1])

    mssql = object.__new__(SQLServerClient)
    captured2 = []
    mssql.quote = lambda name: f'[{name}]'
    mssql._run_ddl_autocommit = lambda sqls: (captured2.extend(sqls), (True, 'ok'))[1]
    mssql.create_database('demo', 'utf8mb4', 'utf8mb4_bin')
    check('SQL Server 建库 SQL 不含字符集',
          'CHARACTER SET' not in captured2[-1], captured2[-1])


def test_metadata_parsing():
    """字符集/排序规则列表解析"""
    print('\n[3] 字符集与排序规则列表')
    client = object.__new__(MySQLClient)

    def fake_execute(sql):
        if 'character_sets' in sql:
            return True, {'columns': [], 'rows': [['utf8mb4', 'utf8mb4_0900_ai_ci'],
                                                  ['gbk', 'gbk_chinese_ci']]}
        rows = [
            ['utf8mb4_general_ci', 'utf8mb4', 'YES'],
            ['utf8mb4_bin', 'utf8mb4', ''],
            ['gbk_chinese_ci', 'gbk', 'YES'],
        ]
        # 模拟 where character_set_name = 'x' 的过滤
        if 'character_set_name' in sql.split('order by')[0]:
            charset = sql.split("= '")[-1].split("'")[0]
            rows = [row for row in rows if row[1] == charset]
        return True, {'columns': [], 'rows': rows}

    client.execute_sql = fake_execute
    charsets = client.list_charsets()
    check('字符集数量', len(charsets) == 2, str(charsets))
    check('字符集带默认排序规则',
          charsets[0]['name'] == 'utf8mb4' and charsets[0]['default_collation'] == 'utf8mb4_0900_ai_ci',
          str(charsets))

    collations = client.list_collations('gbk')
    check('按字符集过滤排序规则', len(collations) == 1, str(collations))
    check('is_default 解析', collations[0]['is_default'] is True, str(collations))

    client.execute_sql = lambda sql: (False, 'ORA-00942')
    check('查询失败返回空列表', client.list_charsets() == [])


class FakeMysqlClient:
    """对话框用的 MySQL 客户端替身"""

    db_type = 'mysql'

    def __init__(self):
        self.created = None

    def supports_database_ddl(self):
        return True

    def supports_create_user(self):
        return False

    def list_charsets(self):
        return [{'name': 'utf8mb4', 'default_collation': 'utf8mb4_0900_ai_ci'},
                {'name': 'gbk', 'default_collation': 'gbk_chinese_ci'}]

    def list_collations(self, charset=''):
        rows = [{'name': 'utf8mb4_general_ci', 'charset': 'utf8mb4', 'is_default': False},
                {'name': 'utf8mb4_bin', 'charset': 'utf8mb4', 'is_default': False},
                {'name': 'utf8mb4_0900_ai_ci', 'charset': 'utf8mb4', 'is_default': True},
                {'name': 'gbk_chinese_ci', 'charset': 'gbk', 'is_default': True}]
        if charset:
            rows = [row for row in rows if row['charset'] == charset]
        return rows

    def create_database(self, name, charset='', collation=''):
        self.created = (name, charset, collation)
        return True, '建库成功'

    def list_schemas(self):
        return ['demo']


class FakeOracleClient:
    """还原对话框用的 Oracle 客户端替身"""

    db_type = 'oracle'

    def supports_database_ddl(self):
        return False

    def supports_create_user(self):
        return True

    def list_schemas(self):
        return ['DEMOUSER']


def settle(ms=500):
    """等待后台任务结束

    参数:
        ms: 等待毫秒数

    作者: user-lwl
    时间: 2026-11-26 10:20
    """
    from PyQt5.QtTest import QTest
    QTest.qWait(ms)


def test_dialog():
    """对话框: 默认值、联动、校验与提交"""
    print('\n[4] 新建数据库对话框')
    fake = FakeMysqlClient()
    dlg = cdd.CreateDatabaseDialog(fake, {'name': 'local@mysql', 'db_type': 'mysql'})
    dlg.show()
    settle(600)

    check('字符集下拉有内容', dlg.charset_combo.count() >= 2, str(dlg.charset_combo.count()))
    check('默认选中 utf8mb4', dlg.charset_combo.currentText() == 'utf8mb4',
          dlg.charset_combo.currentText())
    check('默认排序规则 general_ci',
          dlg.collation_combo.currentText() == 'utf8mb4_general_ci',
          dlg.collation_combo.currentText())

    dlg.charset_combo.setCurrentText('gbk')
    settle(150)
    check('切换字符集后排序规则联动',
          dlg.collation_combo.currentText() == 'gbk_chinese_ci',
          dlg.collation_combo.currentText())

    dlg.charset_combo.setCurrentText('utf8mb4')
    settle(150)
    dlg.collation_combo.setCurrentText('utf8mb4_bin')
    dlg.name_edit.setText('demo_db')
    preview = dlg.current_sql()
    check('预览语句带字符集与排序规则',
          'DEFAULT CHARACTER SET utf8mb4' in preview and 'COLLATE utf8mb4_bin' in preview,
          preview)

    captured = []
    with patch.object(cdd, 'warning',
                      lambda parent, title, text, *a, **k: captured.append(text)):
        dlg.name_edit.setText('')
        dlg.submit()
        check('空库名被拦截', captured and '数据库名' in captured[-1], str(captured))

        captured.clear()
        dlg.name_edit.setText('bad/name')
        dlg.submit()
        check('非法字符被拦截', captured and '不能包含' in captured[-1], str(captured))

    with patch.object(cdd, 'success', lambda *a, **k: None), \
            patch.object(cdd, 'show_error', lambda *a, **k: None):
        dlg.name_edit.setText('demo_db')
        dlg.submit()
        settle(600)

    check('调用建库接口', fake.created is not None, str(fake.created))
    check('库名与字符集透传',
          fake.created and fake.created[0] == 'demo_db'
          and fake.created[1] == 'utf8mb4' and fake.created[2] == 'utf8mb4_bin',
          str(fake.created))
    check('记录创建的库名', dlg.created_database == 'demo_db', dlg.created_database)
    dlg.close()


def test_non_mysql_hides_charset():
    """非 MySQL 不显示字符集/排序规则"""
    print('\n[5] 非 MySQL 隐藏字符集选项')

    class FakeMssql:
        db_type = 'sqlserver'

        def supports_database_ddl(self):
            return True

        def list_charsets(self):
            return []

        def list_collations(self, charset=''):
            return []

        def create_database(self, name, charset='', collation=''):
            return True, 'ok'

    dlg = cdd.CreateDatabaseDialog(FakeMssql(), {'name': 'local@mssql', 'db_type': 'sqlserver'})
    dlg.show()
    settle(300)
    check('SQL Server 隐藏字符集行', not dlg.charset_row.isVisible())
    check('SQL Server 隐藏排序规则行', not dlg.collation_row.isVisible())
    dlg.name_edit.setText('demo')
    check('预览为通用建库语句', dlg.current_sql().upper().startswith('CREATE DATABASE'), dlg.current_sql())
    dlg.close()


def test_main_window_entries():
    """主窗口: 右键菜单与工具栏合并为一个入口"""
    print('\n[6] 主窗口入口')

    class FakeItem:
        """只提供 data 的树节点替身"""

        def data(self, column, role):
            return {'kind': mwmod.NODE_CONN, 'conn_id': 'c-mysql'}

        def isExpanded(self):
            return False

        def setExpanded(self, value):
            pass

    try:
        window = mwmod.MainWindow()
    except Exception as exc:
        check('主窗口可构造', False, repr(exc))
        return

    actions = []
    try:
        window.clients['c-mysql'] = FakeMysqlClient()
        fake_item = FakeItem()
        with patch.object(window.tree, 'itemAt', lambda pos: fake_item), \
                patch.object(mwmod.QMenu, 'addAction',
                             lambda self, text, *a, **k: actions.append(text)), \
                patch.object(mwmod.QMenu, 'addSeparator', lambda self: None), \
                patch.object(mwmod.QMenu, 'exec_', lambda self, *a, **k: None):
            window.show_tree_menu(window.tree.rect().topLeft())

        check('右键菜单合并为「新建数据库/用户...」',
              '新建数据库/用户...' in actions, str(actions))
        check('不再出现独立的「新建用户...」', '新建用户...' not in actions, str(actions))
        check('不再出现独立的「新建数据库...」', '新建数据库...' not in actions, str(actions))
        check('工具栏按钮文案合并',
              window.btn_user.text() == '新建数据库/用户', window.btn_user.text())
    finally:
        window.close()


def test_restore_dialog_entry():
    """还原对话框: 按钮统一为「新建数据库/用户」并按库类型分流"""
    print('\n[7] 还原对话框入口')
    import ui.restore_dialog as rdm

    opened = []

    class FakeDbDialog:
        Accepted = 1

        def __init__(self, *args, **kwargs):
            self.created_database = 'demo_new'

        def exec_(self):
            opened.append('db')
            return self.Accepted

    class FakeUserDialog:
        Accepted = 1

        def __init__(self, *args, **kwargs):
            self.created_user = 'NEWUSER'

        def exec_(self):
            opened.append('user')
            return self.Accepted

    with patch.object(rdm.RestoreDialog, 'load_schemas', lambda self, *a, **k: None), \
            patch('ui.create_database_dialog.CreateDatabaseDialog', FakeDbDialog), \
            patch('ui.create_user_dialog.CreateUserDialog', FakeUserDialog):
        mysql_conn = {'name': 'local@mysql', 'db_type': 'mysql', 'host': 'localhost',
                      'username': 'root', 'password': 'x'}
        mysql_dlg = rdm.RestoreDialog(mysql_conn, FakeMysqlClient())
        mysql_dlg.create_target_db_or_user()
        check('MySQL 还原对话框打开新建数据库', opened == ['db'], str(opened))
        check('MySQL 按钮文案', '新建数据库/用户' in mysql_dlg.new_db_btn.text(),
              mysql_dlg.new_db_btn.text())
        check('MySQL 新库自动填入目标库', mysql_dlg.target_combo.currentText() == 'demo_new',
              mysql_dlg.target_combo.currentText())
        mysql_dlg.close()

        opened.clear()
        ora_conn = {'name': 'local@orcl', 'db_type': 'oracle', 'host': 'localhost',
                    'username': 'system', 'password': 'x'}
        ora_dlg = rdm.RestoreDialog(ora_conn, FakeOracleClient())
        check('Oracle 也显示新建入口', ora_dlg.new_db_btn.isVisibleTo(ora_dlg),
              str(ora_dlg.new_db_btn.isVisibleTo(ora_dlg)))
        ora_dlg.create_target_db_or_user()
        check('Oracle 还原对话框打开新建用户', opened == ['user'], str(opened))
        check('Oracle 新用户自动填入目标', ora_dlg.target_combo.currentText() == 'NEWUSER',
              ora_dlg.target_combo.currentText())
        ora_dlg.close()


def main():
    """执行全部用例

    返回:
        int: 进程退出码（0 表示全部通过）

    作者: user-lwl
    时间: 2026-11-26 10:20
    """
    print('=' * 60)
    print('新建数据库回归测试')
    print('=' * 60)

    test_mysql_create_sql()
    test_other_db_ignore_charset()
    test_metadata_parsing()
    test_dialog()
    test_non_mysql_hides_charset()
    test_main_window_entries()
    test_restore_dialog_entry()

    print('\n' + '=' * 60)
    print(f'通过 {PASSED} 项, 失败 {FAILED} 项')
    print('=' * 60)
    return 0 if FAILED == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
