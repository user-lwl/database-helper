# -*- coding: utf-8 -*-
"""设计表双页签(主键勾选/索引管理) 与 Oracle 密码过期修改 回归测试

覆盖:
    1. 密码过期错误识别与 Oracle 连接 newpassword / new_password 参数传递
    2. PasswordExpiredDialog 输入校验(空/不一致/一致)
    3. ConnectionDialog 测试连接遇 ORA-28001 时修改密码并回填密码框
    4. MainWindow 连接遇 ORA-28001 时修改密码、保存新密码并完成连接(含取消)
    5. 设计表对话框双页签: 主键勾选联动、字段收集、删除主键字段限制
    6. 索引校验与增删改差异
    7. 设计表保存: alter_table(primary_key/add_indexes/drop_indexes)
    8. 新建表 create_table(indexes)
    9. 设计表对话框以主窗口为父对象并居中显示
   10. 三库索引读取 SQL 与结果归并
   11. 三库主键/索引 DDL 生成

运行: python tests/_test_structure_index_pk.py
作者: user-lwl
时间: 2026-12-24 11:10
"""

import os
import sys
import types
from unittest.mock import patch

# 无界面环境跑 GUI: 必须在导入 PyQt5 之前设置
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QApplication, QDialog, QPushButton, QWidget)
from PyQt5.QtTest import QTest

import core.db_client as db
import ui.connection_dialog as cd
import ui.main_window as mw
import ui.table_structure_dialog as tsd
from ui.table_tab import TableTab

app = QApplication.instance() or QApplication(sys.argv)

RESULTS = []


def check(name, cond, detail=''):
    """记录单条断言结果

    参数:
        name: 断言名称
        cond: 断言结果
        detail: 失败时的补充信息

    作者: user-lwl
    时间: 2026-12-24 11:10
    """
    ok = bool(cond)
    RESULTS.append((name, ok))
    print(('  [OK]   ' if ok else '  [FAIL] ') + name
          + ('' if ok or not detail else f' -> {detail}'))


def wait(ms=400):
    """等待后台任务与事件循环收敛

    参数:
        ms: 等待毫秒数
    """
    QTest.qWait(ms)


# ==================== 通用替身 ====================
class FakeCursor:
    """记录执行 SQL 的游标替身"""

    def __init__(self, statements):
        self._statements = statements

    def execute(self, sql, params=None):
        self._statements.append(sql)

    def close(self):
        pass


class FakeConnection:
    """记录提交/回滚和 SQL 的连接替身"""

    def __init__(self):
        self.statements = []
        self.committed = 0
        self.rolled_back = 0

    def cursor(self):
        return FakeCursor(self.statements)

    def commit(self):
        self.committed += 1

    def rollback(self):
        self.rolled_back += 1

    def close(self):
        pass


def attach_fake_connection(client):
    """给客户端挂上假连接并返回连接对象

    参数:
        client: 数据库客户端实例

    返回:
        FakeConnection: 假连接
    """
    conn = FakeConnection()
    client.connection = conn
    return conn


class FakeDatabaseError(Exception):
    """模拟 Oracle 驱动异常"""


def make_fake_driver(calls, fail_with=None, module_name='oracledb'):
    """构造假的 oracledb / cx_Oracle 模块

    参数:
        calls: 记录 connect 关键字参数的列表
        fail_with: 若提供则 connect 抛出该错误文本
        module_name: 驱动模块名（oracledb / cx_Oracle）

    返回:
        types.ModuleType: 假驱动模块
    """
    mod = types.ModuleType('oracledb')
    mod.__name__ = module_name
    mod.DatabaseError = FakeDatabaseError

    def makedsn(host, port, sid=None):
        return f'(DESCRIPTION=(ADDRESS={host}:{port})(CONNECT_DATA={sid}))'

    def connect(**kwargs):
        calls.append(kwargs)
        if fail_with:
            raise FakeDatabaseError(fail_with)
        return FakeConnection()

    mod.makedsn = makedsn
    mod.connect = connect
    return mod


def make_oracle_info():
    """构造 Oracle 连接信息

    返回:
        dict: 连接信息
    """
    return {'host': '127.0.0.1', 'port': 1521, 'sid': 'ORCL',
            'username': 'scott', 'password': 'oldpwd'}


# ==================== 1. 密码过期识别与连接参数 ====================
def test_password_expired_helpers():
    """ORA-28001 识别与 OracleClient.connect 修改密码参数"""
    print('\n[1] 密码过期识别与 Oracle 连接参数')
    check('识别 ORA-28001', db.is_password_expired_error('ORA-28001: the password has expired'))
    check('识别小写 ora-28001', db.is_password_expired_error('ora-28001'))
    check('识别 password has expired', db.is_password_expired_error('Password has expired'))
    check('不误判账号密码错误',
          not db.is_password_expired_error('ORA-01017: invalid username/password'))
    check('空消息不误判', not db.is_password_expired_error(None)
          and not db.is_password_expired_error(''))

    client = db.OracleClient(make_oracle_info())
    calls = []
    fake_driver = make_fake_driver(calls, module_name='oracledb')
    with patch.dict(sys.modules, {'oracledb': fake_driver}):
        ok, msg = client.connect(new_password='NewPwd123')
    check('oracledb 使用 newpassword 参数',
          ok and calls and calls[0].get('newpassword') == 'NewPwd123'
          and 'new_password' not in calls[0], f'{ok}, {calls}')
    check('旧密码仍在 password 参数中',
          calls and calls[0].get('password') == 'oldpwd', f'{calls}')

    # cx_Oracle 使用 new_password 参数
    client = db.OracleClient(make_oracle_info())
    calls = []
    cx_driver = make_fake_driver(calls, module_name='cx_Oracle')
    with patch.dict(sys.modules, {'oracledb': None, 'cx_Oracle': cx_driver}):
        ok, msg = client.connect(new_password='NewPwd123')
    check('cx_Oracle 使用 new_password 参数',
          ok and calls and calls[0].get('new_password') == 'NewPwd123'
          and 'newpassword' not in calls[0], f'{ok}, {calls}')

    # 普通连接不携带任何新密码参数
    client = db.OracleClient(make_oracle_info())
    calls = []
    fake_driver = make_fake_driver(calls, module_name='oracledb')
    with patch.dict(sys.modules, {'oracledb': fake_driver}):
        ok, msg = client.connect()
    check('普通连接不带新密码参数',
          ok and calls and 'newpassword' not in calls[0]
          and 'new_password' not in calls[0], f'{ok}, {calls}')

    # 仍失败时返回密码过期错误信息, 供上层识别并提示修改密码
    client = db.OracleClient(make_oracle_info())
    calls = []
    fake_driver = make_fake_driver(
        calls, fail_with='ORA-28001: the password has expired')
    with patch.dict(sys.modules, {'oracledb': fake_driver}):
        ok, msg = client.connect(new_password='NewPwd123')
    check('密码策略不满足时返回失败及错误信息',
          not ok and db.is_password_expired_error(msg), f'{ok}, {msg}')


# ==================== 2. PasswordExpiredDialog 校验 ====================
def test_password_expired_dialog():
    """修改过期密码对话框输入校验"""
    print('\n[2] PasswordExpiredDialog 输入校验')
    warnings = []
    with patch.object(cd, 'warning', lambda *a, **k: warnings.append(a)):
        dlg = cd.PasswordExpiredDialog(None, 'scott', '127.0.0.1')
        check('对话框标题为登录密码已过期', '登录密码已过期' in dlg.windowTitle(),
              dlg.windowTitle())

        dlg.new_pwd_edit.setText('')
        dlg.confirm_pwd_edit.setText('')
        dlg._on_accept()
        check('空密码被拦截', warnings and dlg.new_password == ''
              and dlg.result() != dlg.Accepted, f'{warnings}, {dlg.new_password}')

        warnings.clear()
        dlg.new_pwd_edit.setText('Abc12345')
        dlg.confirm_pwd_edit.setText('Abc12399')
        dlg._on_accept()
        check('两次不一致被拦截', warnings and dlg.new_password == ''
              and dlg.result() != dlg.Accepted, f'{warnings}, {dlg.new_password}')

        warnings.clear()
        dlg.new_pwd_edit.setText('Abc12345')
        dlg.confirm_pwd_edit.setText('Abc12345')
        dlg._on_accept()
        check('两次一致时接受并保存新密码',
              not warnings and dlg.new_password == 'Abc12345'
              and dlg.result() == dlg.Accepted, f'{warnings}, {dlg.new_password}')
        dlg.close()


# ==================== 3. 连接对话框测试连接遇密码过期 ====================
class DummyPasswordDialog:
    """替身密码过期对话框: 按设定返回接受或取消"""

    Accepted = QDialog.Accepted
    Rejected = QDialog.Rejected
    password = 'NewPwd123'
    result_value = QDialog.Accepted

    def __init__(self, parent=None, username='', host=''):
        self.username = username
        self.host = host
        self.new_password = ''

    def exec_(self):
        if self.result_value == self.Accepted:
            self.new_password = self.password
        else:
            self.new_password = ''
        return self.result_value


class ConnectionTestClient:
    """连接对话框测试用假客户端"""

    def __init__(self, info, test_calls, connect_calls, close_calls):
        self.conn_info = info
        self._test_calls = test_calls
        self._connect_calls = connect_calls
        self._close_calls = close_calls

    def test_connection(self, info):
        self._test_calls.append(dict(info))
        return False, 'ORA-28001: the password has expired'

    def connect(self, new_password=None):
        self._connect_calls.append(new_password)
        if new_password == DummyPasswordDialog.password:
            return True, '连接成功'
        return False, 'ORA-01017: invalid username/password'

    def close(self):
        self._close_calls.append(True)


def make_expired_connection_dialog():
    """构造填写好 Oracle 连接参数的连接对话框

    返回:
        cd.ConnectionDialog: 对话框实例
    """
    dlg = cd.ConnectionDialog(None)
    idx = dlg.type_combo.findData(db.DB_ORACLE)
    if idx >= 0:
        dlg.type_combo.setCurrentIndex(idx)
    dlg.host_edit.setText('127.0.0.1')
    dlg.port_spin.setValue(1521)
    dlg.sid_edit.setText('ORCL')
    dlg.username_edit.setText('scott')
    dlg.password_edit.setText('oldpwd')
    return dlg


def test_connection_dialog_expired():
    """测试连接遇到 ORA-28001 时修改密码并回填密码框"""
    print('\n[3] 连接对话框测试连接遇密码过期')
    test_calls, connect_calls, close_calls = [], [], []
    modal_calls, infos_info, errors = [], [], []
    state = {'cancel': False}

    class TrackingDialog(DummyPasswordDialog):
        def __init__(self, parent=None, username='', host=''):
            if state['cancel']:
                self.result_value = QDialog.Rejected
            else:
                self.result_value = QDialog.Accepted
            super().__init__(parent, username, host)
            modal_calls.append((username, host))

    def fake_factory(info):
        return ConnectionTestClient(info, test_calls, connect_calls, close_calls)

    with patch.object(cd, 'create_client', fake_factory), \
            patch.object(cd, 'PasswordExpiredDialog', TrackingDialog), \
            patch.object(cd, 'info', lambda *a, **k: infos_info.append(a)), \
            patch.object(cd, 'show_error', lambda *a, **k: errors.append(a)), \
            patch.object(cd, 'warning', lambda *a, **k: None):
        dlg = make_expired_connection_dialog()
        dlg.test_connection()
        wait(600)

        check('确认修改时弹出密码过期对话框',
              modal_calls == [('scott', '127.0.0.1')], f'{modal_calls}')
        check('修改密码以 new_password 重新连接',
              connect_calls == ['NewPwd123'], f'{connect_calls}')
        check('修改成功后回填密码框',
              dlg.password_edit.text() == 'NewPwd123', dlg.password_edit.text())
        check('修改成功后提示测试成功',
              any('测试成功' in ''.join(str(x) for x in args) for args in infos_info),
              f'{infos_info}')
        check('修改成功后关闭临时连接', bool(close_calls), f'{close_calls}')
        check('未弹出测试失败', not errors, f'{errors}')
        check('按钮恢复可用与文案',
              dlg.buttons['测试连接'].isEnabled()
              and dlg.buttons['测试连接'].text() == '测试连接',
              dlg.buttons['测试连接'].text())
        dlg.close()

        # 取消修改: 不发起修改密码连接, 密码框保持不变
        state['cancel'] = True
        connect_calls.clear()
        close_calls.clear()
        modal_calls.clear()
        infos_info.clear()
        errors.clear()
        dlg2 = make_expired_connection_dialog()
        dlg2.test_connection()
        wait(600)
        check('取消时弹出密码过期对话框', bool(modal_calls), f'{modal_calls}')
        check('取消时不发起修改密码连接', not connect_calls, f'{connect_calls}')
        check('取消时密码框保持旧密码',
              dlg2.password_edit.text() == 'oldpwd', dlg2.password_edit.text())
        check('取消时不提示测试成功', not infos_info, f'{infos_info}')
        check('取消时不弹错误', not errors, f'{errors}')
        dlg2.close()


# ==================== 4. 主窗口连接遇密码过期 ====================
class ExpiredConnectClient:
    """主窗口连接用假客户端: 首次连接提示密码过期, 修改后成功"""

    def __init__(self, info, created):
        self.conn_info = info
        self.created = created
        self.connect_calls = []

    def connect(self, new_password=None):
        self.connect_calls.append(new_password)
        if new_password is None:
            return False, 'ORA-28001: the password has expired'
        return True, '连接成功'

    def close(self):
        pass

    def list_schemas(self):
        return []


def test_main_window_expired_password():
    """主窗口连接遇 ORA-28001: 引导修改密码、保存新密码并完成连接"""
    print('\n[4] 主窗口连接遇密码过期')
    window = mw.MainWindow()
    conn = {
        'id': 'pw-test', 'name': 'pw@127.0.0.1', 'db_type': db.DB_ORACLE,
        'host': '127.0.0.1', 'port': 1521, 'sid': 'ORCL',
        'username': 'scott', 'password': 'oldpwd',
    }
    cancel_conn = dict(conn, id='pw-cancel', name='cancel@127.0.0.1')
    created, saved, errors = [], [], []
    modal_calls = []
    state = {'cancel': False}

    def fake_factory(info):
        client = ExpiredConnectClient(dict(info), created)
        created.append(client)
        return client

    class TrackingDialog(DummyPasswordDialog):
        def __init__(self, parent=None, username='', host=''):
            if state['cancel']:
                self.result_value = QDialog.Rejected
            else:
                self.result_value = QDialog.Accepted
            super().__init__(parent, username, host)
            modal_calls.append((username, host))

    def fake_save(info):
        saved.append(dict(info))
        return dict(info)

    original_save = window.config_manager.save_connection
    window.config_manager.save_connection = fake_save
    window.connections[conn['id']] = dict(conn)
    window.connections[cancel_conn['id']] = dict(cancel_conn)
    try:
        with patch.object(mw, 'create_client', fake_factory), \
                patch.object(mw, 'PasswordExpiredDialog', TrackingDialog), \
                patch.object(mw, 'show_error', lambda *a, **k: errors.append(a)), \
                patch.object(mw, 'info', lambda *a, **k: None), \
                patch.object(mw, 'success', lambda *a, **k: None), \
                patch.object(mw, 'warning', lambda *a, **k: None):
            window.connect_connection(conn['id'])
            wait(700)

            check('密码过期时弹出修改密码对话框',
                  modal_calls == [('scott', '127.0.0.1')], f'{modal_calls}')
            check('修改密码后使用 new_password 重连',
                  any(c.connect_calls == ['NewPwd123'] for c in created),
                  f'{[c.connect_calls for c in created]}')
            check('新密码写回内存连接',
                  window.connections.get(conn['id'], {}).get('password') == 'NewPwd123',
                  window.connections.get(conn['id']))
            check('新密码保存到连接配置',
                  saved and saved[-1].get('id') == conn['id']
                  and saved[-1].get('password') == 'NewPwd123', f'{saved}')
            check('连接成功登记客户端', conn['id'] in window.clients,
                  f'{list(window.clients)}')
            check('客户端连接信息同步新密码',
                  window.clients.get(conn['id']) is not None
                  and window.clients[conn['id']].conn_info.get('password') == 'NewPwd123',
                  f'{getattr(window.clients.get(conn["id"]), "conn_info", None)}')
            check('日志记录密码已修改并保存',
                  '登录密码已修改并保存' in window.message_text.toPlainText())
            check('修改后连接未报错', not errors, f'{errors}')

            # 取消场景: 不连接、不保存密码
            state['cancel'] = True
            modal_calls.clear()
            saved.clear()
            created.clear()
            errors.clear()
            window.connect_connection(cancel_conn['id'])
            wait(700)
            check('取消修改时弹出对话框', bool(modal_calls), f'{modal_calls}')
            check('取消修改时不保存密码', not saved, f'{saved}')
            check('取消修改时保持未连接',
                  cancel_conn['id'] not in window.clients,
                  f'{list(window.clients)}')
            check('取消修改时状态栏显示未连接',
                  '未连接' in window.status_bar.currentMessage(),
                  window.status_bar.currentMessage())
            check('取消修改时未发起重连',
                  all(c.connect_calls == [None] for c in created),
                  f'{[c.connect_calls for c in created]}')

        # 清理注入数据
        window.connections.pop(conn['id'], None)
        window.connections.pop(cancel_conn['id'], None)
        client = window.clients.pop(conn['id'], None)
        if client:
            client.close()
    finally:
        window.config_manager.save_connection = original_save
        try:
            window.scheduler.shutdown()
        except Exception:
            pass
        window.close()
        app.processEvents()


# ==================== 5. 设计表对话框: 双页签/主键/索引 ====================
class StructureClient:
    """设计表测试用假数据库客户端"""

    def __init__(self):
        self.columns = [
            {'name': 'ID', 'type': 'N', 'length': 10, 'decimal': 0,
             'nullable': False, 'is_pk': True},
            {'name': 'NAME', 'type': 'C', 'length': 50, 'decimal': 0,
             'nullable': True, 'is_pk': False},
            {'name': 'CODE', 'type': 'C', 'length': 20, 'decimal': 0,
             'nullable': True, 'is_pk': False},
        ]
        self.indexes = [
            {'name': 'IDX_NAME', 'columns': ['NAME'], 'unique': False},
        ]
        self.altered = []
        self.created = []
        self.get_indexes_error = None

    def get_table_structure(self, schema, table):
        return [dict(col) for col in self.columns]

    def get_indexes(self, schema, table):
        if self.get_indexes_error:
            raise self.get_indexes_error
        return [dict(idx, columns=list(idx['columns'])) for idx in self.indexes]

    def alter_table(self, schema, table, **kwargs):
        self.altered.append((schema, table, kwargs))
        return True, '已执行结构变更语句'

    def create_table(self, schema, table, columns, indexes=None):
        self.created.append((schema, table, columns, indexes))
        return True, '表创建成功'


class DialogPatches:
    """设计表测试期间屏蔽弹窗并记录消息"""

    def __init__(self):
        self.confirm_result = True
        self.infos = []
        self.warnings = []
        self.errors = []
        self.successes = []
        self.confirms = []

    def __enter__(self):
        def fake_confirm(*args, **kwargs):
            self.confirms.append(args)
            return self.confirm_result

        self._patches = [
            patch.object(tsd, 'confirm', fake_confirm),
            patch.object(tsd, 'info', lambda *a, **k: self.infos.append(a)),
            patch.object(tsd, 'warning', lambda *a, **k: self.warnings.append(a)),
            patch.object(tsd, 'show_error', lambda *a, **k: self.errors.append(a)),
            patch.object(tsd, 'success', lambda *a, **k: self.successes.append(a)),
        ]
        for p in self._patches:
            p.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        for p in self._patches:
            p.stop()
        return False


def make_structure_dialog(client=None):
    """构造已有表的设计表对话框

    参数:
        client: 假客户端; 不传则新建

    返回:
        tuple: (TableStructureDialog, StructureClient)
    """
    client = client or StructureClient()
    dlg = tsd.TableStructureDialog(client, 'SCOTT', 'T_DEMO')
    return dlg, client


def get_index_fields(dlg, row):
    """读取索引行字段输入框文本

    参数:
        dlg: 设计表对话框
        row: 行号

    返回:
        str: 字段文本
    """
    return dlg._index_fields_edit(row).text()


def set_index_fields(dlg, row, text):
    """设置索引行字段输入框文本（模拟勾选结果回填）

    参数:
        dlg: 设计表对话框
        row: 行号
        text: 字段文本
    """
    dlg._index_fields_edit(row).setText(text)


def test_structure_tabs_and_pk():
    """设计表双页签与主键勾选联动"""
    print('\n[5] 设计表双页签与主键联动')
    with DialogPatches() as dp:
        dlg, client = make_structure_dialog()
        check('设计表包含两个页签', dlg.tabs.count() == 2, f'{dlg.tabs.count()}')
        check('页签名称为字段/索引',
              dlg.tabs.tabText(0) == '字段' and dlg.tabs.tabText(1) == '索引',
              f'{dlg.tabs.tabText(0)}, {dlg.tabs.tabText(1)}')

        headers = [dlg.field_table.horizontalHeaderItem(i).text()
                   for i in range(dlg.field_table.columnCount())]
        check('字段页包含主键勾选列', headers[-1] == '主键'
              and '允许空' in headers, f'{headers}')
        index_headers = [dlg.index_table.horizontalHeaderItem(i).text()
                         for i in range(dlg.index_table.columnCount())]
        check('索引页列头正确',
              index_headers == ['索引名', '字段（逗号分隔）', '唯一'],
              f'{index_headers}')

        check('字段行已加载', dlg.field_table.rowCount() == 3,
              f'{dlg.field_table.rowCount()}')
        check('已有索引已加载', dlg.index_table.rowCount() == 1
              and dlg.index_table.item(0, 0).text() == 'IDX_NAME'
              and get_index_fields(dlg, 0) == 'NAME',
              f'{dlg.index_table.rowCount()}')

        # 主键行: 主键勾选, 允许空未勾选且禁用
        pk0 = dlg.field_table.cellWidget(0, 5)
        null0 = dlg.field_table.cellWidget(0, 4)
        check('原主键字段主键已勾选', pk0.isChecked())
        check('主键字段允许空未勾选且禁用',
              not null0.isChecked() and not null0.isEnabled())

        # 非主键行: 勾选主键后自动取消允许空并禁用; 取消勾选后恢复可用
        pk1 = dlg.field_table.cellWidget(1, 5)
        null1 = dlg.field_table.cellWidget(1, 4)
        check('非主键字段允许空初始可用且勾选',
              null1.isChecked() and null1.isEnabled())
        pk1.setChecked(True)
        check('勾选主键后允许空自动取消并禁用',
              not null1.isChecked() and not null1.isEnabled())
        pk1.setChecked(False)
        check('取消主键后允许空恢复可用',
              null1.isEnabled() and not null1.isChecked())

        # 字段收集包含 is_pk 且主键不能为空
        fields = dlg._collect_fields()
        check('字段收集主键标记',
              fields[0]['is_pk'] and not fields[0]['nullable']
              and not fields[1]['is_pk'], f'{fields}')

        # 删除主键字段被阻止
        dlg.field_table.selectRow(0)
        dlg.remove_field()
        check('主键字段不能直接删除', dlg.field_table.rowCount() == 3
              and any('不能删除主键字段' in str(a) for a in dp.warnings),
              f'{dlg.field_table.rowCount()}, {dp.warnings}')

        # 取消主键后可删除
        pk0.setChecked(False)
        dlg.field_table.selectRow(0)
        dlg.remove_field()
        check('取消主键后可删除字段', dlg.field_table.rowCount() == 2,
              f'{dlg.field_table.rowCount()}')
        dlg.close()


def test_index_field_selector():
    """索引字段勾选对话框与字段框点击回填"""
    print('\n[6.1] 索引字段勾选对话框')
    with DialogPatches() as dp:
        dlg, client = make_structure_dialog()
        edit0 = dlg._index_fields_edit(0)
        check('索引字段为只读输入框', edit0 is not None and edit0.isReadOnly())

        container = dlg.index_table.cellWidget(0, 1)
        check('索引字段后不再有额外选择按钮',
              not container.findChildren(QPushButton),
              f'{container.findChildren(QPushButton)}')

        fields = dlg._collect_fields()
        sel = tsd.IndexFieldDialog(fields, ['NAME'], None)
        states = [(name, box.isChecked()) for name, box in sel._boxes]
        check('勾选对话框按当前索引字段回显',
              states == [('ID', False), ('NAME', True), ('CODE', False)],
              f'{states}')
        check('勾选对话框展示字段名与类型',
              sel._boxes[0][1].text().startswith('ID')
              and 'N(10)' in sel._boxes[0][1].text()
              and 'C(50)' in sel._boxes[1][1].text(),
              sel._boxes[0][1].text())

        # 空选拦截
        for _name, box in sel._boxes:
            box.setChecked(False)
        dp.warnings.clear()
        sel._on_accept()
        check('未勾选字段时被拦截', bool(dp.warnings)
              and sel.selected_columns == [] and sel.result() != sel.Accepted,
              f'{dp.warnings}, {sel.selected_columns}')

        # 勾选多字段按字段顺序返回
        sel._boxes[2][1].setChecked(True)
        sel._boxes[0][1].setChecked(True)
        sel._boxes[1][1].setChecked(True)
        sel._on_accept()
        check('确认后按字段顺序返回勾选字段',
              sel.selected_columns == ['ID', 'NAME', 'CODE']
              and sel.result() == sel.Accepted, f'{sel.selected_columns}')
        sel.close()

        modal_selected = []

        class FakeIndexFieldDialog:
            """替身字段勾选对话框: 记录传入的已选字段并返回固定结果"""

            Accepted = QDialog.Accepted

            def __init__(self, fields, selected=None, parent=None):
                modal_selected.append(list(selected or []))
                self.selected_columns = ['NAME', 'CODE']

            def exec_(self):
                return self.Accepted

        # 点击字段输入框打开勾选对话框并回填
        original = tsd.IndexFieldDialog
        tsd.IndexFieldDialog = FakeIndexFieldDialog
        try:
            dlg.show()
            wait(100)
            QTest.mouseClick(edit0, Qt.LeftButton)
            wait(50)
        finally:
            tsd.IndexFieldDialog = original
        check('点击字段框打开对话框并带入已选字段',
              modal_selected == [['NAME']], f'{modal_selected}')
        check('确认后自动回填索引字段框',
              get_index_fields(dlg, 0) == 'NAME, CODE', get_index_fields(dlg, 0))

        # 取消时不回填
        class CancelIndexFieldDialog(FakeIndexFieldDialog):
            """替身字段勾选对话框: 始终返回取消"""

            def exec_(self):
                return QDialog.Rejected

        modal_selected.clear()
        tsd.IndexFieldDialog = CancelIndexFieldDialog
        try:
            QTest.mouseClick(edit0, Qt.LeftButton)
            wait(50)
        finally:
            tsd.IndexFieldDialog = original
        check('取消时带入当前已选字段',
              modal_selected == [['NAME', 'CODE']], f'{modal_selected}')
        check('取消勾选不回填', get_index_fields(dlg, 0) == 'NAME, CODE',
              get_index_fields(dlg, 0))
        dlg.close()


def test_index_validation_and_diff():
    """索引校验与增删改差异"""
    print('\n[6] 索引校验与增删改差异')
    with DialogPatches() as dp:
        dlg, client = make_structure_dialog()
        fields = dlg._collect_fields()

        rows = dlg._collect_indexes(fields)
        check('合法索引解析正确', rows == [{
            'name': 'IDX_NAME', 'columns': ['NAME'], 'unique': False,
            'origin': 'IDX_NAME'}], f'{rows}')

        # 中文逗号兼容
        set_index_fields(dlg, 0, 'NAME，CODE')
        rows = dlg._collect_indexes(fields)
        check('中文逗号分隔字段可解析',
              rows is not None and rows[0]['columns'] == ['NAME', 'CODE'],
              f'{rows}')
        set_index_fields(dlg, 0, 'NAME')

        # 空索引名
        dp.warnings.clear()
        dlg.index_table.item(0, 0).setText('')
        check('空索引名被拦截', dlg._collect_indexes(fields) is None
              and bool(dp.warnings), f'{dp.warnings}')
        dlg.index_table.item(0, 0).setText('IDX_NAME')

        # PRIMARY 索引名
        dp.warnings.clear()
        dlg.index_table.item(0, 0).setText('PRIMARY')
        check('PRIMARY 索引名被拦截', dlg._collect_indexes(fields) is None
              and any('PRIMARY' in str(a) for a in dp.warnings), f'{dp.warnings}')
        dlg.index_table.item(0, 0).setText('IDX_NAME')

        # 字段为空
        dp.warnings.clear()
        set_index_fields(dlg, 0, ' , ')
        check('索引字段为空被拦截', dlg._collect_indexes(fields) is None
              and bool(dp.warnings), f'{dp.warnings}')
        set_index_fields(dlg, 0, 'NAME')

        # 字段不存在
        dp.warnings.clear()
        set_index_fields(dlg, 0, 'NOT_EXIST')
        check('引用不存在字段被拦截', dlg._collect_indexes(fields) is None
              and any('不存在' in str(a) for a in dp.warnings), f'{dp.warnings}')
        set_index_fields(dlg, 0, 'NAME')

        # 字段重复
        dp.warnings.clear()
        set_index_fields(dlg, 0, 'NAME, name')
        check('索引字段重复被拦截', dlg._collect_indexes(fields) is None
              and any('重复' in str(a) for a in dp.warnings), f'{dp.warnings}')
        set_index_fields(dlg, 0, 'NAME')

        # 索引名重复
        dp.warnings.clear()
        dlg.add_index()
        dlg.index_table.item(1, 0).setText('IDX_NAME')
        set_index_fields(dlg, 1, 'CODE')
        check('索引名重复被拦截', dlg._collect_indexes(fields) is None
              and any('索引名重复' in str(a) for a in dp.warnings), f'{dp.warnings}')
        dlg.index_table.removeRow(1)

        # 无变更
        diff = dlg._collect_index_changes(fields)
        check('索引无变更时无增删',
              diff['add'] == [] and diff['drop'] == [], f'{diff}')

        # 修改字段: 删旧建新
        set_index_fields(dlg, 0, 'NAME, CODE')
        diff = dlg._collect_index_changes(fields)
        check('修改索引字段触发删旧建新',
              diff['drop'] == ['IDX_NAME']
              and diff['add'] and diff['add'][0]['columns'] == ['NAME', 'CODE']
              and diff['changed_names'] == ['IDX_NAME'], f'{diff}')

        # 修改唯一性
        dlg.index_table.cellWidget(0, 2).setChecked(True)
        diff = dlg._collect_index_changes(fields)
        check('修改索引唯一性触发删旧建新',
              diff['drop'] == ['IDX_NAME']
              and diff['add'] and diff['add'][0]['unique'] is True, f'{diff}')
        dlg.index_table.cellWidget(0, 2).setChecked(False)

        # 修改索引名
        dlg.index_table.item(0, 0).setText('IDX_NAME_NEW')
        diff = dlg._collect_index_changes(fields)
        check('索引改名触发删旧建新',
              diff['drop'] == ['IDX_NAME']
              and diff['add'] and diff['add'][0]['name'] == 'IDX_NAME_NEW'
              and diff['changed_names'] == ['IDX_NAME_NEW'], f'{diff}')
        dlg.index_table.item(0, 0).setText('IDX_NAME')
        set_index_fields(dlg, 0, 'NAME')

        # 新增索引
        dlg.add_index()
        row = dlg.index_table.rowCount() - 1
        default_name = dlg.index_table.item(row, 0).text()
        check('新索引默认名生成', default_name.startswith('IDX_') and default_name,
              default_name)
        set_index_fields(dlg, row, 'CODE')
        diff = dlg._collect_index_changes(fields)
        check('新增索引纳入 add 与 new_names',
              diff['drop'] == [] and len(diff['add']) == 1
              and diff['add'][0]['name'] == default_name
              and diff['new_names'] == [default_name], f'{diff}')

        # 删除索引
        dlg.index_table.selectRow(0)
        dlg.remove_index()
        check('删除索引行后行数减少', dlg.index_table.rowCount() == 1,
              f'{dlg.index_table.rowCount()}')
        diff = dlg._collect_index_changes(fields)
        check('删除索引纳入 drop 与 removed_names',
              diff['drop'] == ['IDX_NAME']
              and diff['removed_names'] == ['IDX_NAME'], f'{diff}')
        dlg.close()


def test_structure_accept_alter_table():
    """设计表保存时传递主键与索引变更"""
    print('\n[7] 设计表保存 alter_table 参数')
    with DialogPatches() as dp:
        # 联合主键 + 修改索引 + 新增索引
        dlg, client = make_structure_dialog()
        dlg.field_table.cellWidget(1, 5).setChecked(True)
        set_index_fields(dlg, 0, 'NAME, CODE')
        dlg.add_index()
        row = dlg.index_table.rowCount() - 1
        new_idx_name = dlg.index_table.item(row, 0).text()
        set_index_fields(dlg, row, 'CODE')
        dlg._on_accept()

        check('保存调用 alter_table', len(client.altered) == 1, f'{client.altered}')
        if client.altered:
            schema, table, kwargs = client.altered[0]
            check('传递库与表名', schema == 'SCOTT' and table == 'T_DEMO',
                  f'{schema}.{table}')
            check('联合主键变更传递 primary_key',
                  kwargs.get('primary_key') == ['ID', 'NAME'],
                  f'{kwargs.get("primary_key")}')
            check('修改索引传递 drop 旧名/add 新定义',
                  kwargs.get('drop_indexes') == ['IDX_NAME']
                  and len(kwargs.get('add_indexes') or []) == 2
                  and any(i['name'] == new_idx_name for i in kwargs['add_indexes']),
                  f'{kwargs.get("drop_indexes")}, {kwargs.get("add_indexes")}')
        check('确认框展示主键与索引变更',
              any('设置主键' in str(a) and '修改索引' in str(a)
                  and '新增索引' in str(a) for a in dp.confirms),
              f'{dp.confirms}')
        check('保存成功后关闭对话框', dlg.result() == dlg.Accepted, f'{dlg.result()}')
        dlg.close()

        # 没有变更时不调用 alter_table
        dp.infos.clear()
        dlg2, client2 = make_structure_dialog()
        dlg2._on_accept()
        check('无变更不调用 alter_table', not client2.altered, f'{client2.altered}')
        check('无变更提示没有变更',
              any('没有变更' in str(a) for a in dp.infos), f'{dp.infos}')
        dlg2.close()

        # 删除主键: primary_key 传空列表
        dlg3, client3 = make_structure_dialog()
        dlg3.field_table.cellWidget(0, 5).setChecked(False)
        dlg3._on_accept()
        check('删除主键传递空 primary_key',
              len(client3.altered) == 1
              and client3.altered[0][2].get('primary_key') == [],
              f'{client3.altered}')
        dlg3.close()


def test_structure_create_table():
    """新建表时传递主键与索引"""
    print('\n[8] 新建表 create_table 参数')
    with DialogPatches() as dp:
        client = StructureClient()
        dlg = tsd.TableStructureDialog(client, 'SCOTT', None)
        check('新建表默认一个字段', dlg.field_table.rowCount() == 1,
              f'{dlg.field_table.rowCount()}')
        check('新建表标题为新建表', '新建表' in dlg.windowTitle(), dlg.windowTitle())

        dlg.table_name_edit.setText('T_NEW')
        dlg.field_table.cellWidget(0, 5).setChecked(True)
        dlg.add_field()
        dlg.field_table.item(1, 0).setText('CODE')
        combo = dlg.field_table.cellWidget(1, 1)
        idx = combo.findData('C')
        if idx >= 0:
            combo.setCurrentIndex(idx)
        dlg.add_index()
        row = dlg.index_table.rowCount() - 1
        idx_name = dlg.index_table.item(row, 0).text()
        check('新建表索引默认名基于表名',
              idx_name.startswith('IDX_T_NEW'), idx_name)
        set_index_fields(dlg, row, 'CODE')
        dlg.index_table.cellWidget(row, 2).setChecked(True)

        dlg._on_accept()
        check('创建表调用 create_table', len(client.created) == 1,
              f'{client.created}')
        if client.created:
            schema, table, columns, indexes = client.created[0]
            check('创建表传递库名与表名',
                  schema == 'SCOTT' and table == 'T_NEW', f'{schema}.{table}')
            check('创建表字段包含主键标记',
                  len(columns) == 2 and columns[0].get('is_pk') is True
                  and columns[0].get('nullable') is False
                  and columns[1].get('name') == 'CODE', f'{columns}')
            check('创建表传递唯一索引',
                  indexes == [{'name': idx_name, 'columns': ['CODE'],
                               'unique': True}], f'{indexes}')
        check('创建成功后关闭对话框', dlg.result() == dlg.Accepted,
              f'{dlg.result()}')
        check('创建成功提示', bool(dp.successes), f'{dp.successes}')
        dlg.close()


# ==================== 9. 设计表对话框居中 ====================
class FakeTableClient:
    """表标签页测试用假客户端"""

    def list_schemas(self):
        return ['SCOTT']

    def list_tables(self, schema):
        return ['T_DEMO']

    def get_columns(self, schema, table):
        return [{'name': 'ID', 'type': 'NUMBER(10)', 'nullable': False}]

    def get_table_structure(self, schema, table):
        return [{'name': 'ID', 'type': 'N', 'length': 10, 'decimal': 0,
                 'nullable': False, 'is_pk': True}]

    def get_indexes(self, schema, table):
        return []

    def count_rows(self, schema, table):
        return 1

    def fetch_rows(self, schema, table, offset, limit):
        return {
            'columns': [{'name': 'ID', 'type': 'NUMBER(10)', 'nullable': False}],
            'rows': [[1]],
            'key_columns': ['ID'],
            'key_values': [[1]],
            'total': 1,
            'editable': True,
        }


class FakeConfigManager:
    """表标签页测试用配置替身"""

    def get_page_size(self):
        return 100


def test_structure_dialog_centering():
    """设计表对话框父对象为主窗口且居中显示"""
    print('\n[9] 设计表对话框居中')

    host = QWidget()
    host.setGeometry(40, 20, 720, 520)
    host.show()
    wait(150)
    tab = TableTab(FakeTableClient(), 'SCOTT', 'T_DEMO', FakeConfigManager(),
                   host, conn_info={'db_type': db.DB_ORACLE, 'host': '127.0.0.1'})
    wait(200)

    captured = {}

    class DummyStructureDialog:
        """只记录父对象的设计表对话框替身"""

        Accepted = QDialog.Accepted

        def __init__(self, client, schema, table, parent=None):
            captured['parent'] = parent

        def exec_(self):
            return QDialog.Rejected

    original = tsd.TableStructureDialog
    tsd.TableStructureDialog = DummyStructureDialog
    try:
        tab.open_structure_dialog()
    finally:
        tsd.TableStructureDialog = original
    check('从表标签页打开设计表的父对象为主窗口',
          captured.get('parent') is host and captured.get('parent') is not tab,
          f'{captured.get("parent")}')

    # 实际对话框相对顶层父窗口居中
    client = StructureClient()
    dlg = tsd.TableStructureDialog(client, 'SCOTT', 'T_DEMO', host)
    dlg.show()
    wait(200)
    center = host.frameGeometry().center()
    dx = abs(dlg.x() + dlg.width() // 2 - center.x())
    dy = abs(dlg.y() + dlg.height() // 2 - center.y())
    check('设计表对话框居中于主窗口', dx <= 3 and dy <= 3,
          f'dx={dx}, dy={dy}, dlg=({dlg.x()},{dlg.y()},{dlg.width()}x{dlg.height()}), '
          f'center=({center.x()},{center.y()})')
    dlg.close()
    tab.deleteLater()
    host.close()
    wait(100)


# ==================== 10. 三库索引读取与 DDL 生成 ====================
def test_get_indexes_three_dbs():
    """三库索引读取 SQL 与结果归并"""
    print('\n[10] 三库索引读取')
    # Oracle
    client = db.OracleClient({})
    captured_sql = {}

    def oracle_fetch(sql, params=None):
        captured_sql['sql'] = sql
        captured_sql['params'] = params
        return [
            ('IDX_A', 'UNIQUE', 1, 'A'),
            ('IDX_A', 'UNIQUE', 2, 'B'),
            ('IDX_B', 'NONUNIQUE', 1, 'C'),
        ]

    client._fetch = oracle_fetch
    rows = client.get_indexes('scott', 't1')
    check('Oracle 索引 SQL 过滤主键与唯一约束',
          'all_indexes' in captured_sql['sql']
          and "constraint_type IN ('P', 'U')" in captured_sql['sql']
          and captured_sql['params'] == ['SCOTT', 'T1'],
          f'{captured_sql}')
    check('Oracle 索引多列按顺序归并',
          rows == [
              {'name': 'IDX_A', 'columns': ['A', 'B'], 'unique': True},
              {'name': 'IDX_B', 'columns': ['C'], 'unique': False},
          ], f'{rows}')

    # MySQL
    client = db.MySQLClient({})
    captured_sql = {}

    def mysql_fetch(sql, params=None):
        captured_sql['sql'] = sql
        captured_sql['params'] = params
        return [
            ('IDX_A', 'A', 0, 1),
            ('IDX_A', 'B', 0, 2),
            ('IDX_B', 'C', 1, 1),
        ]

    client._fetch = mysql_fetch
    rows = client.get_indexes('demo_db', 't1')
    check('MySQL 索引 SQL 排除 PRIMARY',
          'information_schema.STATISTICS' in captured_sql['sql']
          and "INDEX_NAME <> 'PRIMARY'" in captured_sql['sql']
          and captured_sql['params'] == ('demo_db', 't1'),
          f'{captured_sql}')
    check('MySQL 索引归并正确',
          rows == [
              {'name': 'IDX_A', 'columns': ['A', 'B'], 'unique': True},
              {'name': 'IDX_B', 'columns': ['C'], 'unique': False},
          ], f'{rows}')

    # SQL Server
    client = db.SQLServerClient({})
    captured_sql = {}

    def sqlserver_fetch(sql, params=None):
        captured_sql['sql'] = sql
        captured_sql['params'] = params
        return [
            ('IDX_A', 'A', True, 1),
            ('IDX_B', 'B', False, 1),
        ]

    client._fetch = sqlserver_fetch
    rows = client.get_indexes('demo_db', 't1')
    check('SQL Server 索引 SQL 排除主键与唯一约束',
          'sys.indexes' in captured_sql['sql']
          and 'is_primary_key = 0' in captured_sql['sql']
          and 'is_unique_constraint = 0' in captured_sql['sql']
          and captured_sql['params'] == ['t1'], f'{captured_sql}')
    check('SQL Server 索引归并正确',
          rows == [
              {'name': 'IDX_A', 'columns': ['A'], 'unique': True},
              {'name': 'IDX_B', 'columns': ['B'], 'unique': False},
          ], f'{rows}')


def _order_index(statements, keyword):
    """查找第一条包含关键字的 SQL 下标

    参数:
        statements: SQL 列表
        keyword: 关键字

    返回:
        int: 下标; 不存在返回 -1
    """
    for i, sql in enumerate(statements):
        if keyword in sql:
            return i
    return -1


def test_alter_table_ddl_three_dbs():
    """三库修改表结构 DDL: 主键变更顺序与索引增删语句"""
    print('\n[11] 三库 alter_table DDL')
    modify_col = {'name': 'NAME', 'type': 'C', 'length': 100, 'decimal': 0,
                  'nullable': False}
    add_index = {'name': 'IDX_NAME', 'columns': ['NAME'], 'unique': True}

    # Oracle
    client = db.OracleClient({})
    conn = attach_fake_connection(client)
    client._query_primary_keys = lambda schema, table: ['ID']
    client._pk_cache = {('SCOTT', 'T1'): ['ID']}
    ok, msg = client.alter_table(
        'SCOTT', 'T1', modify_columns=[modify_col],
        drop_columns=['OLD_COL'], primary_key=['ID', 'CODE'],
        add_indexes=[add_index], drop_indexes=['IDX_OLD'])
    stmts = conn.statements
    check('Oracle alter_table 执行成功', ok and not client._pk_cache,
          f'{ok}, {msg}, {client._pk_cache}')
    check('Oracle 删除旧主键在修改字段之前',
          _order_index(stmts, 'DROP PRIMARY KEY') >= 0
          and _order_index(stmts, 'DROP PRIMARY KEY')
          < _order_index(stmts, 'MODIFY'), f'{stmts}')
    check('Oracle 删除索引在删列之前',
          _order_index(stmts, 'DROP INDEX') >= 0
          and _order_index(stmts, 'DROP INDEX')
          < _order_index(stmts, 'DROP COLUMN'), f'{stmts}')
    check('Oracle 新增主键在删列之后',
          _order_index(stmts, 'DROP COLUMN') >= 0
          and _order_index(stmts, 'DROP COLUMN')
          < _order_index(stmts, 'ADD PRIMARY KEY'), f'{stmts}')
    check('Oracle 创建索引位于最后',
          stmts and 'CREATE UNIQUE INDEX' in stmts[-1]
          and 'IDX_NAME' in stmts[-1] and 'NAME' in stmts[-1], f'{stmts}')
    check('Oracle 主键与索引语句内容',
          any('"ID", "CODE"' in s and 'ADD PRIMARY KEY' in s for s in stmts)
          and any('DROP INDEX' in s and 'IDX_OLD' in s for s in stmts)
          and any('MODIFY' in s and 'NOT NULL' in s for s in stmts),
          f'{stmts}')

    # Oracle 删除主键: 只有 DROP PRIMARY KEY, 不新增
    client = db.OracleClient({})
    conn = attach_fake_connection(client)
    client._query_primary_keys = lambda schema, table: ['ID']
    ok, msg = client.alter_table('SCOTT', 'T1', primary_key=[])
    check('Oracle 删除主键仅执行 DROP PRIMARY KEY',
          ok and len(conn.statements) == 1
          and 'DROP PRIMARY KEY' in conn.statements[0], f'{conn.statements}')
    # 主键未变化: 不生成主键语句
    client = db.OracleClient({})
    conn = attach_fake_connection(client)
    client._query_primary_keys = lambda schema, table: ['ID']
    ok, msg = client.alter_table('SCOTT', 'T1', primary_key=['ID'])
    check('Oracle 主键未变化不生成主键语句',
          ok and not conn.statements, f'{conn.statements}')

    # MySQL
    client = db.MySQLClient({})
    conn = attach_fake_connection(client)
    client._query_primary_keys = lambda schema, table: ['ID']
    ok, msg = client.alter_table(
        'DB', 'T1', modify_columns=[modify_col],
        drop_columns=['OLD_COL'], primary_key=['ID', 'CODE'],
        add_indexes=[add_index], drop_indexes=['IDX_OLD'])
    stmts = conn.statements
    check('MySQL alter_table 执行成功', ok, f'{ok}, {msg}')
    check('MySQL 主键变更顺序正确',
          _order_index(stmts, 'DROP PRIMARY KEY') >= 0
          and _order_index(stmts, 'DROP PRIMARY KEY')
          < _order_index(stmts, 'MODIFY COLUMN')
          < _order_index(stmts, 'ADD PRIMARY KEY'), f'{stmts}')
    check('MySQL 索引删除与创建语句',
          any('DROP INDEX' in s and 'IDX_OLD' in s and 'ON `DB`.`T1`' in s
              for s in stmts)
          and any('CREATE UNIQUE INDEX' in s and 'IDX_NAME' in s
                  and 'ON `DB`.`T1` (`NAME`)' in s for s in stmts),
          f'{stmts}')
    check('MySQL 主键语句内容',
          any('ADD PRIMARY KEY (`ID`, `CODE`)' in s for s in stmts),
          f'{stmts}')

    # SQL Server
    client = db.SQLServerClient({})
    conn = attach_fake_connection(client)
    client._query_primary_keys = lambda schema, table: ['ID']
    client._primary_key_constraint_name = lambda schema, table: 'PK_T1'
    ok, msg = client.alter_table(
        'DB', 'T1', modify_columns=[modify_col],
        drop_columns=['OLD_COL'], primary_key=['ID', 'CODE'],
        add_indexes=[add_index], drop_indexes=['IDX_OLD'])
    stmts = conn.statements
    check('SQL Server alter_table 执行成功', ok, f'{ok}, {msg}')
    check('SQL Server 删除主键约束在修改列之前',
          _order_index(stmts, 'DROP CONSTRAINT') >= 0
          and _order_index(stmts, 'DROP CONSTRAINT')
          < _order_index(stmts, 'ALTER COLUMN'), f'{stmts}')
    check('SQL Server 主键约束名称正确',
          any('DROP CONSTRAINT [PK_T1]' in s for s in stmts), f'{stmts}')
    check('SQL Server 索引删除与创建语句',
          any('DROP INDEX [IDX_OLD] ON [DB].[dbo].[T1]' in s for s in stmts)
          and any('CREATE UNIQUE INDEX [IDX_NAME] ON [DB].[dbo].[T1] ([NAME])' in s
                  for s in stmts), f'{stmts}')
    check('SQL Server 主键语句内容',
          any('ADD PRIMARY KEY ([ID], [CODE])' in s for s in stmts), f'{stmts}')


def test_create_table_ddl_three_dbs():
    """三库建表 DDL: 主键、非空与索引"""
    print('\n[12] 三库 create_table DDL')
    columns = [
        {'name': 'ID', 'type': 'N', 'length': 10, 'decimal': 0,
         'nullable': False, 'is_pk': True},
        {'name': 'CODE', 'type': 'C', 'length': 20, 'decimal': 0,
         'nullable': False, 'is_pk': True},
        {'name': 'NAME', 'type': 'C', 'length': 50, 'decimal': 0,
         'nullable': True, 'is_pk': False},
    ]
    indexes = [{'name': 'IDX_NAME', 'columns': ['NAME'], 'unique': False}]

    client = db.OracleClient({})
    conn = attach_fake_connection(client)
    ok, msg = client.create_table('SCOTT', 'T_NEW', columns, indexes=indexes)
    check('Oracle 建表成功', ok, f'{ok}, {msg}')
    check('Oracle 建表包含联合主键与非空',
          len(conn.statements) == 2
          and 'CREATE TABLE "SCOTT"."T_NEW"' in conn.statements[0]
          and 'PRIMARY KEY ("ID", "CODE")' in conn.statements[0]
          and '"ID" NUMBER(10) NOT NULL' in conn.statements[0]
          and '"CODE" VARCHAR2(20 CHAR) NOT NULL' in conn.statements[0],
          f'{conn.statements}')
    check('Oracle 建表后创建普通索引',
          'CREATE INDEX "SCOTT"."IDX_NAME" ON "SCOTT"."T_NEW" ("NAME")'
          in conn.statements[1], f'{conn.statements}')

    client = db.MySQLClient({})
    conn = attach_fake_connection(client)
    ok, msg = client.create_table('DB', 'T_NEW', columns, indexes=indexes)
    check('MySQL 建表成功', ok, f'{ok}, {msg}')
    check('MySQL 建表包含联合主键与非空',
          len(conn.statements) == 2
          and 'CREATE TABLE `DB`.`T_NEW`' in conn.statements[0]
          and 'PRIMARY KEY (`ID`, `CODE`)' in conn.statements[0]
          and '`ID` DECIMAL(10) NOT NULL' in conn.statements[0]
          and '`CODE` VARCHAR(20) NOT NULL' in conn.statements[0],
          f'{conn.statements}')
    check('MySQL 建表后创建普通索引',
          'CREATE INDEX `IDX_NAME` ON `DB`.`T_NEW` (`NAME`)'
          in conn.statements[1], f'{conn.statements}')

    client = db.SQLServerClient({})
    conn = attach_fake_connection(client)
    ok, msg = client.create_table('DB', 'T_NEW', columns, indexes=indexes)
    check('SQL Server 建表成功', ok, f'{ok}, {msg}')
    check('SQL Server 建表包含联合主键与非空',
          len(conn.statements) == 2
          and 'CREATE TABLE [DB].[dbo].[T_NEW]' in conn.statements[0]
          and 'PRIMARY KEY ([ID], [CODE])' in conn.statements[0]
          and '[ID] DECIMAL(10) NOT NULL' in conn.statements[0]
          and '[CODE] NVARCHAR(20) NOT NULL' in conn.statements[0],
          f'{conn.statements}')
    check('SQL Server 建表后创建普通索引',
          'CREATE INDEX [IDX_NAME] ON [DB].[dbo].[T_NEW] ([NAME])'
          in conn.statements[1], f'{conn.statements}')


def main():
    """执行全部用例

    返回:
        int: 进程退出码（0 表示全部通过）
    """
    print('=' * 60)
    print('运行设计表双页签/索引与密码过期修改回归测试')
    print('=' * 60)

    test_password_expired_helpers()
    test_password_expired_dialog()
    test_connection_dialog_expired()
    test_main_window_expired_password()
    test_structure_tabs_and_pk()
    test_index_field_selector()
    test_index_validation_and_diff()
    test_structure_accept_alter_table()
    test_structure_create_table()
    test_structure_dialog_centering()
    test_get_indexes_three_dbs()
    test_alter_table_ddl_three_dbs()
    test_create_table_ddl_three_dbs()

    failed = [n for n, ok in RESULTS if not ok]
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
