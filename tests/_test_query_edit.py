# -*- coding: utf-8 -*-
"""查询结果解锁编辑回归测试

覆盖:
    1. 单表查询解析（可编辑 / 不可编辑的各类 SQL）
    2. 锁定查询生成（Oracle ROWID、MySQL 主键、SQL Server 更新锁）
    3. 定位值提取与 UPDATE 生成
    4. 查询窗口交互: 默认只读 → 解锁编辑 → 改单元格 → 提交 / 回滚
    5. SQL 编辑器补全弹框定位与提交/回滚按钮高亮样式

作者: user-lwl
时间: 2026-11-24 17:55
"""

import os
import sys
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QAbstractItemView, QApplication

import core.query_edit as qe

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


def settle(ms=400):
    """等待后台任务与事件循环收敛"""
    QTest.qWait(ms)


class FakeClient:
    """查询窗口用的客户端替身（默认按 Oracle 行为返回结果）"""

    def __init__(self, db_type='oracle', primary_keys=None):
        self.db_type = db_type
        self._pk = list(primary_keys or [])
        self.connection = FakeConnection(self)
        self.executed = []      # (sql, params)
        self.queries = []       # execute_sql 收到的 SQL
        self.committed = 0
        self.rolled = 0

    def connect(self):
        return True, '已连接'

    def close(self):
        pass

    def list_schemas(self):
        return ['SCOTT']

    def list_tables(self, schema):
        return ['EMP']

    def get_primary_keys(self, schema, table):
        return list(self._pk)

    def quote(self, name):
        return '"' + str(name).replace('"', '""') + '"'

    def commit(self):
        self.committed += 1
        return True, '事务已提交'

    def rollback(self):
        self.rolled += 1
        return True, '事务已回滚'

    def execute_sql(self, sql):
        self.queries.append(sql)
        upper = sql.upper()
        if 'ROWID' in upper or '__KEY_0__' in upper:
            return True, {
                'columns': ['ID', 'NAME', '__RID__'],
                'rows': [[1, 'A', 'AAA'], [2, 'B', 'BBB']],
                'rowcount': 2, 'is_select': True,
            }
        return True, {
            'columns': ['ID', 'NAME'],
            'rows': [[1, 'A'], [2, 'B']],
            'rowcount': 2, 'is_select': True,
        }


class FakeCursor:
    """游标替身: 记录执行的 UPDATE"""

    def __init__(self, client):
        self._client = client
        self.rowcount = 1

    def execute(self, sql, params=None):
        self._client.executed.append((sql, params))

    def close(self):
        pass


class FakeConnection:
    """连接替身"""

    def __init__(self, client):
        self._client = client

    def cursor(self):
        return FakeCursor(self._client)


# ==================== 1. 单表解析 ====================
def test_parse():
    """只允许单表简单查询"""
    print('\n[1] 单表查询解析')
    ok_cases = [
        'select * from emp',
        'SELECT id, name FROM SCOTT.EMP',
        'select e.id, e.name from emp e where e.id > 0 order by e.id',
        '"select * from ""SCOTT"".""EMP"" where id=1"',
    ]
    for sql in ok_cases:
        sql = sql.strip('"').replace('""', '"')
        check(f'可编辑: {sql[:42]}', qe.parse_single_table(sql) is not None)

    bad_cases = [
        'select * from emp e join dept d on e.deptno = d.deptno',
        'select deptno, count(*) from emp group by deptno',
        'select * from emp where id in (select id from x)',
        'select * from emp union select * from emp2',
        'select distinct id from emp',
        'select * from emp, dept',
        'with t as (select * from emp) select * from t',
        '',
    ]
    for sql in bad_cases:
        check(f'不可编辑: {sql[:36]}', qe.parse_single_table(sql) is None)

    parsed = qe.parse_single_table('select e.id from emp e where e.id=1 order by e.id for update')
    check('识别表别名', parsed and parsed['alias'] == 'e', str(parsed))
    check('剥离原有 for update', parsed and 'for update' not in parsed['tail'].lower(),
          str(parsed))
    check('解析 schema.table', qe.parse_single_table('select * from SCOTT.EMP')['table'] == 'EMP')


# ==================== 2. 锁定查询 ====================
def test_locked_query():
    """按数据库方言生成带定位列的锁定查询"""
    print('\n[2] 锁定查询生成')
    oracle = FakeClient('oracle')
    parsed = qe.parse_single_table('select id, name from emp')
    plan = qe.build_locked_query(oracle, parsed, 'SCOTT')
    check('Oracle 使用 ROWID', plan and plan['key_columns'] == ['ROWID'], str(plan))
    check('Oracle 带 FOR UPDATE', plan and plan['sql'].upper().endswith('FOR UPDATE'),
          plan and plan['sql'])
    check('Oracle 追加定位别名', plan and '__RID__' in plan['sql'], plan and plan['sql'])

    mysql = FakeClient('mysql', primary_keys=['ID'])
    plan = qe.build_locked_query(mysql, qe.parse_single_table('select * from emp'), 'demo')
    check('MySQL 注入主键列', plan and '__KEY_0__' in plan['sql'], plan and plan['sql'])
    check('MySQL 星号补表前缀', plan and '`*`' not in plan['sql'], plan and plan['sql'])
    check('MySQL 带 FOR UPDATE', plan and plan['sql'].upper().endswith('FOR UPDATE'))

    no_pk = FakeClient('mysql', primary_keys=[])
    plan = qe.build_locked_query(no_pk, qe.parse_single_table('select * from emp'))
    check('无主键退化为整行定位', plan and plan['use_all_columns'] is True, str(plan))

    mssql = FakeClient('sqlserver', primary_keys=['ID'])
    plan = qe.build_locked_query(mssql, qe.parse_single_table('select * from emp'), 'dbo')
    check('SQL Server 用更新锁提示', plan and 'UPDLOCK' in plan['sql'].upper(),
          plan and plan['sql'])
    check('SQL Server 不用 FOR UPDATE', plan and 'FOR UPDATE' not in plan['sql'].upper())

    mssql_alias = FakeClient('sqlserver', primary_keys=['ID'])
    plan = qe.build_locked_query(mssql_alias,
                                 qe.parse_single_table('select * from emp e'), 'demo')
    check('SQL Server 表提示写在别名之后',
          plan and plan['sql'].upper().rstrip().endswith('WITH (UPDLOCK, ROWLOCK)'),
          plan and plan['sql'])


# ==================== 3. 定位值与 UPDATE ====================
def test_keys_and_update():
    """定位值提取与 UPDATE 语句生成"""
    print('\n[3] 定位值与 UPDATE')
    payload = {'columns': ['ID', 'NAME', '__RID__'],
               'rows': [[1, 'A', 'AAA'], [2, 'B', 'BBB']]}
    keys = qe.extract_keys(payload, ['__RID__'])
    check('提取 ROWID 定位值', keys == [['AAA'], ['BBB']], str(keys))
    check('缺少定位列返回 None',
          qe.extract_keys({'columns': ['ID'], 'rows': [[1]]}, ['__RID__']) is None)

    oracle = FakeClient('oracle')
    sql, params = qe.build_update_statement(oracle, 'SCOTT', 'EMP', ['ROWID'], ['AAA'],
                                            {'NAME': 'X'})
    check('Oracle UPDATE 按 ROWID', 'ROWID' in sql.upper(), sql)
    check('Oracle 参数为绑定字典', isinstance(params, dict) and params['rid'] == 'AAA', str(params))

    mysql = FakeClient('mysql', primary_keys=['ID'])
    sql, params = qe.build_update_statement(mysql, 'demo', 'EMP', ['ID'], [1], {'NAME': 'X'})
    check('MySQL UPDATE 按主键', '= %s WHERE' in sql and 'ID' in sql, sql)
    check('MySQL 参数为列表', isinstance(params, list) and params == ['X', 1], str(params))

    check('空值转换', qe.coerce_value('', 'old') is None)
    check('数字类型转换', qe.coerce_value('42', 1) == 42)
    check('文本保持原样', qe.coerce_value('abc', 'x') == 'abc')


# ==================== 4. 查询窗口交互 ====================
def test_oracle_case():
    """Oracle 未加引号的表名要按大写拼接（否则 ORA-00942）"""
    print('\n[3.1] Oracle 表名大小写')
    oracle = FakeClient('oracle')
    sql, _params = qe.build_update_statement(oracle, 'APPDB', 'td_kdm', ['ROWID'], ['AAA'],
                                             {'KMDM': 'A'})
    check('未加引号的表名转大写', 'TD_KDM' in sql, sql)
    check('未加引号的 schema 转大写', 'APPDB' in sql, sql)
    check('不再出现小写表名', '"td_kdm"' not in sql, sql)

    sql2, _params = qe.build_update_statement(
        oracle, 'appdb', 'td_kdm', ['ROWID'], ['AAA'], {'KMDM': 'A'},
        schema_quoted=True, table_quoted=True)
    check('原语句带引号时保持原样', '"td_kdm"' in sql2, sql2)


def test_no_pk_all_columns():
    """无主键: 用整行原始值定位"""
    print('\n[3.2] 无主键整行定位')
    mysql = FakeClient('mysql', primary_keys=[])
    plan = qe.build_locked_query(mysql, qe.parse_single_table('select * from t_log'), 'demo')
    check('无主键仍可解锁', plan is not None, str(plan))
    check('标记整行定位', plan and plan['use_all_columns'] is True)
    check('无主键不追加定位列', plan and plan['key_aliases'] == [])
    check('锁定查询带 FOR UPDATE', plan and plan['sql'].upper().endswith('FOR UPDATE'),
          plan and plan['sql'])

    sql, params = qe.build_update_statement(
        mysql, 'demo', 't_log', [], [], {'MSG': 'x'},
        where_columns=['ID', 'MSG'], where_values=[1, 'old'])
    check('MySQL 整行定位用 <=>', '<=> %s' in sql, sql)
    check('MySQL 整行定位参数顺序', params == ['x', 1, 'old'], str(params))

    mssql = FakeClient('sqlserver', primary_keys=[])
    sql, params = qe.build_update_statement(
        mssql, 'dbo', 't_log', [], [], {'MSG': 'x'},
        where_columns=['ID', 'MSG'], where_values=[1, None])
    check('SQL Server 处理 NULL 匹配', 'IS NULL AND ? IS NULL' in sql, sql)
    check('SQL Server 每列两个参数', params == ['x', 1, 1, None, None], str(params))


def test_query_tab_flow():
    """默认只读 → 解锁 → 改单元格 → 提交 / 回滚"""
    print('\n[4] 查询窗口交互')
    import ui.query_tab as qt

    fake = FakeClient('oracle')
    with patch.object(qt, 'create_client', lambda info: fake), \
            patch.object(qt, 'success', lambda *a, **k: None), \
            patch.object(qt, 'show_error', lambda *a, **k: None), \
            patch.object(qt, 'warning', lambda *a, **k: None):
        conn_info = {'db_type': 'oracle', 'host': '127.0.0.1',
                     'username': 'scott', 'password': 'x', 'sid': 'ORCL'}
        tab = qt.QueryTab('c1', conn_info, 'SCOTT', 'local')
        tab.show()
        settle(400)

        tab.editor.setPlainText('select * from EMP')
        tab.run_sql(False)
        settle(700)

        check('单表查询后「修改数据」可用', tab.edit_btn.isEnabled())
        check('结果表默认只读',
              tab.result_view.editTriggers() == QAbstractItemView.NoEditTriggers)
        check('默认不隐藏任何列', not tab.result_view.isColumnHidden(1))

        tab.toggle_edit_mode()
        settle(700)
        check('已进入编辑模式', tab._edit_mode)
        check('按钮文字变为「退出修改」', tab.edit_btn.text() == '退出修改', tab.edit_btn.text())
        check('结果表可编辑',
              tab.result_view.editTriggers() != QAbstractItemView.NoEditTriggers)
        check('定位列被隐藏', tab.result_view.isColumnHidden(2))
        check('锁定 SQL 含 ROWID',
              any('ROWID' in sql.upper() for sql in fake.queries), str(fake.queries[-1:]))
        check('状态提示已锁定', '已锁定' in tab.state_label.text(), tab.state_label.text())

        # 改一个单元格
        tab.result_model.item(0, 1).setText('改过的值')
        check('改动被记录', (0, 1) in tab._pending_edits, str(tab._pending_edits))
        check('事务标脏', tab.dirty)
        check('提交按钮可用', tab.commit_btn.isEnabled())
        check('回滚按钮可用', tab.rollback_btn.isEnabled())
        check('事务按钮使用高亮样式对象名',
              tab.commit_btn.objectName() == 'commitBtn'
              and tab.rollback_btn.objectName() == 'rollbackBtn',
              f'{tab.commit_btn.objectName()}/{tab.rollback_btn.objectName()}')
        check('有未提交改动时不能退出修改', not tab.edit_btn.isEnabled())

        # 改回原值应当自动撤销待提交记录
        tab.result_model.item(0, 1).setText('A')
        check('改回原值自动撤销',
              (0, 1) not in tab._pending_edits and not tab.dirty)
        tab.result_model.item(0, 1).setText('改过的值')
        check('再次修改重新记录', (0, 1) in tab._pending_edits)

        tab.commit_transaction()
        settle(700)
        updates = [sql for sql, _params in fake.executed if sql.upper().startswith('UPDATE')]
        check('提交时生成 UPDATE', len(updates) == 1, str(fake.executed))
        check('UPDATE 按 ROWID 定位', updates and 'ROWID' in updates[0].upper(), str(updates))
        check('提交调用了 commit', fake.committed >= 1, str(fake.committed))
        check('提交后退出编辑', not tab._edit_mode)
        check('提交后清空待改', not tab._pending_edits)
        check('提交后事务按钮恢复禁用',
              not tab.commit_btn.isEnabled() and not tab.rollback_btn.isEnabled())

        # 再解锁改一处并回滚
        tab.toggle_edit_mode()
        settle(700)
        tab.result_model.item(1, 1).setText('要回滚的值')
        rolled_before = fake.rolled
        tab.rollback_transaction()
        settle(700)
        check('回滚调用了 rollback', fake.rolled > rolled_before, str(fake.rolled))
        check('回滚后清空待改', not tab._pending_edits)
        check('回滚后退出编辑', not tab._edit_mode)

        # 多表查询: 按钮置灰
        tab.editor.setPlainText('select * from EMP e join DEPT d on e.id = d.id')
        tab.run_sql(False)
        settle(700)
        check('多表查询禁用「修改数据」', not tab.edit_btn.isEnabled())
        tab.close()
        tab.cleanup()


def test_no_primary_key():
    """非 Oracle 且无主键: 按整行定位仍然允许编辑"""
    print('\n[5] 无主键表')
    import ui.query_tab as qt

    fake = FakeClient('mysql', primary_keys=[])
    with patch.object(qt, 'create_client', lambda info: fake), \
            patch.object(qt, 'success', lambda *a, **k: None), \
            patch.object(qt, 'show_error', lambda *a, **k: None), \
            patch.object(qt, 'warning', lambda *a, **k: None):
        conn_info = {'db_type': 'mysql', 'host': '127.0.0.1',
                     'username': 'root', 'password': 'x', 'database': 'demo'}
        tab = qt.QueryTab('c2', conn_info, 'demo', 'local')
        tab.show()
        settle(400)
        tab.editor.setPlainText('select * from t_no_pk')
        tab.run_sql(False)
        settle(700)

        check('无主键时仍可解锁', tab.edit_btn.isEnabled())
        check('标记整行定位',
              tab._edit_plan is not None and tab._edit_plan.get('use_all_columns'))

        tab.toggle_edit_mode()
        settle(700)
        check('无主键可进入编辑', tab._edit_mode)
        check('状态提示无主键', '无主键' in tab.state_label.text(), tab.state_label.text())

        tab.result_model.item(0, 1).setText('新值')
        tab.commit_transaction()
        settle(700)
        updates = [sql for sql, _p in fake.executed if sql.upper().startswith('UPDATE')]
        check('无主键生成 UPDATE', len(updates) == 1, str(fake.executed))
        check('按整行 NULL 安全匹配', updates and '<=>' in updates[0], str(updates))
        tab.close()
        tab.cleanup()


def test_shortcuts_and_style():
    """查询窗口快捷键与 SQL 编辑器样式"""
    print('\n[6] 快捷键与编辑器样式')
    import ui.query_tab as qt
    from PyQt5.QtWidgets import QShortcut
    from ui.sql_editor import SqlEditor
    from ui.styles import GLOBAL_QSS, get_global_qss

    fake = FakeClient('oracle')
    with patch.object(qt, 'create_client', lambda info: fake), \
            patch.object(qt, 'show_error', lambda *a, **k: None), \
            patch.object(qt, 'warning', lambda *a, **k: None):
        conn_info = {'db_type': 'oracle', 'host': '127.0.0.1',
                     'username': 'scott', 'password': 'x', 'sid': 'ORCL'}
        tab = qt.QueryTab('c2', conn_info, 'SCOTT', 'local')
        settle(200)

        keys = sorted(shortcut.key().toString()
                      for shortcut in tab.findChildren(QShortcut))
        check('F5 执行全部快捷键存在', 'F5' in keys, str(keys))
        check('F6 执行选中快捷键存在', 'F6' in keys, str(keys))
        check('Ctrl+Enter 执行选中快捷键保留',
              'Ctrl+Enter' in keys or 'Ctrl+Return' in keys, str(keys))
        check('执行选中按钮显示 F6',
              'F6' in tab.run_selection_btn.text(), tab.run_selection_btn.text())
        check('编辑器对象名为 sqlEditor',
              tab.editor.objectName() == 'sqlEditor', tab.editor.objectName())
        tab.close()

    qss = get_global_qss()
    check('全局样式含 SQL 编辑器等宽规则',
          'QPlainTextEdit#sqlEditor' in qss, '未找到 #sqlEditor 规则')
    check('等宽字体候选包含 Consolas', 'Consolas' in qss)
    check('SQL 编辑器字号大于界面默认字号',
          'font-size: 14px' in GLOBAL_QSS)

    editor = SqlEditor()
    check('编辑器默认带 sqlEditor 对象名',
          editor.objectName() == 'sqlEditor', editor.objectName())


def test_completion_and_buttons():
    """补全弹框位于输入文字下方, 提交/回滚按钮启用时醒目高亮"""
    print('\n[7] 补全弹框定位与事务按钮高亮')
    from PyQt5.QtGui import QColor
    from PyQt5.QtWidgets import QPushButton
    from ui.sql_editor import SqlEditor
    from ui.styles import get_global_qss

    qss = get_global_qss()
    check('提交按钮启用样式为绿色高亮',
          'QPushButton#commitBtn {' in qss and 'background-color: #16a34a' in qss)
    check('提交按钮禁用样式恢复灰色',
          'QPushButton#commitBtn:disabled' in qss and 'background-color: #f3f4f6' in qss)
    check('回滚按钮启用样式为红色高亮',
          'QPushButton#rollbackBtn {' in qss and 'background-color: #dc2626' in qss)
    check('回滚按钮禁用样式恢复灰色',
          'QPushButton#rollbackBtn:disabled' in qss)

    # 实际渲染取样: 启用时按钮底色为绿/红, 禁用时为灰色
    app.setStyleSheet(qss)
    commit_btn = QPushButton('提交')
    commit_btn.setObjectName('commitBtn')
    commit_btn.resize(80, 30)
    commit_btn.show()
    rollback_btn = QPushButton('回滚')
    rollback_btn.setObjectName('rollbackBtn')
    rollback_btn.resize(80, 30)
    rollback_btn.show()
    settle(150)
    check('提交按钮启用时呈绿色',
          commit_btn.grab().toImage().pixelColor(8, 15) == QColor('#16a34a'),
          commit_btn.grab().toImage().pixelColor(8, 15).name())
    check('回滚按钮启用时呈红色',
          rollback_btn.grab().toImage().pixelColor(8, 15) == QColor('#dc2626'),
          rollback_btn.grab().toImage().pixelColor(8, 15).name())
    commit_btn.setEnabled(False)
    rollback_btn.setEnabled(False)
    settle(150)
    check('提交按钮禁用时呈灰色',
          commit_btn.grab().toImage().pixelColor(8, 15) == QColor('#f3f4f6'),
          commit_btn.grab().toImage().pixelColor(8, 15).name())
    check('回滚按钮禁用时呈灰色',
          rollback_btn.grab().toImage().pixelColor(8, 15) == QColor('#f3f4f6'),
          rollback_btn.grab().toImage().pixelColor(8, 15).name())
    commit_btn.close()
    rollback_btn.close()

    # 补全弹框应出现在输入文字下方, 而不是盖住当前行文字
    editor = SqlEditor()
    editor.resize(600, 300)
    editor.show()
    editor.setFocus()
    settle(150)
    editor.setPlainText('SELECT * FROM EMP')
    cursor = editor.textCursor()
    cursor.movePosition(cursor.End)
    editor.setTextCursor(cursor)
    QTest.keyClicks(editor, ' S')
    settle(150)
    popup = editor.completer.popup()
    check('输入后弹出补全列表', popup.isVisible())
    if popup.isVisible():
        text_bottom = editor.viewport().mapToGlobal(editor.cursorRect().bottomLeft()).y()
        popup_top = popup.frameGeometry().top()
        check('补全弹框位于输入文字下方', popup_top > text_bottom,
              f'popup_top={popup_top}, text_bottom={text_bottom}')
    QTest.keyClick(editor, Qt.Key_Escape)
    settle(100)
    check('Esc 可关闭补全弹框', not popup.isVisible())
    QTest.keyClicks(editor, 'EL')
    settle(150)
    QTest.keyClick(editor, Qt.Key_Return)
    settle(100)
    check('回车可插入补全候选',
          editor.toPlainText().endswith(' SELECT'), editor.toPlainText())
    check('插入候选后关闭补全弹框', not popup.isVisible())
    editor.close()


def main():
    """执行全部用例

    返回:
        int: 进程退出码（0 表示全部通过）
    """
    print('=' * 60)
    print('查询结果解锁编辑回归测试')
    print('=' * 60)

    test_parse()
    test_locked_query()
    test_keys_and_update()
    test_oracle_case()
    test_no_pk_all_columns()
    test_query_tab_flow()
    test_no_primary_key()
    test_shortcuts_and_style()
    test_completion_and_buttons()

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
