# -*- coding: utf-8 -*-
"""
数据泵备份/还原对话框的界面级测试（离屏运行, 不连真实数据库）
用替身客户端和替身执行器走完"点击开始备份/开始还原"的完整流程,
验证: 不再出现目录对象、执行账号输入生效、日志转成"导入表 xxx 行"、结果提示正确。
作者: user-lwl
时间: 2026-11-24 23:55
"""

import os
import sys
import tempfile
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

import ui.backup_dialog as bd
import ui.restore_dialog as rd
from core.db_client import DB_ORACLE

app = QApplication.instance() or QApplication(sys.argv)

RESULTS = []


def check(name, cond, detail=''):
    """记录单条断言结果

    参数:
        name: 断言名称
        cond: 断言结果
        detail: 失败时的补充信息

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    ok = bool(cond)
    RESULTS.append((name, ok))
    print(('  [OK]   ' if ok else '  [FAIL] ') + name + ('' if ok or not detail else f' -> {detail}'))


class FakeClient:
    """最小可用的 Oracle 客户端替身（支持建目录对象与权限探测）"""

    db_type = DB_ORACLE

    def __init__(self, dba=True):
        self.conn_info = {}
        self.created = {}
        # 模拟数据库里已存在的用户
        self.users = set()
        self.sql_log = []
        # 是否具备 CREATE/DROP USER 权限（模拟 DBA 账号）
        self.dba = dba

    def connect(self):
        """模拟连接"""
        return True, '连接成功'

    def supports_database_ddl(self):
        """是否支持建库等 DDL"""
        return True

    def close(self):
        """模拟关闭"""
        pass

    def list_schemas(self):
        """模拟库列表"""
        return ['DEMOUSER']

    def list_tables(self, schema):
        """模拟表列表"""
        return ['T_DEPT']

    def list_directories(self):
        """模拟目录对象"""
        return [{'name': 'DATA_PUMP_DIR', 'path': 'D:/oracle/dpdump'}]

    def execute_sql(self, sql):
        """模拟 create/drop directory 等语句

        参数:
            sql: SQL 语句

        返回:
            tuple: (是否成功, 结果字典)
        """
        text = str(sql).strip()
        lower = text.lower()
        self.sql_log.append(text)
        if 'session_privs' in lower:
            rows = [['CREATE USER'], ['ALTER USER'], ['DROP USER']] if self.dba else []
            return True, {'columns': ['PRIVILEGE'], 'rows': rows,
                          'rowcount': len(rows), 'is_select': True}
        if 'count(*)' in lower and 'users' in lower:
            name = text.split("'")[1]
            return True, {'columns': [], 'rows': [[1 if name in self.users else 0]],
                          'rowcount': 1, 'is_select': True}
        if lower.startswith('create or replace directory'):
            self.created[text.split('"')[1]] = text.split("'")[1]
        elif lower.startswith('drop directory'):
            self.created.pop(text.split('"')[1], None)
        elif lower.startswith('create user'):
            self.users.add(text.split('"')[1])
        return True, {'columns': [], 'rows': [], 'rowcount': 0, 'is_select': False}


def make_conn():
    """构造 Oracle 连接信息

    返回:
        dict: 连接信息

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    return {
        'id': 'ui-dump-test',
        'name': 'local@test',
        'db_type': DB_ORACLE,
        'host': '127.0.0.1',
        'port': 1521,
        'sid': 'orcl',
        'username': 'tester',
        'password': 'secret',
    }


def wait_until(func, timeout=6000):
    """等待后台任务结束

    参数:
        func: 判定函数
        timeout: 超时毫秒数

    返回:
        bool: 是否在超时前满足条件

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    waited = 0
    while waited < timeout:
        QApplication.processEvents()
        if func():
            return True
        QTest.qWait(100)
        waited += 100
    return False


def test_no_directory_widget():
    """两个对话框都不再暴露目录对象选项"""
    print('\n[1] 目录对象已从界面移除')
    backup = bd.BackupDialog(make_conn(), FakeClient())
    backup.method_combo.setCurrentIndex(
        backup.method_combo.findData('dump'))
    check('备份对话框没有 directory_row', not hasattr(backup, 'directory_row'))
    check('备份对话框有执行用户输入', hasattr(backup, 'exec_user_edit'))
    backup.close()

    restore = rd.RestoreDialog(make_conn(), FakeClient())
    check('还原对话框没有目录对象下拉', not hasattr(restore, 'directory_combo'))
    check('还原对话框有重建用户选项', hasattr(restore, 'recreate_check'))
    restore.close()


def test_privilege_visibility():
    """重建目标用户选项只对有 DBA 权限的执行账号显示"""
    print('\n[1.5] 重建用户选项的权限控制')

    # 无 DBA 权限的账号: 整行隐藏
    with patch.object(rd, 'create_client', lambda info: FakeClient(dba=False)):
        dialog = rd.RestoreDialog(make_conn(), FakeClient(dba=False))
        dialog.show()
        wait_until(lambda: dialog.target_combo.count() > 0)
        dialog.method_combo.setCurrentIndex(dialog.method_combo.findData('dump'))
        dialog.exec_user_edit.setText('demouser')
        dialog.exec_pwd_edit.setText('secret')
        dialog.check_exec_privilege()
        wait_until(lambda: dialog.recreate_row.isVisible(), timeout=800)
        hidden = not dialog.recreate_row.isVisible()
        dialog.close()
    check('普通账号不显示"重建目标用户"', hidden)

    # DBA 账号: 显示, 且不再有单独的密码输入框
    with patch.object(rd, 'create_client', lambda info: FakeClient(dba=True)):
        dialog = rd.RestoreDialog(make_conn(), FakeClient(dba=True))
        dialog.show()
        wait_until(lambda: dialog.target_combo.count() > 0)
        dialog.method_combo.setCurrentIndex(dialog.method_combo.findData('dump'))
        dialog.exec_user_edit.setText('system')
        dialog.exec_pwd_edit.setText('secret')
        dialog.check_exec_privilege()
        visible = wait_until(lambda: dialog.recreate_row.isVisible())
        has_pwd_widget = hasattr(dialog, 'recreate_pwd_edit')
        hint_text = dialog.recreate_hint.text()
        dialog.close()
    check('DBA 账号显示"重建目标用户"', visible)
    check('不再单独提供新用户密码输入框', not has_pwd_widget)
    check('界面上说明密码与执行用户相同', '执行用户' in hint_text, hint_text)


def test_backup_flow():
    """备份: expdp 生成的 dump 直接落到用户选择的本地路径"""
    print('\n[2] 数据泵备份流程')
    tmp = tempfile.mkdtemp(prefix='oh_ui_bak_')

    def fake_backup(self, conn_info, dump_path, tables=None, directory='DATA_PUMP_DIR',
                    dump_name=None, schemas=None):
        # 模拟 expdp: 在目录对象指向的目录里写出 ASCII 文件名的 dump
        with open(os.path.join(os.path.dirname(dump_path), dump_name), 'wb') as f:
            f.write(b'DMPDATA')
        cb = self.executor.output_callback
        cb('处理对象类型 SCHEMA_EXPORT/TABLE/TABLE_DATA')
        cb('. . 导出了 "DEMOUSER"."T_DEPT"                      5.007 KB')
        cb('      12 行')
        cb('作业 "SYSTEM"."SYS_EXPORT_SCHEMA_01" 已经完成')
        return True

    captured = {}
    with patch.object(bd, 'create_client', lambda info: FakeClient()), \
            patch.object(bd.OracleDumpRunner, 'backup', fake_backup), \
            patch.object(bd, 'warning', lambda *a, **k: captured.setdefault('warn', a)), \
            patch.object(bd, 'success', lambda *a, **k: captured.setdefault('msg', a)), \
            patch.object(bd, 'show_error', lambda *a, **k: captured.setdefault('err', a)):
        dialog = bd.BackupDialog(make_conn(), FakeClient(), schema='DEMOUSER')
        dialog.show()
        dialog.config_manager.save_backup_output_dir = lambda *a, **k: None
        wait_until(lambda: dialog.schema_combo.count() > 0)
        dialog.schema_combo.setCurrentText('DEMOUSER')
        dialog.method_combo.setCurrentIndex(dialog.method_combo.findData('dump'))
        dialog.exec_user_edit.setText('system')
        dialog.exec_pwd_edit.setText('secret')
        # 界面只填目录, 文件名由规则在导出时生成
        dialog.output_row.set_directory(tmp)
        dialog.start_backup()
        finished = wait_until(lambda: not dialog._running)

    produced = [os.path.join(tmp, name) for name in os.listdir(tmp)
                if name.lower().endswith('.dmp')]
    check('备份任务结束', finished)
    check('没有参数告警', 'warn' not in captured, str(captured.get('warn')))
    check('dump 落到本地路径',
          bool(produced) and os.path.isfile(produced[0]), str(produced))
    check('文件名按 库名_时间戳 规则生成',
          bool(produced) and os.path.basename(produced[0]).startswith('DEMOUSER_'),
          str(produced))
    check('弹出备份完成提示', 'msg' in captured, str(captured))
    check('提示里带表数', '表 1 张' in str(captured.get('msg')), str(captured.get('msg')))
    QTest.qWait(300)
    log_text = dialog.log_text.toPlainText()
    check('日志里有导出表行',
          '导出表 DEMOUSER.T_DEPT' in log_text and '12 行' in log_text, log_text[-300:])
    check('没有弹出失败提示', 'err' not in captured, str(captured.get('err')))
    dialog.close()

    for base, _dirs, files in os.walk(tmp, topdown=False):
        for name in files:
            try:
                os.remove(os.path.join(base, name))
            except OSError:
                pass
        try:
            os.rmdir(base)
        except OSError:
            pass


def test_restore_exp_flow():
    """还原: 经典 exp 文件走 imp, 日志转成「导入表 xxx 行」"""
    print('\n[3] 经典 exp 文件还原流程')
    tmp = tempfile.mkdtemp(prefix='oh_ui_res_')
    dump = os.path.join(tmp, 'orcl_demouser测试初始库.dmp')
    with open(dump, 'wb') as f:
        f.write(b'\x03\x03TEXPORT:V11.02.00\nDSYSTEM\n')

    captured = {}
    fake = FakeClient()

    def fake_import(self, conn_info, dump_file, from_user=None, to_user=None, tables=None):
        cb = self.executor.output_callback
        cb('. 正在将 DEMOUSER 的对象导入到 AAA')
        cb('. . 正在导入表                       "TD_DCDM"导入了         105 行')
        cb('成功终止导入, 没有出现警告。')
        return True

    with patch.object(rd, 'create_client', lambda info: fake), \
            patch.object(rd.OracleDumpRunner, 'import_exp', fake_import), \
            patch.object(rd, 'confirm', lambda *a, **k: True), \
            patch.object(rd, 'warning', lambda *a, **k: captured.setdefault('warn', a)), \
            patch.object(rd, 'success', lambda *a, **k: captured.setdefault('msg', a)), \
            patch.object(rd, 'show_error', lambda *a, **k: captured.setdefault('err', a)):
        dialog = rd.RestoreDialog(make_conn(), fake)
        dialog.show()
        wait_until(lambda: dialog.target_combo.count() > 0)
        dialog.method_combo.setCurrentIndex(dialog.method_combo.findData('dump'))
        dialog.file_edit.setText(dump)
        dialog.exec_user_edit.setText('system')
        dialog.exec_pwd_edit.setText('secret')
        dialog.dmp_user_edit.setText('DEMOUSER')
        # 等权限探测完成（显示"重建目标用户"）, 模拟 DBA 账号
        wait_until(lambda: dialog.recreate_row.isVisible())
        dialog.target_combo.setCurrentText('AAA')
        dialog.start_restore()
        finished = wait_until(lambda: not dialog._running)

    check('还原任务结束', finished)
    check('没有参数告警', 'warn' not in captured, str(captured.get('warn')))
    check('弹出还原完成提示', 'msg' in captured, str(captured))
    check('提示里带表数', '表 1 张' in str(captured.get('msg')), str(captured.get('msg')))
    QTest.qWait(300)
    log_text = dialog.log_text.toPlainText()
    check('日志里有导入表行',
          '导入表 TD_DCDM' in log_text and '105 行' in log_text, log_text[-300:])
    check('日志里有用户映射', '用户映射: DEMOUSER -> AAA' in log_text, log_text[-300:])
    check('目标用户不存在时自动创建', 'AAA' in fake.users, str(fake.users))
    check('日志提示自动创建', '自动创建' in log_text, log_text[-300:])
    check('新用户密码沿用执行用户密码',
          any('identified by "secret"' in sql.lower() for sql in fake.sql_log),
          str(fake.sql_log)[-300:])
    check('没有弹出失败提示', 'err' not in captured, str(captured.get('err')))
    dialog.close()

    for name in os.listdir(tmp):
        try:
            os.remove(os.path.join(tmp, name))
        except OSError:
            pass
    try:
        os.rmdir(tmp)
    except OSError:
        pass


def main():
    """执行全部界面检查

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    test_no_directory_widget()
    test_privilege_visibility()
    test_backup_flow()
    test_restore_exp_flow()
    ok = sum(1 for _name, passed in RESULTS if passed)
    failed = len(RESULTS) - ok
    print(f'\n结果: 通过 {ok} 项, 失败 {failed} 项')
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
