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

from core.dbf_import import (DBF_ENCODINGS, count_dbf_records,
                             dbf_sample_decodable, detect_dbf_encoding,
                             import_dbf, read_dbf_fields)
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
        # 上一次读取成功的编码: 手动切错编码时用来回退
        self._last_good_encoding = None
        # 当前编码是否由自动识别得到（仅影响提示文字）
        self._auto_detected = False

        self._build_ui()
        self._load_schemas()

    # ================= 界面 =================
    def _build_ui(self):
        """初始化对话框布局"""
        self.add_header(
            "导入 DBF 为表",
            "选择 DBF 文件后自动识别字段与编码; 可修改目标表名、字段名、类型与长度后再导入。")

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

        # 文本编码: 选文件后自动识别并填入, 识别不准（如 Big5）时可手动切换
        self.encoding_combo = QComboBox()
        for code, label in DBF_ENCODINGS:
            self.encoding_combo.addItem(label, code)
        self.encoding_combo.setToolTip(
            "DBF 文件的文本编码, 选择文件后自动识别; 识别不准时可手动切换")
        self.encoding_combo.setEnabled(False)
        self.encoding_combo.currentIndexChanged.connect(self._on_encoding_changed)

        # 编码状态提示: 明确告诉用户是否已自动识别、当前编码能否读取该文件
        self.encoding_hint = QLabel("")
        self.encoding_hint.setWordWrap(True)
        self.encoding_hint.setStyleSheet("color: #6b7280;")

        encoding_row = QWidget()
        encoding_layout = QHBoxLayout(encoding_row)
        encoding_layout.setContentsMargins(0, 0, 0, 0)
        encoding_layout.setSpacing(10)
        encoding_layout.addWidget(self.encoding_combo, 0)
        encoding_layout.addWidget(self.encoding_hint, 1)
        form.addWidget(self._row("编码", encoding_row))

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
        """选择 DBF 文件, 识别编码并解析字段"""
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 DBF 文件", "", "dBase 表文件 (*.dbf);;所有文件 (*)")
        if not path:
            return

        # 先记录文件再解析: 识别/解析失败时用户仍可在编码下拉框里手动重试
        self.file_edit.setText(path)
        self._set_encoding(detect_dbf_encoding(path), auto=True)
        # 表名默认取文件名（去扩展名）, Oracle 默认转大写
        table_name = os.path.splitext(os.path.basename(path))[0]
        table_name = re.sub(r'\s+', '_', table_name.strip())
        if self.db_type == 'oracle':
            table_name = table_name.upper()
        self.table_edit.setText(table_name)

        fields = self._load_fields(path)
        if fields is None:
            self.field_table.setRowCount(0)
            return

        self._last_good_encoding = self.current_codepage()
        self._fill_fields(fields)

    def _load_fields(self, path):
        """按当前编码读取 DBF 字段结构

        参数:
            path: DBF 文件路径

        返回:
            list: 字段列表; 读取失败时提示并返回 None
        """
        codepage = self.current_codepage()
        # 结构里只有字段名, 数据编码错误读结构时发现不了, 先校验数据样本
        if not dbf_sample_decodable(path, codepage):
            self._set_encoding_state(
                f"按 {self._encoding_label(codepage)} 无法解码文件内容, 请更换编码", True)
            warning(self, "编码不匹配",
                    "按当前编码无法解码该文件的内容, 请更换「编码」后重试。")
            return None

        try:
            fields = read_dbf_fields(path, codepage=codepage)
        except Exception as e:
            self._set_encoding_state(
                f"按 {self._encoding_label(codepage)} 读取失败, 请更换编码", True)
            self._report_read_error(e)
            return None

        if not fields:
            warning(self, "没有字段", "该 DBF 文件中没有可导入的字段。")
            return None

        self._set_encoding_state(
            f"{'已自动识别为 ' if self._auto_detected else '按 '}"
            f"{self._encoding_label(codepage)}, 可以读取（{len(fields)} 个字段）", False)
        return fields

    def _encoding_label(self, codepage):
        """取编码下拉框里显示的名称

        参数:
            codepage: dbf 代码页名

        返回:
            str: 界面显示名, 未找到时返回代码页名本身
        """
        index = self.encoding_combo.findData(codepage)
        if index >= 0:
            return self.encoding_combo.itemText(index)
        return str(codepage or '')

    def _set_encoding_state(self, text, is_error=False):
        """更新编码状态提示（错误用红色, 正常用灰色）

        参数:
            text: 提示文字
            is_error: 是否为错误提示
        """
        self.encoding_hint.setText(text)
        self.encoding_hint.setStyleSheet(
            "color: #dc2626;" if is_error else "color: #6b7280;")

    def _report_read_error(self, err):
        """读取字段失败时提示, 编码不匹配时给出明确指引

        参数:
            err: 读取时抛出的异常
        """
        text = str(err)
        if "codec can't decode" in text or "codec can't encode" in text:
            warning(self, "编码不匹配",
                    "按当前编码无法读取该文件, 请更换「编码」后重试。\n\n" + text)
        else:
            show_error(self, "读取失败", text)

    def _set_encoding(self, codepage, auto=False):
        """把编码下拉框切到指定编码（codepage 为空时禁用下拉框）

        参数:
            codepage: dbf 代码页名
            auto: 是否由自动识别得到（决定提示文字）
        """
        self._auto_detected = bool(auto)
        if not codepage:
            self.encoding_combo.blockSignals(True)
            self.encoding_combo.setCurrentIndex(0)
            self.encoding_combo.blockSignals(False)
            self.encoding_combo.setEnabled(False)
            return

        index = self.encoding_combo.findData(codepage)
        if index < 0:
            index = self.encoding_combo.findData('cp936')
        self.encoding_combo.blockSignals(True)
        self.encoding_combo.setCurrentIndex(index)
        self.encoding_combo.blockSignals(False)
        self.encoding_combo.setEnabled(True)

    def current_codepage(self):
        """返回当前选择的编码（dbf 代码页名）

        返回:
            str: 代码页名, 未选择时按 GBK 处理
        """
        return self.encoding_combo.currentData() or 'cp936'

    def _on_encoding_changed(self, _index):
        """手动切换编码: 按新编码重新读取字段结构

        参数:
            _index: 下拉框新下标（未使用）
        """
        path = self.file_edit.text().strip()
        if not path or not os.path.exists(path):
            return

        # 手动选择后不再是"自动识别"的结果
        self._auto_detected = False
        fields = self._load_fields(path)
        if fields is None:
            # 新编码读不出来: 回到上一次可用的编码; 没有可用编码时保留选择,
            # 让用户可以继续尝试其它编码
            if self._last_good_encoding:
                self._set_encoding(self._last_good_encoding)
                self._set_encoding_state(
                    f"已回退到 {self._encoding_label(self._last_good_encoding)}", True)
            return

        self._last_good_encoding = self.current_codepage()
        self._fill_fields(fields)

    def _fill_fields(self, fields):
        """按 DBF 字段结构填充配置表

        参数:
            fields: read_dbf_fields 的返回值
        """
        self.field_table.setRowCount(0)
        total = count_dbf_records(self.file_edit.text().strip(),
                                  codepage=self.current_codepage())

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

        # 在界面线程取一次编码, 后台线程不再访问控件
        codepage = self.current_codepage()

        def _work(progress_cb, message_cb):
            return import_dbf(self.client, schema, table, fields, path, progress_cb,
                              codepage=codepage)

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
        # 导入过程中不允许改编码, 避免与后台读取的编码不一致
        self.encoding_combo.setEnabled(not busy and self.encoding_combo.count() > 0
                                       and bool(self.file_edit.text().strip()))
        start_btn = self.buttons.get("开始导入")
        if start_btn is not None:
            start_btn.setEnabled(not busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setRange(0, 0)
            self.progress.setValue(0)
