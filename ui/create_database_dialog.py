# -*- coding: utf-8 -*-
"""新建数据库对话框

MySQL / SQL Server 的"库"是独立对象, 这里负责输入库名并创建;
MySQL 额外支持选择字符集与排序规则（原来固定 utf8mb4_general_ci, 用户无法干预）。
Oracle 的库与用户绑定, 不走本对话框。

作者: user-lwl
时间: 2026-11-26 10:20
"""

import re

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout,
                             QWidget)

from core.task_runner import TaskRunner
from ui.dialog_base import StyledDialog
from ui.msgbox import error as show_error
from ui.msgbox import success, warning

# 读取 information_schema 失败时的兜底字符集
FALLBACK_CHARSETS = ['utf8mb4', 'utf8', 'gbk', 'gb18030', 'latin1', 'binary']

# 兜底排序规则（只列常用项, 正常情况都用服务端返回的完整列表）
FALLBACK_COLLATIONS = {
    'utf8mb4': ['utf8mb4_general_ci', 'utf8mb4_unicode_ci', 'utf8mb4_bin',
                'utf8mb4_0900_ai_ci'],
    'utf8': ['utf8_general_ci', 'utf8_unicode_ci', 'utf8_bin'],
    'gbk': ['gbk_chinese_ci', 'gbk_bin'],
    'gb18030': ['gb18030_chinese_ci', 'gb18030_bin'],
    'latin1': ['latin1_swedish_ci', 'latin1_general_ci', 'latin1_bin'],
    'binary': ['binary'],
}


def _form_row(label_text, widget):
    """构造一行"左标签 + 右控件"的表单行

    参数:
        label_text: 标签文字
        widget: 右侧控件

    返回:
        QWidget: 表单行

    作者: user-lwl
    时间: 2026-11-26 10:20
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


class CreateDatabaseDialog(StyledDialog):
    """新建数据库对话框（MySQL 可选字符集与排序规则）"""

    def __init__(self, client, conn_info=None, parent=None):
        """初始化对话框

        参数:
            client: 已连接的数据库客户端
            conn_info: 连接信息（用于副标题与类型判断）
            parent: 父窗口

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        super().__init__(parent, title="新建数据库", width=580)
        self.client = client
        self.conn_info = conn_info or {}
        self.created_database = ''
        self.db_type = str(self.conn_info.get('db_type') or getattr(client, 'db_type', ''))
        # 只有 MySQL 有字符集/排序规则概念
        self.is_mysql = self.db_type == 'mysql'
        # 服务端返回的全部排序规则, 用于字符集切换时过滤
        self._all_collations = []
        # 字符集 -> 默认排序规则
        self._charset_defaults = {}
        self.runner = TaskRunner(self)
        self.init_ui()
        if self.is_mysql:
            self.load_charsets()

    def init_ui(self):
        """初始化界面布局

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        conn_name = self.conn_info.get('name') or self.conn_info.get('host') or ''
        type_label = {'mysql': 'MySQL', 'sqlserver': 'SQL Server'}.get(self.db_type, '数据库')
        self.add_header(
            "新建数据库",
            f"目标连接: {conn_name}  [{type_label}]\n"
            "输入库名后即可创建；MySQL 可自行选择字符集与排序规则。")

        form = QVBoxLayout()
        form.setSpacing(8)
        self._root_layout.addLayout(form)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("如 demo_db")
        self.name_edit.textChanged.connect(self.update_preview)
        form.addWidget(_form_row("数据库名", self.name_edit))

        # 字符集/排序规则只在 MySQL 下出现
        self.charset_combo = QComboBox()
        self.charset_combo.setToolTip("建议 utf8mb4（支持中文与 emoji）")
        self.charset_combo.currentIndexChanged.connect(self.on_charset_changed)
        self.charset_row = _form_row("字符集", self.charset_combo)
        form.addWidget(self.charset_row)

        self.collation_combo = QComboBox()
        self.collation_combo.setToolTip(
            "排序规则决定字符串比较/排序方式；\n"
            "utf8mb4_general_ci 兼容老版本, utf8mb4_0900_ai_ci 为 MySQL 8.0 默认")
        self.collation_combo.currentIndexChanged.connect(self.update_preview)
        self.collation_row = _form_row("排序规则", self.collation_combo)
        form.addWidget(self.collation_row)

        self.charset_row.setVisible(self.is_mysql)
        self.collation_row.setVisible(self.is_mysql)

        self.preview_label = QLabel("预览: 输入库名后显示建库语句")
        self.preview_label.setWordWrap(True)
        self.preview_label.setStyleSheet("color: #6b7280; font-size: 12px;")
        form.addWidget(self.preview_label)

        self.hint_label = QLabel(
            "提示: 建库语句会按所选字符集/排序规则生成；"
            "库已存在时会提示失败，请换个名字或先在左侧树中删除旧库。")
        self.hint_label.setWordWrap(True)
        self.hint_label.setStyleSheet("color: #6b7280; font-size: 12px;")
        form.addWidget(self.hint_label)

        self.buttons = self.add_button_row([
            ("创建", self.submit, "primaryBtn", True),
            ("取消", self.reject, "", False),
        ])

    def load_charsets(self):
        """后台读取服务端支持的字符集与排序规则

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        def _work(progress_cb, message_cb):
            return self.client.list_charsets(), self.client.list_collations()

        def _done(result, error):
            if error:
                self.fill_charsets(FALLBACK_CHARSETS, {})
                self.hint_label.setText(
                    f"提示: 读取字符集失败（{error}）, 已列出常用字符集, 可直接选择。")
                return
            charsets, collations = result
            names = [item.get('name') for item in (charsets or []) if item.get('name')]
            defaults = {item.get('name'): item.get('default_collation')
                        for item in (charsets or []) if item.get('name')}
            self._all_collations = list(collations or [])
            if not names:
                names = list(FALLBACK_CHARSETS)
            self.fill_charsets(names, defaults)

        self.runner.run(_work, on_done=_done, name='db-charsets')

    def fill_charsets(self, names, defaults):
        """填充字符集下拉并默认选中 utf8mb4

        参数:
            names: 字符集名列表
            defaults: 字符集 -> 默认排序规则 的映射

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        merged = [str(n) for n in names if n]
        if 'utf8mb4' in merged:
            target = 'utf8mb4'
        else:
            target = merged[0] if merged else ''
        if target and target not in merged:
            merged.insert(0, target)

        self._charset_defaults = defaults or {}
        self.charset_combo.blockSignals(True)
        self.charset_combo.clear()
        self.charset_combo.addItems(merged)
        if target:
            self.charset_combo.setCurrentText(target)
        self.charset_combo.blockSignals(False)
        # 手动触发一次联动, 填充排序规则
        self.on_charset_changed()

    def on_charset_changed(self):
        """字符集切换: 重新填充对应的排序规则并选中默认项

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        charset = self.charset_combo.currentText().strip()
        if not charset:
            return

        names = []
        if self._all_collations:
            names = [item.get('name') for item in self._all_collations
                     if item.get('charset') == charset and item.get('name')]
            default = next((item.get('name') for item in self._all_collations
                            if item.get('charset') == charset and item.get('is_default')), '')
        else:
            names = list(FALLBACK_COLLATIONS.get(charset, []))
            default = names[0] if names else ''

        # 老版本 MySQL 没有 0900 系列, 优先用兼容性最好的 general_ci
        preferred = f'{charset}_general_ci'
        if charset == 'binary':
            preferred = 'binary'
        if preferred in names:
            target = preferred
        elif default in names:
            target = default
        elif self._charset_defaults.get(charset) in names:
            target = self._charset_defaults[charset]
        else:
            target = names[0] if names else ''

        self.collation_combo.blockSignals(True)
        self.collation_combo.clear()
        self.collation_combo.addItems(names)
        if target:
            self.collation_combo.setCurrentText(target)
        self.collation_combo.blockSignals(False)
        self.update_preview()

    def current_sql(self):
        """拼出将要执行的建库语句（用于界面预览）

        返回:
            str: 建库 SQL

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        name = self.name_edit.text().strip()
        if not name:
            return ''
        quote = '`' if self.is_mysql else '"'
        sql = f'CREATE DATABASE {quote}{name}{quote}'
        if self.is_mysql:
            charset = self.charset_combo.currentText().strip()
            collation = self.collation_combo.currentText().strip()
            if charset:
                sql += f' DEFAULT CHARACTER SET {charset}'
            if collation:
                sql += f' COLLATE {collation}'
        return sql

    def update_preview(self):
        """刷新建库语句预览

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        sql = self.current_sql()
        self.preview_label.setText(f'预览: {sql}' if sql else '预览: 输入库名后显示建库语句')

    def validate_name(self, name):
        """校验数据库名

        参数:
            name: 用户输入的库名

        返回:
            str: 错误提示, 合法时返回空串

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        if not name:
            return '请填写数据库名。'
        limit = 64 if self.is_mysql else 128
        if len(name) > limit:
            return f'数据库名最长 {limit} 个字符。'
        if re.search(r"[\\/.`'\";\s\[\]]", name):
            return '数据库名不能包含空格、引号、反斜杠、斜杠、点号、分号或方括号。'
        return ''

    def submit(self):
        """校验输入并创建数据库

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        name = self.name_edit.text().strip()
        message = self.validate_name(name)
        if message:
            warning(self, "无法创建", message)
            return

        charset = self.charset_combo.currentText().strip() if self.is_mysql else ''
        collation = self.collation_combo.currentText().strip() if self.is_mysql else ''
        self.buttons['创建'].setEnabled(False)

        def _work(progress_cb, message_cb):
            return self.client.create_database(name, charset, collation)

        def _done(result, error):
            self.buttons['创建'].setEnabled(True)
            if error:
                show_error(self, "创建失败", str(error))
                return
            ok, msg = result
            if not ok:
                show_error(self, "创建失败", msg)
                return
            self.created_database = name
            detail = f"数据库 {name} 已创建"
            if self.is_mysql:
                detail += f"\n字符集: {charset or '默认'}"
                if collation:
                    detail += f"\n排序规则: {collation}"
            success(self, "创建成功", detail + "\n\n" + msg)
            self.accept()

        self.runner.run(_work, on_done=_done, name='create-database')
