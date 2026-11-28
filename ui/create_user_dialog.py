# -*- coding: utf-8 -*-
"""Oracle 新建用户（Schema）对话框

Oracle 的 Schema 与数据库用户绑定，创建用户即创建一个可登录的 Schema，
因此这里不涉及"建库"，只需要用户名、密码与两个表空间。

作者: user-lwl
时间: 2026-11-24 18:40
"""

import re

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit,
                             QVBoxLayout, QWidget)

from core.task_runner import TaskRunner
from ui.dialog_base import StyledDialog
from ui.msgbox import error as show_error
from ui.msgbox import success, warning


def _form_row(label_text, widget):
    """构造一行"左标签 + 右控件"的表单行

    参数:
        label_text: 标签文字
        widget: 右侧控件

    返回:
        QWidget: 表单行
    """
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    label = QLabel(label_text)
    label.setFixedWidth(96)
    label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    label.setStyleSheet("color: #4b5563;")
    layout.addWidget(label)
    layout.addWidget(widget, 1)
    return row


class CreateUserDialog(StyledDialog):
    """新建 Oracle 用户对话框

    表空间默认值取自数据库的 database_properties（DEFAULT_PERMANENT_TABLESPACE /
    DEFAULT_TEMP_TABLESPACE），读取失败时回退为 USERS / TEMP，用户可自行修改。
    """

    def __init__(self, client, conn_info=None, parent=None):
        """初始化对话框

        参数:
            client: 已连接的 Oracle 客户端
            conn_info: 连接信息（用于展示副标题）
            parent: 父窗口
        """
        super().__init__(parent, title="新建用户", width=580)
        self.client = client
        self.conn_info = conn_info or {}
        self.created_user = ''
        self.runner = TaskRunner(self)
        self.init_ui()
        self.load_tablespaces()

    def init_ui(self):
        """初始化界面布局"""
        conn_name = self.conn_info.get('name') or self.conn_info.get('host') or ''
        self.add_header(
            "新建用户",
            f"目标连接: {conn_name}  [Oracle]\n"
            "Oracle 的 Schema 与数据库用户绑定，新建用户即新建一个可登录的 Schema。")

        form = QVBoxLayout()
        form.setSpacing(8)
        self._root_layout.addLayout(form)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("如 SCOTT（Oracle 会自动转为大写）")
        form.addWidget(_form_row("用户名", self.name_edit))

        self.pwd_edit = QLineEdit()
        self.pwd_edit.setEchoMode(QLineEdit.Password)
        self.pwd_edit.setPlaceholderText("登录密码")
        form.addWidget(_form_row("密码", self.pwd_edit))

        self.pwd2_edit = QLineEdit()
        self.pwd2_edit.setEchoMode(QLineEdit.Password)
        self.pwd2_edit.setPlaceholderText("再次输入密码")
        form.addWidget(_form_row("确认密码", self.pwd2_edit))

        self.default_ts_combo = QComboBox()
        self.default_ts_combo.setEditable(True)
        self.default_ts_combo.setCurrentText("USERS")
        self.default_ts_combo.setToolTip("存放表、索引等数据对象，一般选 USERS")
        form.addWidget(_form_row("默认表空间", self.default_ts_combo))

        self.temp_ts_combo = QComboBox()
        self.temp_ts_combo.setEditable(True)
        self.temp_ts_combo.setCurrentText("TEMP")
        self.temp_ts_combo.setToolTip("排序、临时表等使用，一般选 TEMP")
        form.addWidget(_form_row("临时表空间", self.temp_ts_combo))

        self.grant_check = QCheckBox("同时授予 CONNECT / RESOURCE 角色（可登录并建表）")
        self.grant_check.setChecked(True)
        form.addWidget(self.grant_check)

        self.hint_label = QLabel(
            "提示: 默认表空间用于存放数据表，临时表空间用于排序等临时操作；"
            "两者一般保持 USERS / TEMP 即可，留空表示使用数据库默认值。\n"
            "创建后会自动为该用户在默认表空间上放开配额（QUOTA UNLIMITED），"
            "否则建表会报 ORA-01950。")
        self.hint_label.setWordWrap(True)
        self.hint_label.setStyleSheet("color: #6b7280; font-size: 12px;")
        form.addWidget(self.hint_label)

        self.buttons = self.add_button_row([
            ("创建", self.submit, "primaryBtn", True),
            ("取消", self.reject, "", False),
        ])

    def load_tablespaces(self):
        """后台读取表空间列表与数据库默认值"""
        def _work(progress_cb, message_cb):
            return (self.client.list_tablespaces(False),
                    self.client.list_tablespaces(True),
                    self.client.get_default_tablespaces())

        def _done(result, error):
            if error:
                self.hint_label.setText(
                    f"提示: 读取表空间失败（{error}），可以直接手动填写表空间名。")
                return
            permanent, temporary, defaults = result
            default_perm, default_temp = defaults
            self._fill_combo(self.default_ts_combo, permanent, default_perm, 'USERS')
            self._fill_combo(self.temp_ts_combo, temporary, default_temp, 'TEMP')

        self.runner.run(_work, on_done=_done, name='tablespaces')

    def _fill_combo(self, combo, names, default, fallback):
        """填充表空间下拉并选中默认值

        参数:
            combo: 下拉框
            names: 表空间名列表
            default: 数据库默认表空间
            fallback: 读取不到时的兜底值
        """
        merged = [str(n) for n in (names or [])]
        target = str(default or fallback or '')
        if target and target not in merged:
            merged.insert(0, target)

        combo.blockSignals(True)
        combo.clear()
        combo.addItems(merged)
        if target:
            combo.setCurrentText(target)
        elif merged:
            combo.setCurrentIndex(0)
        combo.blockSignals(False)

    def submit(self):
        """校验输入并创建用户"""
        name = self.name_edit.text().strip()
        pwd = self.pwd_edit.text()
        pwd2 = self.pwd2_edit.text()
        default_ts = self.default_ts_combo.currentText().strip().upper()
        temp_ts = self.temp_ts_combo.currentText().strip().upper()

        if not name:
            warning(self, "无法创建", "请填写用户名。")
            return
        if len(name) > 30:
            warning(self, "无法创建", "Oracle 用户名最长 30 个字符。")
            return
        if not re.match(r'^[A-Za-z][A-Za-z0-9_$#]*$', name):
            warning(self, "无法创建",
                    "用户名只能由字母、数字、_ $ # 组成，且必须以字母开头。")
            return
        if not pwd:
            warning(self, "无法创建", "请填写密码。")
            return
        if pwd != pwd2:
            warning(self, "无法创建", "两次输入的密码不一致。")
            return

        roles = ['CONNECT', 'RESOURCE'] if self.grant_check.isChecked() else []
        self.buttons['创建'].setEnabled(False)

        def _work(progress_cb, message_cb):
            return self.client.create_user(name, pwd, default_ts, temp_ts, roles)

        def _done(result, error):
            self.buttons['创建'].setEnabled(True)
            if error:
                show_error(self, "创建失败", str(error))
                return
            ok, message = result
            if not ok:
                show_error(self, "创建失败", message)
                return
            self.created_user = name.upper()
            detail = f"用户 {self.created_user} 已创建"
            if default_ts:
                detail += f"\n默认表空间: {default_ts}"
            if temp_ts:
                detail += f"\n临时表空间: {temp_ts}"
            if roles:
                detail += f"\n已授予角色: {', '.join(roles)}"
            success(self, "创建成功", detail + "\n\n" + message)
            self.accept()

        self.runner.run(_work, on_done=_done, name='create-user')
