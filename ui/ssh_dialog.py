# -*- coding: utf-8 -*-
"""
SSH / SFTP 传输设置对话框

Oracle 数据库不在本机时, 数据泵只能把 dump 写在服务器端, 程序需要通过
SSH/SFTP 把文件搬回本地（备份）或先上传到服务器（还原）。本对话框用于
补充/测试 SSH 账号, 并提供 ensure_ssh_settings 供备份、还原、定时任务复用。

作者: user-lwl
时间: 2026-11-27 08:32
"""

from PyQt5.QtWidgets import (QLineEdit, QSpinBox, QWidget, QVBoxLayout,
                             QHBoxLayout, QLabel)
from PyQt5.QtCore import Qt

from core.remote_transfer import DEFAULT_SSH_PORT, SftpTransfer, ssh_settings
from core.task_runner import TaskRunner
from ui.dialog_base import StyledDialog
from ui.msgbox import info, error as show_error, warning


class SshSettingsDialog(StyledDialog):
    """SSH/SFTP 传输设置对话框"""

    def __init__(self, parent=None, conn_info=None):
        super().__init__(parent, title="SSH 传输设置", width=460)
        self.conn_info = dict(conn_info or {})
        self.runner = TaskRunner(self)
        self.init_ui()

    def init_ui(self):
        """初始化对话框布局

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        db_host = self.conn_info.get('host') or ''
        self.add_header(
            "SSH / SFTP 传输",
            f"数据库主机: {db_host}    "
            "Oracle 数据泵的 dump 只能写在数据库服务器上, 跨机器备份/还原时"
            "需要用 SSH 账号在本地与服务器之间搬运文件。")

        form = QVBoxLayout()
        form.setSpacing(8)

        self.host_edit = QLineEdit()
        self.host_edit.setPlaceholderText("SSH 主机（一般与数据库主机相同）")
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(DEFAULT_SSH_PORT)
        self.port_spin.setFixedWidth(80)

        host_port = QWidget()
        host_layout = QHBoxLayout(host_port)
        host_layout.setContentsMargins(0, 0, 0, 0)
        host_layout.setSpacing(6)
        host_layout.addWidget(self.host_edit, 1)
        host_layout.addWidget(QLabel(":"))
        host_layout.addWidget(self.port_spin)
        form.addWidget(self._row("SSH 主机", host_port))

        self.user_edit = QLineEdit()
        self.user_edit.setPlaceholderText("Linux/Unix 登录用户, 例如 oracle")
        form.addWidget(self._row("SSH 用户", self.user_edit))

        self.pwd_edit = QLineEdit()
        self.pwd_edit.setEchoMode(QLineEdit.Password)
        self.pwd_edit.setPlaceholderText("SSH 密码（加密保存）")
        form.addWidget(self._row("SSH 密码", self.pwd_edit))

        hint = QLabel(
            "要求: 该账号能 SSH 登录数据库服务器, 并且对 DATA_PUMP_DIR 指向的目录"
            "可读（备份取回）和可写（还原上传）。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #9ca3af; font-size: 11px;")
        form.addWidget(hint)

        self._root_layout.addLayout(form)
        self._root_layout.addStretch()

        self.buttons = self.add_button_row(
            [("保存", self.validate_and_accept, "primaryBtn", True),
             ("取消", self.reject, "", False)],
            left_buttons=[("测试连接", self.test_connection, "")],
        )

        # 回填已保存的 SSH 配置
        saved = ssh_settings(self.conn_info) or {}
        self.host_edit.setText(saved.get('host') or db_host)
        self.port_spin.setValue(int(saved.get('port') or DEFAULT_SSH_PORT))
        self.user_edit.setText(saved.get('username') or '')
        self.pwd_edit.setText(saved.get('password') or '')

    def _row(self, label_text, widget):
        """构建表单行（标签右对齐固定宽度）

        参数:
            label_text: 标签文本
            widget: 输入控件

        返回:
            QWidget: 行容器

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        label = QLabel(label_text)
        label.setFixedWidth(64)
        label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        label.setStyleSheet("color: #4b5563;")

        layout.addWidget(label)
        layout.addWidget(widget, 1)
        return row

    def get_settings(self):
        """读取界面上的 SSH 配置

        返回:
            dict: {host, port, username, password}

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        return {
            'host': self.host_edit.text().strip(),
            'port': self.port_spin.value(),
            'username': self.user_edit.text().strip(),
            'password': self.pwd_edit.text(),
        }

    def test_connection(self):
        """在后台测试 SSH 登录（避免界面卡顿）

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        settings = self.get_settings()
        if not settings['host'] or not settings['username']:
            warning(self, "输入错误", "请填写 SSH 主机与用户名")
            return

        btn = self.buttons.get("测试连接")
        if btn:
            btn.setEnabled(False)
            btn.setText("测试中...")

        def _work(progress_cb, message_cb):
            client = SftpTransfer(**settings)
            ok, message = client.connect()
            if ok:
                client.close()
            return ok, message

        def _done(result, error):
            if btn:
                btn.setEnabled(True)
                btn.setText("测试连接")
            if error:
                show_error(self, "测试失败", error)
                return
            ok, message = result if isinstance(result, tuple) else (False, str(result))
            if ok:
                info(self, "测试成功", message)
            else:
                show_error(self, "测试失败", message)

        self.runner.run(_work, on_done=_done, name="test-ssh")

    def validate_and_accept(self):
        """校验必填项后关闭对话框

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        settings = self.get_settings()
        if not settings['host']:
            warning(self, "输入错误", "请填写 SSH 主机")
            return
        if not settings['username']:
            warning(self, "输入错误", "请填写 SSH 用户名")
            return
        if not settings['password']:
            warning(self, "输入错误", "请填写 SSH 密码（暂不支持密钥登录）")
            return
        self.accept()


def ensure_ssh_settings(parent, conn_info, config_manager=None, title_hint=''):
    """确保拿到可用的 SSH 配置

    已配置时直接返回; 未配置时弹出设置对话框, 保存后写回连接配置,
    这样定时任务等后台执行也能取到最新的 SSH 账号。

    参数:
        parent: 父窗口
        conn_info: 连接信息字典（可能含已保存的 ssh_* 字段）
        config_manager: 配置管理器（传入时会持久化）
        title_hint: 额外提示文本（可选）

    返回:
        dict: SSH 配置; 用户取消时返回 None

    作者: user-lwl
    时间: 2026-11-27 08:32
    """
    settings = ssh_settings(conn_info)
    if settings:
        return settings

    dialog = SshSettingsDialog(parent, conn_info)
    if dialog.exec_() != dialog.Accepted:
        return None

    settings = dialog.get_settings()

    # 回写到连接配置, 供后续备份/还原/定时任务复用
    conn_id = (conn_info or {}).get('id')
    if config_manager is not None and conn_id:
        saved_conn = config_manager.get_connection(conn_id)
        if saved_conn:
            saved_conn.update({
                'ssh_host': settings['host'],
                'ssh_port': settings['port'],
                'ssh_username': settings['username'],
                'ssh_password': settings['password'],
            })
            config_manager.save_connection(saved_conn)

    # 同步到本次使用的连接信息, 避免调用方再取一次配置
    conn_info.update({
        'ssh_host': settings['host'],
        'ssh_port': settings['port'],
        'ssh_username': settings['username'],
        'ssh_password': settings['password'],
    })
    return settings
