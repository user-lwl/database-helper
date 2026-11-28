# -*- coding: utf-8 -*-
"""
DBF 导入对话框
选择 DBF 文件后自动识别表名与字段, 允许修改目标表名、字段名、类型与长度,
确认后在目标库中建表并分批导入数据。
作者: user-lwl
时间: 2026-11-23 11:30
"""

import os
import re

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QHeaderView,
                             QLabel, QLineEdit, QProgressBar, QPushButton, QSpinBox,
                             QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
                             QHBoxLayout)

from core.dbf_import import count_dbf_records, import_dbf, read_dbf_fields
from core.exporter import DBF_FIELD_TYPES
from core.task_runner import TaskRunner
from ui.dialog_base import StyledDialog
from ui.msgbox import warning, error as show_error, success

# 标识符简单校验: 不能含空白、引号、点号、分号、逗号
_NAME_RE = re.compile(r'^[^\s\."\'`,;]+$')


class DbfImportDialog(StyledDialog):
    """DBF 导入对话框

    参数:
        client: 已连接的数据库客户端
        schema: 默认目标库/Schema
        parent: 父窗口
    """

    def __init__(self, client, schema, parent=None):
        super().__init__(parent, title="导入 DBF 为表", width=860)
        self.client = client
        self.default_schema = schema or ''
        self.db_type = str(getattr(client, 'db_type', '') or '').lower()
        self.runner = TaskRunner(self)
        self._busy = False

        self._build_ui()
        self._load_schemas()

    # ================= 界面 =================
    def _build_ui(self):
        """初始化对话框布局"""
        self.add_header(
            "导入 DBF 为表",
            "选择 DBF 文件后自动识别字段; 可修改目标表名、字段名、类型与长度后再导入。")

        form = QVBoxLayout()
        form.setSpacing(8)

        # DBF 文件
        file_row = QWidget()
        file_layout = QHBoxLayout(file_row)
        file_layout.setContentsMargins(0, 0, 0, 0)
        file_layout.setSpacing(8)
        self.file_edit = QLineEdit()
        self.file_edit.setPlaceholderText("选择 DBF 文件")
        self.file_edit.setReadOnly(True)
        self.browse_btn = QPushButton("浏览")
        self.browse_btn.clicked.connect(self.choose_file)
        file_layout.addWidget(self.file_edit, 1)
        file_layout.addWidget(self.browse_btn)
        form.addWidget(self._row("DBF 文件", file_row))

        # 目标库
        self.schema_combo = QComboBox()
        self.schema_combo.setEditable(True)
        form.addWidget(self._row("目标库", self.schema_combo))

        # 目标表名
        self.table_edit = QLineEdit()
        self.table_edit.setPlaceholderText("目标表名")
        form.addWidget(self._row("表名", self.table_edit))

        # 字段配置
        self.field_table = QTableWidget(0, 6)
        self.field_table.setHorizontalHeaderLabels(
            ["DBF 字段名", "DBF 类型", "导入字段名", "类型", "长度", "小数位"])
        self.field_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.field_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.field_table.verticalHeader().setVisible(False)
        self.field_table.setShowGrid(False)
        self.field_table.setAlternatingRowColors(True)
        header = self.field_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        # 类型/长度/小数位固定宽度, 避免数字被微调按钮遮挡
        header.setSectionResizeMode(3, QHeaderView.Fixed)
        header.setSectionResizeMode(4, QHeaderView.Fixed)
        header.setSectionResizeMode(5, QHeaderView.Fixed)
        self.field_table.setColumnWidth(3, 118)
        self.field_table.setColumnWidth(4, 96)
        self.field_table.setColumnWidth(5, 96)
        form.addWidget(self.field_table, 1)

        self._root_layout.addLayout(form)

        hint = QLabel(
            "提示: 导入会先在目标库中新建表, 再分批写入数据; 若表已存在会提示失败, "
            "请先更换表名或删除旧表。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #6b7280;")
        self._root_layout.addWidget(hint)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        self._root_layout.addWidget(self.progress)

        self.buttons = self.add_button_row(
            [("开始导入", self.start_import, "primaryBtn", True),
             ("取消", self.reject, "", False)])

    def _row(self, label_text, widget):
        """构建表单行

        参数:
            label_text: 标签文本
            widget: 行内控件

        返回:
            QWidget: 行容器
        """
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        label = QLabel(label_text)
        label.setFixedWidth(64)
        label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        label.setStyleSheet("color: #4b5563;")

        layout.addWidget(label)
        layout.addWidget(widget, 1)
        return row

    # ================= 数据加载 =================
    def _load_schemas(self):
        """加载目标库列表"""
        schemas = []
        try:
            schemas = self.client.list_schemas() or []
        except Exception:
            schemas = []

        self.schema_combo.clear()
        for name in schemas:
            self.schema_combo.addItem(name)

        target = self.default_schema
        if not target and schemas:
            target = schemas[0]
        if target:
            index = self.schema_combo.findText(target)
            if index >= 0:
                self.schema_combo.setCurrentIndex(index)
            else:
                self.schema_combo.setEditText(target)

    def choose_file(self):
        """选择 DBF 文件并解析字段"""
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 DBF 文件", "", "dBase 表文件 (*.dbf);;所有文件 (*)")
        if not path:
            return

        try:
            fields = read_dbf_fields(path)
        except Exception as e:
            show_error(self, "读取失败", str(e))
            return

        if not fields:
            warning(self, "没有字段", "该 DBF 文件中没有可导入的字段。")
            return

        self.file_edit.setText(path)
        # 表名默认取文件名（去扩展名）, Oracle 默认转大写
        table_name = os.path.splitext(os.path.basename(path))[0]
        table_name = re.sub(r'\s+', '_', table_name.strip())
        if self.db_type == 'oracle':
            table_name = table_name.upper()
        self.table_edit.setText(table_name)

        self._fill_fields(fields)

    def _fill_fields(self, fields):
        """按 DBF 字段结构填充配置表

        参数:
            fields: read_dbf_fields 的返回值
        """
        self.field_table.setRowCount(0)
        total = count_dbf_records(self.file_edit.text())

        for row, field in enumerate(fields):
            self.field_table.insertRow(row)

            source_item = QTableWidgetItem(field['name'])
            source_item.setFlags(Qt.ItemIsEnabled)
            self.field_table.setItem(row, 0, source_item)

            type_text = field.get('db_type') or field.get('type')
            self.field_table.setItem(row, 1, QTableWidgetItem(str(type_text)))

            name = field['name']
            if self.db_type == 'oracle':
                name = name.upper()
            name_edit = QLineEdit(name)
            name_edit.setMaxLength(64)
            self.field_table.setCellWidget(row, 2, name_edit)

            type_combo = QComboBox()
            for code, label in DBF_FIELD_TYPES:
                type_combo.addItem(label, code)
            index = type_combo.findData(field.get('type', 'C'))
            type_combo.setCurrentIndex(index if index >= 0 else 0)
            type_combo.setMinimumWidth(110)
            self.field_table.setCellWidget(row, 3, type_combo)

            length_spin = QSpinBox()
            length_spin.setRange(1, 4000)
            length_spin.setValue(max(1, int(field.get('length') or 1)))
            length_spin.setMinimumWidth(90)
            self.field_table.setCellWidget(row, 4, length_spin)

            decimal_spin = QSpinBox()
            decimal_spin.setRange(0, 18)
            decimal_spin.setValue(max(0, int(field.get('decimal') or 0)))
            decimal_spin.setMinimumWidth(90)
            self.field_table.setCellWidget(row, 5, decimal_spin)

            type_combo.currentIndexChanged.connect(
                lambda _index, r=row: self._apply_type_limits(r))
            self._apply_type_limits(row)
            self.field_table.setRowHeight(row, 30)

        self.progress.setVisible(False)
        self.setWindowTitle(f"导入 DBF 为表（共 {total} 行）" if total else "导入 DBF 为表")

    def _apply_type_limits(self, row):
        """按字段类型限制长度与小数位的取值范围

        参数:
            row: 行号
        """
        combo = self.field_table.cellWidget(row, 3)
        length_spin = self.field_table.cellWidget(row, 4)
        decimal_spin = self.field_table.cellWidget(row, 5)
        if combo is None or length_spin is None or decimal_spin is None:
            return

        field_type = combo.currentData()
        if field_type == 'C':
            length_spin.setRange(1, 4000)
            decimal_spin.setRange(0, 0)
            decimal_spin.setEnabled(False)
        elif field_type == 'N':
            length_spin.setRange(1, 38)
            decimal_spin.setRange(0, 18)
            decimal_spin.setEnabled(True)
        elif field_type == 'D':
            # 日期型在 DBF 中固定 8 位, 保持与导出对话框一致的显示
            length_spin.setRange(8, 8)
            length_spin.setValue(8)
            decimal_spin.setRange(0, 0)
            decimal_spin.setValue(0)
            decimal_spin.setEnabled(False)
        else:
            length_spin.setRange(1, 1)
            length_spin.setValue(1)
            decimal_spin.setRange(0, 0)
            decimal_spin.setValue(0)
            decimal_spin.setEnabled(False)

    # ================= 导入 =================
    def get_fields(self):
        """收集并校验字段配置

        返回:
            list: 目标字段定义; 校验失败返回 None
        """
        fields = []
        used = set()

        for row in range(self.field_table.rowCount()):
            name_edit = self.field_table.cellWidget(row, 2)
            type_combo = self.field_table.cellWidget(row, 3)
            length_spin = self.field_table.cellWidget(row, 4)
            decimal_spin = self.field_table.cellWidget(row, 5)

            name = name_edit.text().strip()
            if not name or not _NAME_RE.match(name):
                warning(self, "字段名无效",
                        f"第 {row + 1} 行导入字段名『{name}』无效: 不能为空, 且不能包含空格/引号/点号。")
                return None
            if name.lower() in used:
                warning(self, "字段名重复", f"导入字段名『{name}』重复, 请修改。")
                return None
            used.add(name.lower())

            field_type = type_combo.currentData()
            length = int(length_spin.value())
            decimal = int(decimal_spin.value())

            if field_type == 'N':
                if length < 1 or length > 38:
                    warning(self, "长度无效", f"字段『{name}』的数值长度需在 1~38 之间。")
                    return None
                if decimal > max(0, length - 1):
                    warning(self, "小数位无效",
                            f"字段『{name}』的小数位需小于长度（当前 {decimal}）。")
                    return None
            elif field_type == 'C':
                if length < 1 or length > 4000:
                    warning(self, "长度无效", f"字段『{name}』的字符长度需在 1~4000 之间。")
                    return None
            elif field_type == 'D':
                length = 8
            else:
                length = 1

            fields.append({
                'name': name,
                'type': field_type,
                'length': length,
                'decimal': decimal,
            })

        if not fields:
            warning(self, "没有字段", "请先选择 DBF 文件。")
            return None

        return fields

    def start_import(self):
        """校验配置后在后台建表并导入数据"""
        if self._busy:
            return

        path = self.file_edit.text().strip()
        if not path or not os.path.exists(path):
            warning(self, "未选择文件", "请先选择要导入的 DBF 文件。")
            return

        schema = self.schema_combo.currentText().strip()
        table = self.table_edit.text().strip()
        if not schema:
            warning(self, "缺少目标库", "请选择目标库/Schema。")
            return
        if not table or not _NAME_RE.match(table):
            warning(self, "表名无效", "表名不能为空, 且不能包含空格/引号/点号。")
            return

        fields = self.get_fields()
        if fields is None:
            return

        # 提前检查同名表, 避免建表到一半才报错
        try:
            if table in (self.client.list_tables(schema) or []):
                warning(self, "表已存在", f"目标库中已存在表『{table}』, 请更换表名。")
                return
        except Exception:
            pass

        self._set_busy(True)

        def _work(progress_cb, message_cb):
            return import_dbf(self.client, schema, table, fields, path, progress_cb)

        def _on_progress(current, total, text):
            if total:
                self.progress.setRange(0, total)
                self.progress.setValue(min(current, total))
            else:
                self.progress.setRange(0, 0)
            if text:
                self.setWindowTitle(f"导入 DBF 为表（{text} {current}/{total or '?'}）")

        def _done(result, err):
            self._set_busy(False)
            if err:
                show_error(self, "导入失败", str(err))
                return
            ok, message = result
            if not ok:
                show_error(self, "导入失败", message)
                return
            success(self, "导入完成", message)
            self.accept()

        self.runner.run(_work, on_done=_done, on_progress=_on_progress,
                        name=f"dbf-import-{table}")

    def _set_busy(self, busy):
        """切换忙碌状态（禁用配置区, 显示进度）

        参数:
            busy: 是否正在导入
        """
        self._busy = busy
        self.file_edit.setEnabled(not busy)
        self.browse_btn.setEnabled(not busy)
        self.schema_combo.setEnabled(not busy)
        self.table_edit.setEnabled(not busy)
        self.field_table.setEnabled(not busy)
        start_btn = self.buttons.get("开始导入")
        if start_btn is not None:
            start_btn.setEnabled(not busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setRange(0, 0)
            self.progress.setValue(0)
