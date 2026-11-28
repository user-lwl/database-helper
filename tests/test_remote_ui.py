# -*- coding: utf-8 -*-
"""
远程场景界面校验测试（离屏运行）

覆盖:
    - 连接对话框保存/回填 SSH 配置
    - SQL Server 原生还原: 服务器端 .bak 路径不再被"本机文件不存在"拦住
    - Oracle 远程还原: 已配置 SSH 时直接开始；未配置时明确拦截
    - 定时任务: 远程 Oracle 未配置 SSH 时不允许保存

运行: python tests/test_remote_ui.py
作者: user-lwl
时间: 2026-11-27 08:32
"""

import os
import sys
import tempfile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtWidgets import QApplication

from ui import restore_dialog as restore_module
from ui import task_dialog as task_module
from ui.connection_dialog import ConnectionDialog
from ui.restore_dialog import RestoreDialog
from ui.task_dialog import TaskDialog

FAILED = []
APP = QApplication.instance() or QApplication([])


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


class FakeClient:
    """还原对话框需要的最小客户端"""

    def __init__(self, db_type):
        self.db_type = db_type

    def list_schemas(self):
        return ['SCOTT', 'DemoDb']

    def get_default_backup_dir(self):
        return 'C:\\Backup'

    def supports_database_ddl(self):
        return self.db_type == 'sqlserver'

    def supports_create_user(self):
        return self.db_type == 'oracle'


def test_connection_dialog_ssh():
    """连接对话框: SSH 高级选项默认折叠, 回填时不丢配置

    作者: user-lwl
    时间: 2026-11-27 11:25
    """
    dialog = ConnectionDialog(None)
    try:
        # 新建连接: SSH 属于高级选项, 默认收起, 避免干扰主流程
        check("SSH 高级选项默认收起", not dialog.ssh_toggle.isChecked())
        check("SSH 面板默认隐藏", dialog.ssh_panel.isHidden())
        check("SSH 折叠标题为高级选项",
              "高级选项" in dialog.ssh_toggle.text(), dialog.ssh_toggle.text())

        # 窗口高度必须跟随折叠状态: 展开撑高, 收起要缩回, 不能留下大片空白
        dialog.show()
        APP.processEvents()
        collapsed_height = dialog.height()

        dialog.ssh_toggle.setChecked(True)
        APP.processEvents()
        expanded_height = dialog.height()
        check("展开后 SSH 面板可见", dialog.ssh_panel.isVisibleTo(dialog))
        check("展开高级选项后窗口变高", expanded_height > collapsed_height,
              f"{collapsed_height} -> {expanded_height}")

        dialog.ssh_toggle.setChecked(False)
        APP.processEvents()
        restored_height = dialog.height()
        check("收起后 SSH 面板隐藏", dialog.ssh_panel.isHidden())
        check("收起高级选项后窗口缩回", restored_height == collapsed_height,
              f"收起 {collapsed_height}, 还原后 {restored_height}")

        info = {
            'id': 'c1', 'name': 'oracle-demo', 'db_type': 'oracle',
            'host': '10.0.0.9', 'port': 1521, 'sid': 'ORCL',
            'username': 'system', 'password': 'pwd',
            'ssh_host': '10.0.0.9', 'ssh_port': 2222,
            'ssh_username': 'oracle', 'ssh_password': 'sshpwd',
        }
        dialog.set_connection_info(info)
        result = dialog.get_connection_info()
        check("回填 SSH 主机", result.get('ssh_host') == '10.0.0.9', f"{result.get('ssh_host')}")
        check("回填 SSH 端口", result.get('ssh_port') == 2222, f"{result.get('ssh_port')}")
        check("回填 SSH 用户", result.get('ssh_username') == 'oracle')
        check("回填 SSH 密码", result.get('ssh_password') == 'sshpwd')
        # 已配置过 SSH 的连接必须自动展开, 否则用户看不到已有配置
        check("已有 SSH 配置时自动展开", dialog.ssh_toggle.isChecked())
        check("自动展开后面板可见", dialog.ssh_panel.isVisibleTo(dialog))
    finally:
        dialog.reject()

    # 非 Oracle 类型不需要远程数据泵, 折叠入口整体隐藏
    other = ConnectionDialog(None)
    try:
        other.type_combo.setCurrentIndex(
            other.type_combo.findData('mysql'))
        check("非 Oracle 隐藏 SSH 高级选项", other.ssh_toggle.isHidden())
        check("非 Oracle 隐藏 SSH 面板", other.ssh_panel.isHidden())
    finally:
        other.reject()


def _prepare_restore(dialog, file_path, target):
    """把还原对话框填成可直接开始的状态

    参数:
        dialog: RestoreDialog 实例
        file_path: 备份文件路径
        target: 目标库/用户
    """
    dialog.file_edit.setText(file_path)
    dialog.target_combo.setEditText(target)
    # 后台任务不真正执行, 只记录是否进入执行阶段
    dialog.runner.run = lambda *args, **kwargs: None


def test_sqlserver_native_remote_path():
    """SQL Server 原生还原: 允许服务器端路径"""
    warnings = []
    confirmations = []
    conn_info = {'db_type': 'sqlserver', 'host': '10.0.0.8', 'port': 1433,
                 'database': 'DemoDb', 'username': 'sa', 'password': 'p'}
    original_warning = restore_module.warning
    original_confirm = restore_module.confirm
    restore_module.warning = lambda *args, **kwargs: warnings.append(args)
    restore_module.confirm = lambda *args, **kwargs: (confirmations.append(args) or True)
    dialog = RestoreDialog(conn_info, FakeClient('sqlserver'))
    try:
        method_values = [dialog.method_combo.itemData(i)
                         for i in range(dialog.method_combo.count())]
        check("SQL Server 还原方式只含原生备份", method_values == ['native'],
              f"{method_values}")

        # 故意使用本机不存在的服务器路径
        bak_path = 'D:\\Backup\\remote_demo.bak'
        _prepare_restore(dialog, bak_path, 'DemoDb')
        dialog.start_restore()
        check("服务器端 .bak 路径被接受", not warnings, f"{warnings}")
        check("还原进入执行阶段", confirmations and dialog._running)
    finally:
        restore_module.warning = original_warning
        restore_module.confirm = original_confirm
        dialog.reject()


def test_oracle_remote_restore_ssh():
    """Oracle 远程还原: 有 SSH 配置时不弹设置窗, 无配置时拦截"""
    work_dir = tempfile.mkdtemp(prefix='dbhelper_ui_')
    dump_path = os.path.join(work_dir, 'demo.dmp')
    with open(dump_path, 'wb') as handle:
        handle.write(b'not a real dump, just detect header')

    # 场景一: 已配置 SSH, 直接进入执行
    conn_info = {'db_type': 'oracle', 'host': '10.0.0.9', 'port': 1521,
                 'sid': 'ORCL', 'username': 'system', 'password': 'p',
                 'ssh_host': '10.0.0.9', 'ssh_port': 22,
                 'ssh_username': 'oracle', 'ssh_password': 'sshpwd'}
    warnings = []
    original_warning = restore_module.warning
    original_confirm = restore_module.confirm
    restore_module.warning = lambda *args, **kwargs: warnings.append(args)
    restore_module.confirm = lambda *args, **kwargs: True

    dialog = RestoreDialog(conn_info, FakeClient('oracle'))
    try:
        _prepare_restore(dialog, dump_path, 'SCOTT')
        dialog.exec_user_edit.setText('system')
        dialog.exec_pwd_edit.setText('p')
        dialog.start_restore()
        check("Oracle 远程还原已配置 SSH 时可开始",
              not warnings and dialog._running, f"{warnings}")
    finally:
        dialog.reject()

    # 场景二: 未配置 SSH, 应被拦下
    conn_no_ssh = {k: v for k, v in conn_info.items() if not k.startswith('ssh_')}
    warnings.clear()
    original_ensure = restore_module.ensure_ssh_settings
    restore_module.ensure_ssh_settings = lambda *args, **kwargs: None
    dialog = RestoreDialog(conn_no_ssh, FakeClient('oracle'))
    try:
        _prepare_restore(dialog, dump_path, 'SCOTT')
        dialog.exec_user_edit.setText('system')
        dialog.exec_pwd_edit.setText('p')
        dialog.start_restore()
        messages = ' '.join(str(item) for item in warnings)
        check("Oracle 远程还原未配置 SSH 时拦截并提示",
              warnings and 'SSH' in messages, messages)
        check("Oracle 远程还原未配置 SSH 时不执行", not dialog._running)
    finally:
        restore_module.ensure_ssh_settings = original_ensure
        restore_module.warning = original_warning
        restore_module.confirm = original_confirm
        dialog.reject()


def test_task_dialog_remote_oracle():
    """定时任务: 远程 Oracle 需要 SSH 配置"""
    warnings = []
    original_warning = task_module.warning
    original_ensure = task_module.ensure_ssh_settings
    task_module.warning = lambda *args, **kwargs: warnings.append(args)
    try:
        # 未配置 SSH 且用户取消设置 -> 不允许保存
        task_module.ensure_ssh_settings = lambda *args, **kwargs: None
        conn = {'id': 'c2', 'db_type': 'oracle', 'host': '10.0.0.9', 'port': 1521,
                'sid': 'ORCL', 'username': 'system', 'password': 'p'}
        dialog = TaskDialog(conn, None)
        try:
            dialog.schema_combo.setEditText('SCOTT')
            # 只有 expdp 方式才需要 SSH; 显式切到数据泵验证拦截
            index = dialog.method_combo.findData('dump')
            if index >= 0:
                dialog.method_combo.setCurrentIndex(index)
            dialog.schedule_type_combo.setCurrentIndex(1)
            dialog.name_edit.setText('远程备份')
            dialog.validate_and_accept()
            messages = ' '.join(str(item) for item in warnings)
            check("expdp 远程任务未配置 SSH 时拦截",
                  index >= 0 and warnings and 'SSH' in messages, messages)
            check("expdp 远程任务未配置 SSH 时不关闭对话框",
                  dialog.result() != dialog.Accepted)
        finally:
            dialog.reject()

        # 有 exp 时默认方式不需要 SSH, 未配置也能保存
        warnings.clear()
        from core import oracle_tools
        if oracle_tools.tool_available('exp')[0]:
            dialog = TaskDialog(conn, None)
            try:
                dialog.schema_combo.setEditText('SCOTT')
                dialog.schedule_type_combo.setCurrentIndex(1)
                dialog.name_edit.setText('远程备份')
                dialog.validate_and_accept()
                check("exp 方式无需 SSH 即可保存任务",
                      not warnings and dialog.result() == dialog.Accepted, f"{warnings}")
            finally:
                dialog.reject()

        # 已配置 SSH -> 允许保存
        warnings.clear()
        task_module.ensure_ssh_settings = lambda *args, **kwargs: {
            'host': '10.0.0.9', 'port': 22, 'username': 'oracle', 'password': 'p'}
        conn_ssh = dict(conn)
        conn_ssh.update({'ssh_host': '10.0.0.9', 'ssh_port': 22,
                         'ssh_username': 'oracle', 'ssh_password': 'p'})
        dialog = TaskDialog(conn_ssh, None)
        try:
            dialog.schema_combo.setEditText('SCOTT')
            index = dialog.method_combo.findData('dump')
            if index >= 0:
                dialog.method_combo.setCurrentIndex(index)
            dialog.schedule_type_combo.setCurrentIndex(1)
            dialog.name_edit.setText('远程备份')
            dialog.validate_and_accept()
            check("expdp 远程任务已配置 SSH 时可保存",
                  not warnings and dialog.result() == dialog.Accepted, f"{warnings}")
        finally:
            dialog.reject()
    finally:
        task_module.warning = original_warning
        task_module.ensure_ssh_settings = original_ensure


def test_backup_dialog_remote_dump():
    """备份对话框: 远程 Oracle 走 DATA_PUMP_DIR + SFTP 取回"""
    from ui import backup_dialog as backup_module

    conn_info = {'id': 'c3', 'db_type': 'oracle', 'host': '10.0.0.9', 'port': 1521,
                 'sid': 'ORCL', 'username': 'system', 'password': 'p',
                 'ssh_host': '10.0.0.9', 'ssh_port': 22,
                 'ssh_username': 'oracle', 'ssh_password': 'sshpwd'}

    class FakeDumpClient:
        """假数据库客户端"""

        def connect(self):
            return True, 'ok'

        def close(self):
            pass

    class FakeDumpRunner:
        """假数据泵执行器"""

        def set_output_callback(self, callback):
            pass

        def set_error_callback(self, callback):
            pass

        def backup(self, *args, **kwargs):
            return True

    captured = {}
    original = {
        'create_client': backup_module.create_client,
        'stage_for_remote_export': backup_module.stage_for_remote_export,
        'fetch_remote_export': backup_module.fetch_remote_export,
    }
    backup_module.create_client = lambda info: FakeDumpClient()
    backup_module.stage_for_remote_export = (
        lambda client, output, log=None: ('DATA_PUMP_DIR', 'demo.dmp', '/u01/dpdump', ''))
    backup_module.fetch_remote_export = (
        lambda server_dir, dump_name, local_path, ssh, log=None:
        (captured.update({'server_dir': server_dir, 'dump_name': dump_name,
                          'local_path': local_path, 'ssh': ssh}) or (True, '取回成功')))

    dialog = None
    try:
        dialog = backup_module.BackupDialog(conn_info, FakeClient('oracle'))
        dialog.dump_runner = FakeDumpRunner()
        dialog.exec_user_edit.setText('system')
        dialog.exec_pwd_edit.setText('p')
        dialog.schema_combo.setEditText('SCOTT')

        dialog.runner.run = lambda work, **kwargs: captured.setdefault('work', work)
        dialog.run_dump_backup('SCOTT', None, 'D:\\bak\\remote.dmp')
        ok, message = captured['work'](lambda *a: None, lambda *a: None)
        check("远程备份执行成功", ok, message)
        check("远程备份走服务器目录",
              captured.get('server_dir') == '/u01/dpdump'
              and captured.get('dump_name') == 'demo.dmp', f"{captured}")
        check("远程备份取回使用配置的 SSH",
              (captured.get('ssh') or {}).get('username') == 'oracle', f"{captured.get('ssh')}")
    finally:
        backup_module.create_client = original['create_client']
        backup_module.stage_for_remote_export = original['stage_for_remote_export']
        backup_module.fetch_remote_export = original['fetch_remote_export']
        if dialog is not None:
            dialog.reject()


def test_ssh_settings_dialog():
    """SSH 设置对话框: 回填、校验与保存取值"""
    from ui import ssh_dialog as ssh_module

    dialog = ssh_module.SshSettingsDialog(None, {
        'db_type': 'oracle', 'host': '10.0.0.9',
        'ssh_host': '10.0.0.9', 'ssh_port': 2222,
        'ssh_username': 'oracle', 'ssh_password': 'sshpwd'})
    try:
        settings = dialog.get_settings()
        check("SSH 对话框回填主机", settings['host'] == '10.0.0.9', f"{settings}")
        check("SSH 对话框回填端口", settings['port'] == 2222, f"{settings}")
        check("SSH 对话框回填用户", settings['username'] == 'oracle', f"{settings}")
        check("SSH 对话框按钮齐全",
              '测试连接' in dialog.buttons and '保存' in dialog.buttons,
              f"{list(dialog.buttons)}")

        # 密码为空时不应通过校验
        warnings = []
        original_warning = ssh_module.warning
        ssh_module.warning = lambda *args, **kwargs: warnings.append(args)
        dialog.pwd_edit.setText('')
        dialog.validate_and_accept()
        check("SSH 密码为空时拦截", warnings and dialog.result() != dialog.Accepted,
              f"{warnings}")

        # 已配置 SSH 时 ensure 不再弹窗
        ssh_module.warning = original_warning
        conn = {'db_type': 'oracle', 'host': '10.0.0.9',
                'ssh_host': '10.0.0.9', 'ssh_port': 22,
                'ssh_username': 'oracle', 'ssh_password': 'p'}
        ensured = ssh_module.ensure_ssh_settings(None, conn)
        check("已配置 SSH 时直接返回配置", ensured and ensured['username'] == 'oracle',
              f"{ensured}")
    finally:
        dialog.reject()


def test_oracle_adaptive_ui():
    """Oracle 自适应界面: 有 exp 优先 exp, 还原按文件格式选 imp/impdp"""
    from core import oracle_tools
    from ui import backup_dialog as backup_module

    conn = {'id': 'c9', 'db_type': 'oracle', 'host': '10.0.0.9', 'port': 1521,
            'sid': 'ORCL', 'username': 'system', 'password': 'p',
            'ssh_host': '10.0.0.9', 'ssh_port': 22,
            'ssh_username': 'oracle', 'ssh_password': 'p'}

    # 备份对话框: 方式列表与默认值
    dialog = backup_module.BackupDialog(conn, FakeClient('oracle'))
    try:
        methods = [dialog.method_combo.itemData(i)
                   for i in range(dialog.method_combo.count())]
        exp_ok = oracle_tools.tool_available('exp')[0]
        expected = ['exp', 'dump'] if exp_ok else ['dump']
        check("Oracle 备份方式按 exp 能力生成", methods == expected, f"{methods}")
        check("Oracle 备份方式可切换", dialog.method_combo.isEnabled())
        check("展示 Oracle 工具状态",
              dialog.tool_label is not None and 'exp' in dialog.tool_label.text(),
              dialog.tool_label.text() if dialog.tool_label else 'None')
        check("默认输出为 dmp 后缀",
              dialog.output_row.preview_name().lower().endswith('.dmp'),
              dialog.output_row.preview_name())

        if 'exp' in methods:
            dialog.method_combo.setCurrentIndex(methods.index('exp'))
            check("exp 提示不需要目录对象与 SSH",
                  '不需要目录对象' in dialog.dump_hint.text(),
                  dialog.dump_hint.text())
    finally:
        dialog.reject()

    # 还原对话框: 缺少 imp 时拦截
    work_dir = tempfile.mkdtemp(prefix='dbhelper_exp_ui_')
    exp_dump = os.path.join(work_dir, 'legacy.dmp')
    with open(exp_dump, 'wb') as handle:
        handle.write(b'EXPORT:V11.02.00 fake dump header')

    warnings = []
    original_warning = restore_module.warning
    original_confirm = restore_module.confirm
    original_tool_for = restore_module.oracle_tools.restore_tool_for
    restore_module.warning = lambda *args, **kwargs: warnings.append(args)
    restore_module.confirm = lambda *args, **kwargs: True
    restore_module.oracle_tools.restore_tool_for = (
        lambda kind: ('imp', False, '需要 imp（测试用提示）'))
    called = {'ssh': 0}
    original_ensure = restore_module.ensure_ssh_settings
    dialog = RestoreDialog(conn, FakeClient('oracle'))
    try:
        _prepare_restore(dialog, exp_dump, 'SCOTT')
        dialog.exec_user_edit.setText('system')
        dialog.exec_pwd_edit.setText('p')
        dialog.dmp_user_edit.setText('SCOTT')

        # 场景一: 本机缺 imp, 应拦下
        dialog.start_restore()
        messages = ' '.join(str(item) for item in warnings)
        check("缺少 imp 时拦截并提示", warnings and '需要 imp' in messages, messages)
        check("缺少 imp 时不开始执行", not dialog._running)

        # 场景二: 工具齐全 + 远程库, 经典 exp 文件不需要 SSH 上传
        warnings.clear()
        restore_module.oracle_tools.restore_tool_for = original_tool_for
        restore_module.ensure_ssh_settings = lambda *a, **k: called.update(
            {'ssh': called['ssh'] + 1}) or {}
        dialog.start_restore()
        check("exp 文件还原不要求 SSH", called['ssh'] == 0, f"{called}")
        check("exp 文件可进入执行阶段", dialog._running)
    finally:
        restore_module.ensure_ssh_settings = original_ensure
        restore_module.oracle_tools.restore_tool_for = original_tool_for
        restore_module.warning = original_warning
        restore_module.confirm = original_confirm
        dialog.reject()


def main():
    """执行全部界面校验"""
    test_connection_dialog_ssh()
    test_sqlserver_native_remote_path()
    test_oracle_remote_restore_ssh()
    test_task_dialog_remote_oracle()
    test_backup_dialog_remote_dump()
    test_ssh_settings_dialog()
    test_oracle_adaptive_ui()

    print("=" * 50)
    if FAILED:
        print(f"失败 {len(FAILED)} 项: {', '.join(FAILED)}")
        sys.exit(1)
    print("全部通过")
    sys.exit(0)


if __name__ == '__main__':
    main()
