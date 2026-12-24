# -*- coding: utf-8 -*-
"""
数据库连接配置对话框
支持 Oracle / MySQL / SQL Server 三种类型, 类型切换时联动端口、库名、实例名等字段。
作者: user-lwl
时间: 2026-11-22 19:25
"""

from PyQt5.QtWidgets import (QLineEdit, QCheckBox, QComboBox, QSpinBox, QWidget,
                             QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                             QToolButton)
from PyQt5.QtCore import Qt

from core.db_client import (DB_ORACLE, DB_MYSQL, DB_SQLSERVER, DB_TYPE_LABELS,
                            DEFAULT_PORTS, create_client, is_password_expired_error)
from core.task_runner import TaskRunner
from ui.dialog_base import StyledDialog
from ui.msgbox import info, error as show_error, warning
from ui.widgets import make_form_row


class ConnectionDialog(StyledDialog):
    """数据库连接配置对话框

    根据所选数据库类型动态显示/隐藏对应字段, 并提供连接测试。
    """

    def __init__(self, parent=None, connection_info=None):
        super().__init__(parent, title="新建连接", width=440)
        self.connection_info = {}
        self.original_id = None
        self.runner = TaskRunner(self)
        self.init_ui()

        if connection_info:
            self.set_connection_info(connection_info)

    def init_ui(self):
        """初始化对话框布局"""
        self.add_header("连接信息", "选择数据库类型并填写连接参数, 可先测试连接")

        form = QVBoxLayout()
        form.setSpacing(8)

        # 连接名称
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("便于识别的连接名称")
        form.addWidget(self._row("连接名称", self.name_edit))

        # 数据库类型
        self.type_combo = QComboBox()
        for db_type in (DB_ORACLE, DB_MYSQL, DB_SQLSERVER):
            self.type_combo.addItem(DB_TYPE_LABELS[db_type], db_type)
        self.type_combo.currentIndexChanged.connect(self.on_type_changed)
        form.addWidget(self._row("数据库类型", self.type_combo))

        # 主机 + 端口（同一行）
        host_port_row = QWidget()
        host_port_layout = QHBoxLayout(host_port_row)
        host_port_layout.setContentsMargins(0, 0, 0, 0)
        host_port_layout.setSpacing(6)

        self.host_edit = QLineEdit()
        self.host_edit.setPlaceholderText("主机地址")
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(1521)
        self.port_spin.setFixedWidth(80)

        host_port_layout.addWidget(self.host_edit, 1)
        host_port_layout.addWidget(QLabel(":"))
        host_port_layout.addWidget(self.port_spin)
        form.addWidget(self._row("主机/端口", host_port_row))

        # SID / 服务名（Oracle）
        self.sid_edit = QLineEdit()
        self.sid_edit.setPlaceholderText("服务名或 SID, 例如 ORCL / XE")
        self.sid_edit.setToolTip(
            "直接填写服务名或 SID 即可，按 主机:端口/服务名 直连；\n"
            "无需安装/配置 Oracle 客户端，也不依赖 tnsnames.ora")
        self.sid_row = self._row("SID/服务", self.sid_edit)
        form.addWidget(self.sid_row)

        # 数据库名（MySQL / SQL Server）
        self.database_edit = QLineEdit()
        self.database_edit.setPlaceholderText("可选, 默认可为空")
        self.database_row = self._row("数据库", self.database_edit)
        form.addWidget(self.database_row)

        # 实例名（SQL Server）
        self.instance_edit = QLineEdit()
        self.instance_edit.setPlaceholderText("可选, 如 SQLEXPRESS")
        self.instance_row = self._row("实例名", self.instance_edit)
        form.addWidget(self.instance_row)

        # 用户名
        self.username_edit = QLineEdit()
        self.username_edit.setPlaceholderText("数据库用户名")
        form.addWidget(self._row("用户名", self.username_edit))

        # 密码
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.password_edit.setPlaceholderText("数据库密码")
        form.addWidget(self._row("密码", self.password_edit))

        # SQL Server Windows 身份验证
        self.windows_auth_check = QCheckBox("使用 Windows 身份验证")
        self.windows_auth_check.toggled.connect(self.on_windows_auth_changed)
        auth_wrap = QWidget()
        auth_layout = QHBoxLayout(auth_wrap)
        auth_layout.setContentsMargins(70, 0, 0, 0)
        auth_layout.addWidget(self.windows_auth_check)
        auth_layout.addStretch()
        self.auth_row = auth_wrap
        form.addWidget(auth_wrap)

        # 保存密码
        self.save_password_check = QCheckBox("保存密码（加密存储）")
        self.save_password_check.setChecked(True)
        save_wrap = QWidget()
        save_layout = QHBoxLayout(save_wrap)
        save_layout.setContentsMargins(70, 0, 0, 0)
        save_layout.addWidget(self.save_password_check)
        save_layout.addStretch()
        form.addWidget(save_wrap)

        # 远程文件传输（SSH/SFTP）: Oracle 数据泵只能在服务器端生成 dump,
        # 跨机器使用时必须有人把文件搬来搬去, 这里保存 SSH 账号供备份/还原使用。
        # 绝大多数场景数据库就在本机、或直接走 exp 落本地文件, 用不到 SSH,
        # 因此收进"高级选项"折叠区, 默认收起, 需要时点击展开, 避免干扰主流程。
        self.ssh_toggle = QToolButton()
        self.ssh_toggle.setText("高级选项：SSH/SFTP 远程传输")
        self.ssh_toggle.setCheckable(True)
        self.ssh_toggle.setChecked(False)
        self.ssh_toggle.setArrowType(Qt.RightArrow)
        self.ssh_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.ssh_toggle.setAutoRaise(True)
        self.ssh_toggle.setCursor(Qt.PointingHandCursor)
        # 左内边距与表单标签列对齐(标签宽 64), 避免箭头悬在对话框最左侧
        self.ssh_toggle.setStyleSheet(
            "QToolButton { border: none; background: transparent; color: #4b5563;"
            " font-size: 12px; padding: 4px 0 4px 64px; text-align: left; }"
            "QToolButton:hover { color: #2563eb; }")
        self.ssh_toggle.toggled.connect(self.toggle_ssh_panel)
        form.addWidget(self.ssh_toggle)

        # 折叠面板: 未展开时整块隐藏, 里面的控件仍保留已填内容
        self.ssh_panel = QWidget()
        ssh_layout = QVBoxLayout(self.ssh_panel)
        ssh_layout.setContentsMargins(0, 0, 0, 0)
        ssh_layout.setSpacing(8)

        self.ssh_hint = QLabel(
            "Oracle 数据库不在本机时: dump 文件只会生成在数据库服务器上, "
            "程序通过 SSH/SFTP 自动上传/下载。仅 Oracle 数据泵需要配置。")
        self.ssh_hint.setWordWrap(True)
        self.ssh_hint.setStyleSheet("color: #9ca3af; font-size: 11px;")
        ssh_layout.addWidget(self.ssh_hint)

        self.ssh_host_edit = QLineEdit()
        self.ssh_host_edit.setPlaceholderText("留空表示不使用远程传输（默认与数据库主机相同）")
        self.ssh_port_spin = QSpinBox()
        self.ssh_port_spin.setRange(1, 65535)
        self.ssh_port_spin.setValue(22)
        self.ssh_port_spin.setFixedWidth(80)
        self.ssh_host_row = self._host_port_row(self.ssh_host_edit, self.ssh_port_spin)
        ssh_layout.addWidget(self.ssh_host_row)

        self.ssh_user_edit = QLineEdit()
        self.ssh_user_edit.setPlaceholderText("Linux/Unix 登录用户, 例如 oracle")
        self.ssh_user_row = self._row("SSH 用户", self.ssh_user_edit)
        ssh_layout.addWidget(self.ssh_user_row)

        self.ssh_pwd_edit = QLineEdit()
        self.ssh_pwd_edit.setEchoMode(QLineEdit.Password)
        self.ssh_pwd_edit.setPlaceholderText("SSH 密码（加密保存）")
        self.ssh_pwd_row = self._row("SSH 密码", self.ssh_pwd_edit)
        ssh_layout.addWidget(self.ssh_pwd_row)

        self.ssh_panel.setVisible(False)
        form.addWidget(self.ssh_panel)

        self._root_layout.addLayout(form)
        self._root_layout.addStretch()

        # 按钮区
        self.buttons = self.add_button_row(
            [
                ("保存", self.validate_and_accept, "primaryBtn", True),
                ("取消", self.reject, "", False),
            ],
            left_buttons=[
                ("测试连接", self.test_connection, ""),
            ],
        )

        # 初始化类型联动
        self.on_type_changed()

    def _row(self, label_text, widget):
        """构建表单行（标签固定宽度右对齐）

        参数:
            label_text: 标签文本
            widget: 输入控件或行容器

        返回:
            QWidget: 行容器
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

    def _host_port_row(self, host_widget, port_widget):
        """构建"主机 + 端口"表单行

        参数:
            host_widget: 主机输入框
            port_widget: 端口输入框

        返回:
            QWidget: 行容器

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(host_widget, 1)
        layout.addWidget(QLabel(":"))
        layout.addWidget(port_widget)
        return self._row("SSH 主机", container)

    def current_db_type(self):
        """获取当前选择的数据库类型

        返回:
            str: oracle / mysql / sqlserver
        """
        return self.type_combo.currentData() or DB_ORACLE

    def on_type_changed(self):
        """数据库类型切换: 联动端口默认值、字段可见性与认证方式"""
        db_type = self.current_db_type()

        # 端口跟随类型（用户未自定义时直接切到默认端口）
        current_port = self.port_spin.value()
        previous_defaults = set(DEFAULT_PORTS.values())
        if current_port in previous_defaults:
            self.port_spin.setValue(DEFAULT_PORTS.get(db_type, 1521))

        is_oracle = db_type == DB_ORACLE
        is_sqlserver = db_type == DB_SQLSERVER

        self.sid_row.setVisible(is_oracle)
        self.database_row.setVisible(not is_oracle)
        self.instance_row.setVisible(is_sqlserver)
        self.auth_row.setVisible(is_sqlserver)

        # SSH/SFTP 仅 Oracle 数据泵需要: 其它类型连"高级选项"入口一起隐藏
        self.ssh_toggle.setVisible(is_oracle)
        self.ssh_panel.setVisible(is_oracle and self.ssh_toggle.isChecked())

        if not is_sqlserver:
            self.windows_auth_check.setChecked(False)

        self.on_windows_auth_changed(self.windows_auth_check.isChecked())
        self._fit_height()

    def _fit_height(self):
        """按当前可见内容重新贴合窗口高度

        展开/收起高级选项、切换数据库类型都会增减可见行数:
        Qt 只在内容变多时自动撑大窗口, 内容变少时不会主动缩回,
        这里按内容重新计算高度(超出屏幕时滚动, 按钮始终可见),
        避免收起后底部留一大块空白。

        作者: user-lwl
        时间: 2026-11-27 11:35
        """
        self.fit_to_content()

    def toggle_ssh_panel(self, expanded):
        """展开/收起"高级选项"里的 SSH/SFTP 配置

        默认收起: 数据库在本机或走经典 exp 时完全用不到 SSH,
        展开后才显示主机/用户/密码, 收起时已填内容仍然保留并照常保存。

        参数:
            expanded: True 展开, False 收起

        作者: user-lwl
        时间: 2026-11-27 11:20
        """
        self.ssh_toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
        # 非 Oracle 类型不提供远程传输, 即使误展开也不应露出面板
        self.ssh_panel.setVisible(bool(expanded)
                                  and self.current_db_type() == DB_ORACLE)
        self._fit_height()

    def on_windows_auth_changed(self, checked):
        """Windows 身份验证切换: 启用/禁用账号密码输入

        参数:
            checked: 是否勾选 Windows 身份验证
        """
        enabled = not checked
        self.username_edit.setEnabled(enabled)
        self.password_edit.setEnabled(enabled)
        self.save_password_check.setEnabled(enabled)

    def test_connection(self):
        """在后台线程测试连接（避免界面卡顿）

        若 Oracle 返回密码已过期（ORA-28001）, 先引导用户修改密码,
        再用新密码重测; 修改成功后新密码自动填入密码框。
        """
        if not self._validate_basic():
            return

        conn_info = self.get_connection_info()
        test_btn = self.buttons.get("测试连接")
        if test_btn:
            test_btn.setEnabled(False)
            test_btn.setText("测试中...")

        def _work(progress_cb, message_cb):
            return create_client(conn_info).test_connection(conn_info)

        def _done(result, error):
            if test_btn:
                test_btn.setEnabled(True)
                test_btn.setText("测试连接")
            if error:
                show_error(self, "测试失败", error)
                return
            ok, msg = result if isinstance(result, tuple) else (False, str(result))
            if ok:
                info(self, "测试成功", msg)
                return
            # Oracle 登录密码过期: 允许直接设置新密码并重新测试
            if (is_password_expired_error(msg)
                    and self.current_db_type() == DB_ORACLE):
                self._change_expired_password(conn_info, test_btn)
                return
            show_error(self, "测试失败", msg)

        self.runner.run(_work, on_done=_done, name="test-connection")

    def _change_expired_password(self, conn_info, test_btn=None):
        """测试连接遇到密码过期时修改密码并重测

        参数:
            conn_info: 当前对话框的连接信息（密码为旧密码）
            test_btn: 测试连接按钮（重测期间禁用）

        作者: user-lwl
        时间: 2026-12-24 10:50
        """
        dialog = PasswordExpiredDialog(self, conn_info.get('username', ''),
                                       conn_info.get('host', ''))
        if dialog.exec_() != dialog.Accepted:
            return
        new_password = dialog.new_password

        def _work(progress_cb, message_cb):
            client = create_client(conn_info)
            try:
                return client.connect(new_password=new_password)
            finally:
                client.close()

        def _done(result, error):
            if test_btn:
                test_btn.setEnabled(True)
                test_btn.setText("测试连接")
            if error:
                show_error(self, "测试失败", error)
                return
            ok, msg = result if isinstance(result, tuple) else (False, str(result))
            if ok:
                # 新密码已生效: 自动填入密码框, 用户保存连接后即可正常登录
                self.password_edit.setText(new_password)
                info(self, "测试成功",
                     f"登录密码已修改为新密码并自动填入密码框，请点击「保存」更新连接配置。\n{msg}")
                return
            show_error(self, "测试失败", msg)

        if test_btn:
            test_btn.setEnabled(False)
            test_btn.setText("修改中...")
        self.runner.run(_work, on_done=_done, name="test-connection-password")

    def _validate_basic(self):
        """校验必填项（主机、账号等）

        返回:
            bool: 通过返回 True
        """
        db_type = self.current_db_type()
        host = self.host_edit.text().strip()

        if not host:
            warning(self, "输入错误", "请输入主机地址")
            return False

        if db_type == DB_ORACLE and not self.sid_edit.text().strip():
            warning(self, "输入错误", "请输入 SID 或服务名")
            return False

        if db_type == DB_ORACLE:
            # SSH 是可选配置, 但填了主机就必须填用户名与密码, 否则远程备份无法工作
            ssh_host = self.ssh_host_edit.text().strip()
            ssh_user = self.ssh_user_edit.text().strip()
            if ssh_host and not ssh_user:
                warning(self, "输入错误", "已填写 SSH 主机, 请同时填写 SSH 用户名")
                return False
            if ssh_user and not ssh_host:
                warning(self, "输入错误", "已填写 SSH 用户名, 请同时填写 SSH 主机")
                return False
            if ssh_user and not self.ssh_pwd_edit.text():
                warning(self, "输入错误", "请填写 SSH 密码（暂不支持密钥登录）")
                return False

        if db_type == DB_SQLSERVER and self.windows_auth_check.isChecked():
            return True

        if not self.username_edit.text().strip():
            warning(self, "输入错误", "请输入用户名")
            return False

        if not self.password_edit.text():
            warning(self, "输入错误", "请输入密码")
            return False

        return True

    def validate_and_accept(self):
        """校验通过后关闭对话框"""
        if not self._validate_basic():
            return
        # 连接名称缺省用 用户名@主机
        if not self.name_edit.text().strip():
            self.name_edit.setText(f"{self.username_edit.text().strip()}@{self.host_edit.text().strip()}")
        self.accept()

    def get_connection_info(self):
        """收集对话框输入

        返回:
            dict: 连接信息字典
        """
        db_type = self.current_db_type()
        windows_auth = self.windows_auth_check.isChecked()

        return {
            'name': self.name_edit.text().strip(),
            'db_type': db_type,
            'host': self.host_edit.text().strip(),
            'port': self.port_spin.value(),
            'sid': self.sid_edit.text().strip(),
            'database': self.database_edit.text().strip(),
            'instance': self.instance_edit.text().strip(),
            'username': self.username_edit.text().strip(),
            'password': (self.password_edit.text()
                         if self.save_password_check.isChecked() and not windows_auth else ''),
            'windows_auth': windows_auth,
            'save_password': self.save_password_check.isChecked() and not windows_auth,
            # 远程传输（Oracle 数据泵跨机器时使用）, 其它类型隐藏但保留已填内容
            'ssh_host': self.ssh_host_edit.text().strip(),
            'ssh_port': self.ssh_port_spin.value(),
            'ssh_username': self.ssh_user_edit.text().strip(),
            'ssh_password': self.ssh_pwd_edit.text(),
            'id': self.original_id,
        }

    def set_connection_info(self, connection_info):
        """回填已有连接信息（编辑场景）

        参数:
            connection_info: 连接信息字典
        """
        self.original_id = connection_info.get('id')
        self.name_edit.setText(connection_info.get('name', ''))

        index = self.type_combo.findData(connection_info.get('db_type') or DB_ORACLE)
        if index >= 0:
            self.type_combo.setCurrentIndex(index)

        self.host_edit.setText(connection_info.get('host', ''))
        self.port_spin.setValue(int(connection_info.get('port') or DEFAULT_PORTS.get(
            connection_info.get('db_type') or DB_ORACLE, 1521)))
        self.sid_edit.setText(connection_info.get('sid', ''))
        self.database_edit.setText(connection_info.get('database', ''))
        self.instance_edit.setText(connection_info.get('instance', ''))
        self.username_edit.setText(connection_info.get('username', ''))
        self.password_edit.setText(connection_info.get('password', ''))
        self.windows_auth_check.setChecked(bool(connection_info.get('windows_auth')))
        self.save_password_check.setChecked(bool(connection_info.get('save_password', True)))
        self.ssh_host_edit.setText(connection_info.get('ssh_host', ''))
        self.ssh_port_spin.setValue(int(connection_info.get('ssh_port') or 22))
        # 已有 SSH 配置说明这台库确实需要远程传输: 编辑时自动展开,
        # 否则用户看不到已存的配置, 容易误以为丢了
        if connection_info.get('ssh_host'):
            self.ssh_toggle.setChecked(True)
        self.ssh_user_edit.setText(connection_info.get('ssh_username', ''))
        self.ssh_pwd_edit.setText(connection_info.get('ssh_password', ''))


class PasswordExpiredDialog(StyledDialog):
    """Oracle 登录密码已过期时修改密码的对话框

    用户输入并确认新密码, 确认后由 OracleClient 在重新连接时通过
    newpassword 参数完成修改; 取消则不修改密码也不重试连接。

    作者: user-lwl
    时间: 2026-12-24 10:50
    """

    def __init__(self, parent=None, username='', host=''):
        super().__init__(parent, title="登录密码已过期", width=420)
        self.new_password = ''
        who = username or '当前账号'
        where = f"（{host}）" if host else ''
        self.add_header(
            f"账号 {who} 的登录密码已过期",
            f"请设置新密码{where}，确定后将立即修改登录密码并重新连接；"
            "修改成功后新密码会自动保存到连接配置。")

        form = QVBoxLayout()
        form.setSpacing(8)

        self.new_pwd_edit = QLineEdit()
        self.new_pwd_edit.setEchoMode(QLineEdit.Password)
        self.new_pwd_edit.setPlaceholderText("请输入新密码")
        form.addWidget(make_form_row("新密码", self.new_pwd_edit, label_width=72))

        self.confirm_pwd_edit = QLineEdit()
        self.confirm_pwd_edit.setEchoMode(QLineEdit.Password)
        self.confirm_pwd_edit.setPlaceholderText("请再次输入新密码")
        form.addWidget(make_form_row("确认密码", self.confirm_pwd_edit, label_width=72))

        hint = QLabel("提示: 新密码需符合数据库的密码策略（长度/复杂度由数据库账号配置决定）。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #6b7280;")
        form.addWidget(hint)

        self._root_layout.addLayout(form)
        self._root_layout.addStretch()

        self.add_button_row(
            [("修改并连接", self._on_accept, "primaryBtn", True),
             ("取消", self.reject, "", False)])
        self.new_pwd_edit.setFocus()

    def _on_accept(self):
        """校验两次输入的新密码并接受对话框"""
        password = self.new_pwd_edit.text()
        confirm_password = self.confirm_pwd_edit.text()
        if not password:
            warning(self, "输入错误", "请输入新密码。")
            self.new_pwd_edit.setFocus()
            return
        if password != confirm_password:
            warning(self, "两次密码不一致", "两次输入的新密码不一致，请重新输入。")
            self.confirm_pwd_edit.setFocus()
            return
        self.new_password = password
        self.accept()
