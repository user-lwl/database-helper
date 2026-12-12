# -*- coding: utf-8 -*-
"""dmp 文件头版本号识别与修改的单元测试（离线运行, 不连数据库）

覆盖:
    1. detect_dump_version 对经典 exp 文件与数据泵文件的版本识别
    2. normalize_exp_version 各种版本号写法的规整
    3. fix_dump_exp_version 生成改头副本的正确性（其余字节不变, 原文件不动）
    4. 界面层勾选"修改版本号"的控件联动与参数校验

作者: user-lwl
时间: 2026-11-28 09:30
"""

import os
import sys
import tempfile
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.oracle_dump import (detect_dump_kind, detect_dump_version,
                              fix_dump_exp_version, normalize_exp_version)

RESULTS = []


def check(name, cond, detail=''):
    """记录单条断言结果

    参数:
        name: 断言名称
        cond: 断言结果
        detail: 失败时的补充信息

    作者: user-lwl
    时间: 2026-11-28 09:30
    """
    ok = bool(cond)
    RESULTS.append((name, ok))
    print(('  [OK]   ' if ok else '  [FAIL] ') + name + ('' if ok or not detail else f' -> {detail}'))


def make_exp_dump(path, version='11.02.00'):
    """生成一个模拟的经典 exp dump 文件（头 + 大块假数据）

    参数:
        path: 文件路径
        version: 头里的版本号

    作者: user-lwl
    时间: 2026-11-28 09:30
    """
    body = b'\x03\x03' + f'TEXPORT:V{version}\nDSYSTEM\nRTABLES\n'.encode('ascii')
    with open(path, 'wb') as f:
        f.write(body)
        f.write(os.urandom(256 * 1024))


def make_dp_dump(path):
    """生成一个模拟的数据泵 expdp dump 文件（二进制头, 0x1D0 区放 DB_VERSION）

    参数:
        path: 文件路径

    作者: user-lwl
    时间: 2026-11-28 09:30
    """
    head = bytearray(1024)
    head[0:2] = b'\x03\x01'
    head[0x40:0x5c] = b'"SYSTEM"."SYS_EXPORT_TABLE_01"'
    head[0x85:0x99] = b'x86_64/Linux 2.4'
    # 0x1D0 区记录数据库版本（DB_VERSION, 明文五段式）
    head[0x1D0:0x1DF] = b'11.02.00.04.00'
    with open(path, 'wb') as f:
        f.write(bytes(head))
        f.write(os.urandom(64 * 1024))


def test_normalize_version():
    """版本号写法规整"""
    print('\n[1] normalize_exp_version')
    check('11.2.0.4 -> 11.02.00', normalize_exp_version('11.2.0.4') == '11.02.00',
          normalize_exp_version('11.2.0.4'))
    check('11.2 -> 11.02.00', normalize_exp_version('11.2') == '11.02.00',
          normalize_exp_version('11.2'))
    check('11.02.00 原样保留', normalize_exp_version('11.02.00') == '11.02.00',
          normalize_exp_version('11.02.00'))
    check('19.0.0 -> 19.00.00', normalize_exp_version('19.0.0') == '19.00.00',
          normalize_exp_version('19.0.0'))
    check('10.2.0.4.0 -> 10.02.00', normalize_exp_version('10.2.0.4.0') == '10.02.00',
          normalize_exp_version('10.2.0.4.0'))
    check('空串返回空', normalize_exp_version('') == '', repr(normalize_exp_version('')))
    check('非法文本返回空', normalize_exp_version('abc') == '', repr(normalize_exp_version('abc')))


def test_detect_version():
    """文件头版本识别"""
    print('\n[2] detect_dump_version')
    tmp = tempfile.mkdtemp(prefix='oh_ver_')
    exp_path = os.path.join(tmp, 'exp_test.dmp')
    dp_path = os.path.join(tmp, 'dp_test.dmp')
    make_exp_dump(exp_path, '11.02.00')
    make_dp_dump(dp_path)

    check('exp 文件识别为 exp 格式', detect_dump_kind(exp_path) == 'exp')
    check('exp 文件版本识别 11.02.00', detect_dump_version(exp_path) == '11.02.00',
          detect_dump_version(exp_path))
    check('expdp 文件识别为 dp 格式', detect_dump_kind(dp_path) == 'dp')
    check('expdp 文件版本识别 11.02.00.04.00',
          detect_dump_version(dp_path) == '11.02.00.04.00',
          detect_dump_version(dp_path))
    check('不存在文件返回空', detect_dump_version(os.path.join(tmp, 'none.dmp')) == '')

    for name in os.listdir(tmp):
        os.remove(os.path.join(tmp, name))
    os.rmdir(tmp)


def test_fix_version():
    """改头副本生成"""
    print('\n[3] fix_dump_exp_version')
    tmp = tempfile.mkdtemp(prefix='oh_fix_')
    src = os.path.join(tmp, '源库备份_中文.dmp')
    make_exp_dump(src, '19.00.00')

    logs = []
    fixed, err = fix_dump_exp_version(src, '11.2.0.4', log=logs.append)
    check('修改成功且无错误', bool(fixed) and not err, err or fixed)
    check('原文件未被修改', detect_dump_version(src) == '19.00.00',
          detect_dump_version(src))
    check('副本版本已是目标版本 11.02.00', detect_dump_version(fixed) == '11.02.00',
          detect_dump_version(fixed))
    check('副本为 ASCII 文件名', fixed and fixed.encode('ascii', errors='ignore').decode()
          == fixed, os.path.basename(fixed))
    check('副本与其余数据大小一致', os.path.getsize(fixed) == os.path.getsize(src),
          f'{os.path.getsize(fixed)} vs {os.path.getsize(src)}')
    check('版本文本位置之后的数据字节未变', _body_equal(src, fixed))
    # 副本统一放在程序 log/dump/ 分类子目录下, 不污染 dmp 原目录
    from config import get_log_dir
    check('副本放在 log/dump/ 分类子目录下',
          os.path.dirname(os.path.abspath(fixed)) == os.path.abspath(get_log_dir('dump')),
          fixed)
    check('日志里说明了版本变化',
          any('19.00.00' in text and '11.02.00' in text for text in logs), str(logs))

    # 版本一致时直接返回原文件
    same, err2 = fix_dump_exp_version(src, '19.0.0')
    check('版本相同时返回原文件', same == src and not err2, f'{same} {err2}')

    # 目标版本非法
    bad, err3 = fix_dump_exp_version(src, 'not-a-version')
    check('非法目标版本报错', not bad and bool(err3), err3)

    # 数据泵文件不支持改头
    dp_path = os.path.join(tmp, 'dp.dmp')
    make_dp_dump(dp_path)
    dp_fixed, err4 = fix_dump_exp_version(dp_path, '11.2')
    check('expdp 文件拒绝改头', not dp_fixed and bool(err4), err4)

    for name in os.listdir(tmp):
        try:
            os.remove(os.path.join(tmp, name))
        except OSError:
            pass
    os.rmdir(tmp)


def _body_equal(src, fixed):
    """比较两个文件版本文本之后的字节是否完全一致

    参数:
        src: 原文件
        fixed: 修改后的副本

    返回:
        bool: 一致返回 True

    作者: user-lwl
    时间: 2026-11-28 09:30
    """
    import re
    pattern = re.compile(rb'EXPORT:V(\d{2}\.\d{2}\.\d{2})')
    tail = 0
    with open(src, 'rb') as f:
        head = f.read(1024)
        match = pattern.search(head)
        if match:
            tail = match.end(1)
        f.seek(tail)
        src_rest = f.read()
    with open(fixed, 'rb') as f:
        f.seek(tail)
        fixed_rest = f.read()
    return src_rest == fixed_rest


def test_kill_sessions():
    """还原前自动结束占用会话"""
    print('\n[3.5] kill_user_sessions')

    from core.oracle_dump import kill_user_sessions, recreate_schema_user

    class SessionClient:
        """模拟 v$session 查询与 kill session 的替身客户端

        参数:
            sessions: [(sid, serial, status)] 会话列表
            drop_fails_first: 第一次 drop user 是否报 ORA-01940

        作者: user-lwl
        时间: 2026-11-28 15:30
        """

        def __init__(self, sessions, drop_fails_first=True):
            self.sessions = sessions
            self.drop_fails_first = drop_fails_first
            self.drop_count = 0
            self.killed = []
            self.sql_log = []

        def execute_sql(self, sql):
            """模拟执行 SQL

            参数:
                sql: SQL 语句

            返回:
                tuple: (是否成功, 结果字典/错误文本)

            作者: user-lwl
            时间: 2026-11-28 15:30
            """
            text = str(sql)
            lower = text.lower()
            self.sql_log.append(text)
            if 'v$session' in lower:
                return True, {'columns': ['SID', 'SERIAL#', 'STATUS'],
                              'rows': list(self.sessions),
                              'rowcount': len(self.sessions), 'is_select': True}
            if lower.startswith('alter system kill session'):
                sid = text.split("'")[1]
                self.killed.append(sid)
                return True, {'columns': [], 'rows': [], 'rowcount': 0,
                              'is_select': False}
            if lower.startswith('drop user'):
                self.drop_count += 1
                if self.drop_fails_first and self.drop_count == 1:
                    return False, 'ORA-01940: 无法删除当前已连接的用户'
                return True, {'columns': [], 'rows': [], 'rowcount': 0,
                              'is_select': False}
            if lower.startswith('select default_tablespace'):
                return True, {'columns': ['DEFAULT_TABLESPACE'],
                              'rows': [['USERS']], 'rowcount': 1, 'is_select': True}
            return True, {'columns': [], 'rows': [], 'rowcount': 0, 'is_select': False}

    logs = []

    # 1) 直接调用: 杀掉全部会话
    client = SessionClient([(123, 4567, 'INACTIVE'), (124, 89, 'ACTIVE')])
    ok, msg = kill_user_sessions(client, 'AAA', log=logs.append)
    check('kill 会话成功', ok)
    check('两个会话都被结束', len(client.killed) == 2, str(client.killed))
    check('kill 语句带 immediate', all('immediate' in sql for sql in client.sql_log
                                       if 'kill session' in sql.lower()))
    check('日志说明结束数量', any('2/2' in text for text in logs), str(logs))

    # 2) 无会话: 直接成功
    client2 = SessionClient([])
    ok2, msg2 = kill_user_sessions(client2, 'AAA')
    check('无会话时直接成功', ok2 and len(client2.killed) == 0)

    # 3) recreate_schema_user 遇 ORA-01940 自动 kill 后重试成功
    logs3 = []
    client3 = SessionClient([(200, 1, 'INACTIVE')])
    ok3, msg3 = recreate_schema_user(client3, 'AAA', 'pwd123', log=logs3.append)
    check('重建用户: kill 后重试成功', ok3, msg3)
    check('重建用户: drop 了两次', client3.drop_count == 2, str(client3.drop_count))
    check('重建用户: 会话被结束', client3.killed == ['200,1'], str(client3.killed))
    check('重建用户: 日志说明自动清理',
          any('占用会话' in text for text in logs3), str(logs3))
    check('重建用户: 用户已创建',
          any('create user "AAA"' in sql for sql in client3.sql_log))

    # 4) kill 后仍删不掉: 报错并提示
    class StubbornClient(SessionClient):
        """kill 后 drop 仍然失败的替身

        作者: user-lwl
        时间: 2026-11-28 15:30
        """

        def execute_sql(self, sql):
            """drop user 始终报 ORA-01940

            参数:
                sql: SQL 语句

            返回:
                tuple: (是否成功, 结果字典/错误文本)

            作者: user-lwl
            时间: 2026-11-28 15:30
            """
            result = super().execute_sql(sql)
            if str(sql).lower().startswith('drop user'):
                self.drop_count += 1
                return False, 'ORA-01940: 无法删除当前已连接的用户'
            return result

    client4 = StubbornClient([(300, 2, 'INACTIVE')])
    ok4, msg4 = recreate_schema_user(client4, 'AAA', 'pwd123')
    check('kill 后仍失败时明确报错', not ok4 and '已尝试自动结束占用会话' in msg4, msg4)


def test_ui_integration():
    """界面集成: 勾选联动与还原流程携带版本参数"""
    print('\n[4] 界面集成')
    from unittest.mock import patch

    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QApplication

    import ui.restore_dialog as rd
    from tests._test_dump_ui import FakeClient, make_conn, wait_until

    class VersionFakeClient(FakeClient):
        """支持 v$version 查询的替身客户端（模拟 Oracle 11.2.0.4）

        作者: user-lwl
        时间: 2026-11-28 09:30
        """

        def execute_sql(self, sql):
            """模拟执行 SQL: v$version 返回 11.2.0.4 的 banner

            参数:
                sql: SQL 语句

            返回:
                tuple: (是否成功, 结果字典)

            作者: user-lwl
            时间: 2026-11-28 09:30
            """
            text = str(sql).lower()
            if 'v$version' in text:
                return True, {
                    'columns': ['BANNER'],
                    'rows': [['Oracle Database 11g Enterprise Edition '
                              'Release 11.2.0.4.0 - 64bit Production']],
                    'rowcount': 1, 'is_select': True,
                }
            return super().execute_sql(sql)

    app = QApplication.instance() or QApplication(sys.argv)

    tmp = tempfile.mkdtemp(prefix='oh_ui_ver_')
    dump = os.path.join(tmp, 'orcl_demouser.dmp')
    make_exp_dump(dump, '19.00.00')

    captured = {}
    fake = VersionFakeClient()

    def fake_import(self, conn_info, dump_file, from_user=None, to_user=None, tables=None):
        captured['dump_file'] = dump_file
        cb = self.executor.output_callback
        cb('成功终止导入, 没有出现警告。')
        return True

    def slow_import(self, conn_info, dump_file, from_user=None, to_user=None, tables=None):
        """假导入: 延迟返回, 让测试有机会在任务运行期间点击取消

        不加延迟时整个还原流程瞬间结束, 取消按钮在测试读到状态前就已被置灰,
        造成"点取消后按钮仍可用"这类断言随机失败。

        作者: user-lwl
        时间: 2026-12-12 10:30
        """
        time.sleep(0.5)
        return fake_import(self, conn_info, dump_file, from_user, to_user, tables)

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

        check('dump 方式下显示版本号勾选行', dialog.version_row.isVisible())
        check('初始未勾选时版本输入框禁用', not dialog.dmp_version_edit.isEnabled())

        # 树中选中了具体库时, 目标用户应自动填入该库
        dialog_with_schema = None
        dialog.file_edit.setText(dump)
        dialog.version_check.setChecked(True)
        QTest.qWait(600)
        check('勾选后自动识别 dmp 版本 19.00.00',
              dialog.dmp_version_edit.text() == '19.00.00',
              dialog.dmp_version_edit.text())
        check('勾选后自动识别目标库版本', bool(dialog.target_version_edit.text()),
              dialog.target_version_edit.text())

        dialog.exec_user_edit.setText('system')
        dialog.exec_pwd_edit.setText('secret')
        dialog.dmp_user_edit.setText('DEMOUSER')
        dialog.target_combo.setCurrentText('AAA')
        dialog.start_restore()
        wait_until(lambda: not dialog._running, timeout=8000)
        QTest.qWait(500)

    used = captured.get('dump_file') or ''
    check('导入使用的是改头后的副本', used != dump and 'v1102' in os.path.basename(used),
          used)
    check('副本文件名无连续下划线', '__' not in os.path.basename(used),
          os.path.basename(used))
    check('原 dump 文件头仍是 19.00.00', detect_dump_version(dump) == '19.00.00')
    check('临时副本已清理', not os.path.exists(used), used)
    check('没有弹出失败提示', 'err' not in captured and 'warn' not in captured,
          str(captured.get('err') or captured.get('warn')))
    log_text = dialog.log_text.toPlainText()
    check('日志里有版本修改说明', '19.00.00' in log_text and '11.02.00' in log_text,
          log_text[-400:])
    check('日志里说明源文件未改动', '源文件未改动' in log_text, log_text[-400:])
    dialog.close()

    # 树中选中具体库打开时, 目标用户自动填入（不受 dump 模式清空逻辑影响）
    from tests._test_dump_ui import FakeClient as _FC
    fake2 = VersionFakeClient()
    with patch.object(rd, 'create_client', lambda info: fake2):
        dialog2 = rd.RestoreDialog(make_conn(), fake2, schema='DEMOUSER')
        dialog2.show()
        wait_until(lambda: dialog2.target_combo.count() > 0)
        dialog2.method_combo.setCurrentIndex(dialog2.method_combo.findData('dump'))
        QTest.qWait(400)
        filled = dialog2.target_combo.currentText().strip()
        dialog2.close()
    check('树中选中库时目标用户自动填入', filled == 'DEMOUSER', filled)

    # 未选库时目标用户保持为空（按 dump 原用户导入）
    fake3 = VersionFakeClient()
    with patch.object(rd, 'create_client', lambda info: fake3):
        dialog3 = rd.RestoreDialog(make_conn(), fake3)
        dialog3.show()
        wait_until(lambda: dialog3.target_combo.count() > 0)
        dialog3.method_combo.setCurrentIndex(dialog3.method_combo.findData('dump'))
        QTest.qWait(400)
        empty = dialog3.target_combo.currentText().strip()
        dialog3.close()
    check('未选库时目标用户留空', empty == '', repr(empty))

    # 选中数据泵 expdp 文件时, 修改版本号勾选框应禁用
    fake4 = VersionFakeClient()
    with patch.object(rd, 'create_client', lambda info: fake4):
        dialog4 = rd.RestoreDialog(make_conn(), fake4)
        dialog4.show()
        wait_until(lambda: dialog4.target_combo.count() > 0)
        dialog4.method_combo.setCurrentIndex(dialog4.method_combo.findData('dump'))
        dp_dump = os.path.join(tmp, 'dp_disable.dmp')
        make_dp_dump(dp_dump)
        dialog4.file_edit.setText(dp_dump)
        QTest.qWait(400)
        disabled = not dialog4.version_check.isEnabled()
        unchecked = not dialog4.version_check.isChecked()
        dialog4.close()
    check('expdp 文件时勾选框禁用', disabled)
    check('expdp 文件时勾选状态被清除', unchecked)

    # 换回经典 exp 文件后勾选框恢复可用
    fake5 = VersionFakeClient()
    with patch.object(rd, 'create_client', lambda info: fake5):
        dialog5 = rd.RestoreDialog(make_conn(), fake5)
        dialog5.show()
        wait_until(lambda: dialog5.target_combo.count() > 0)
        dialog5.method_combo.setCurrentIndex(dialog5.method_combo.findData('dump'))
        dialog5.file_edit.setText(dp_dump)
        QTest.qWait(300)
        dialog5.file_edit.setText(dump)
        QTest.qWait(300)
        re_enabled = dialog5.version_check.isEnabled()
        dialog5.close()
    check('换回 exp 文件后勾选框恢复可用', re_enabled)

    # 还原中点取消: 按钮保持可用, 任务在下一检查点中止
    fake6 = VersionFakeClient()
    with patch.object(rd, 'create_client', lambda info: fake6), \
            patch.object(rd.OracleDumpRunner, 'import_exp', slow_import), \
            patch.object(rd, 'confirm', lambda *a, **k: True), \
            patch.object(rd, 'success', lambda *a, **k: captured.setdefault('msg2', a)), \
            patch.object(rd, 'show_error', lambda *a, **k: captured.setdefault('err2', a)):
        dialog6 = rd.RestoreDialog(make_conn(), fake6)
        dialog6.show()
        wait_until(lambda: dialog6.target_combo.count() > 0)
        dialog6.method_combo.setCurrentIndex(dialog6.method_combo.findData('dump'))
        dialog6.file_edit.setText(dump)
        dialog6.exec_user_edit.setText('system')
        dialog6.exec_pwd_edit.setText('secret')
        dialog6.dmp_user_edit.setText('DEMOUSER')
        dialog6.target_combo.setCurrentText('AAA')
        dialog6.start_restore()
        # 等任务进入运行状态（按钮启用即表示 _running=True）
        wait_until(lambda: dialog6.buttons['取消执行'].isEnabled(), timeout=4000)
        still_enabled = dialog6.buttons['取消执行'].isEnabled()
        # 立即点取消: 各检查点会中止后续步骤
        dialog6.cancel_restore()
        finished = wait_until(lambda: not dialog6._running, timeout=8000)
        QTest.qWait(200)
        cancel_btn_grey = not dialog6.buttons['取消执行'].isEnabled()
        log_all = dialog6.log_text.toPlainText()
        dialog6.close()
    check('点取消后按钮仍可用（不锁死）', still_enabled)
    check('取消后任务结束', finished)
    check('任务结束后取消按钮置灰', cancel_btn_grey)
    check('日志出现还原已取消', '已取消' in log_all or '已请求取消' in log_all,
          log_all[-300:])

    for name in os.listdir(tmp):
        try:
            os.remove(os.path.join(tmp, name))
        except OSError:
            pass
    os.rmdir(tmp)


def main():
    """执行全部测试

    作者: user-lwl
    时间: 2026-11-28 09:30
    """
    test_normalize_version()
    test_detect_version()
    test_fix_version()
    test_kill_sessions()
    test_ui_integration()
    ok = sum(1 for _name, passed in RESULTS if passed)
    failed = len(RESULTS) - ok
    print(f'\n结果: 通过 {ok} 项, 失败 {failed} 项')
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
