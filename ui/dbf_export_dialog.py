# -*- coding: utf-8 -*-
"""
导出表配置对话框

统一处理 Excel(.xlsx) 与 DBF(.dbf) 两种导出:
顶部选择输出目录并可选追加注释, 文件名按 <表名>_<时间戳>[_注释].<扩展名>
在执行时生成; DBF 额外提供字段名/类型/长度配置。
作者: user-lwl
时间: 2026-11-23 11:05
"""

import re

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QAbstractItemView, QComboBox, QHeaderView, QLabel,
                             QLineEdit, QSpinBox, QTableWidget, QTableWidgetItem)

from core.exporter import (DBF_FIELD_TYPES, DBF_MAX_CHARS, DBF_MAX_FIELDS,
                           DBF_MAX_RECORD_BYTES, FORMAT_DBF, FORMAT_LABELS,
                           build_dbf_specs, suggest_dbf_fields)
from ui.dialog_base import StyledDialog
from ui.export_path_row import ExportPathRow
from ui.msgbox import warning

# 字段名合法格式: 字母/数字/下划线, 1~10 个字符
_FIELD_NAME_RE = re.compile(r'^[A-Za-z0-9_]{1,10}$')


class TableExportDialog(StyledDialog):
    """导出表配置对话框（目录 + 注释 + 可选字段配置）

    参数:
        columns: 表字段定义列表（get_columns 的返回值, 仅 DBF 需要）
        table: 表名（用于标题与文件名基名）
        parent: 父窗口
        fmt: 导出格式（dbf / xlsx）
        default_dir: 默认输出目录
    """

    def __init__(self, columns, table, parent=None, fmt=FORMAT_DBF, default_dir=""):
        super().__init__(
            parent,
            title="DBF 导出字段设置" if fmt == FORMAT_DBF else "导出表",
            width=820)
        self.is_dbf = fmt == FORMAT_DBF
        self.columns = list(columns or [])
        self.table = table
        self.fmt = fmt
        self.format_label = FORMAT_LABELS.get(fmt, fmt)
        # 默认字段配置: 按表结构推断, 用户可直接确认
        self._defaults = suggest_dbf_fields(self.columns) if self.is_dbf else []

        self._build_ui(default_dir)
        self._populate()

    # ================= 界面 =================
    def _build_ui(self, default_dir=""):
        """初始化对话框布局

        参数:
            default_dir: 默认输出目录
        """
        subtitle = (f"表 {self.table}: 选择输出目录, 可修改导出字段名、类型与长度。"
                    if self.is_dbf else
                    f"表 {self.table}: 选择输出目录, 文件名按 表名_时间戳[_注释] 生成。")
        self.add_header(self.windowTitle(), subtitle)

        # 输出目录与命名配置放在最上面: 导出前就能看到最终文件名
        self.output_row = ExportPathRow(
            label_text="输出目录", suffix=f".{self.fmt}", base=self.table, parent=self)
        self.output_row.set_directory(default_dir)
        self._root_layout.addWidget(self.output_row)

        if not self.is_dbf:
            hint = QLabel("提示: 导出为 Excel 工作簿, 大表分页写出, 不需要配置字段类型。")
            hint.setWordWrap(True)
            hint.setStyleSheet("color: #6b7280;")
            self._root_layout.addWidget(hint)
            self.add_button_row(
                [("确定", self._on_accept, "primaryBtn", True),
                 ("取消", self.reject, "", False)])
            return

        self.field_table = QTableWidget(0, 6)
        self.field_table.setHorizontalHeaderLabels(
            ["原字段名", "原类型", "导出字段名", "类型", "长度", "小数位"])
        self.field_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.field_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.field_table.verticalHeader().setVisible(False)
        self.field_table.setShowGrid(False)
        self.field_table.setAlternatingRowColors(True)
        header = self.field_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        # 类型/长度/小数位用固定宽度, 避免数字被微调按钮挤到显示不全
        header.setSectionResizeMode(3, QHeaderView.Fixed)
        header.setSectionResizeMode(4, QHeaderView.Fixed)
        header.setSectionResizeMode(5, QHeaderView.Fixed)
        self.field_table.setColumnWidth(3, 118)
        self.field_table.setColumnWidth(4, 96)
        self.field_table.setColumnWidth(5, 96)
        self._root_layout.addWidget(self.field_table, 1)

        hint = QLabel(
            "提示: DBF 字段名最多 10 个字符, 只能是字母/数字/下划线; "
            "字符型长度按 GBK 字节计算(一个汉字占 2 字节); "
            f"单个 DBF 最多 {DBF_MAX_FIELDS} 个字段, 记录总宽不超过 {DBF_MAX_RECORD_BYTES} 字节。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #6b7280;")
        self._root_layout.addWidget(hint)

        self.add_button_row(
            [("确定", self._on_accept, "primaryBtn", True),
             ("取消", self.reject, "", False)],
            left_buttons=[("恢复默认", self._restore_defaults, "")])

    def _populate(self):
        """按默认配置填充表格（非 DBF 格式无需字段表）"""
        if not self.is_dbf:
            return
        self.field_table.setRowCount(0)

        for row, field in enumerate(self._defaults):
            self.field_table.insertRow(row)

            source_item = QTableWidgetItem(field['source'])
            source_item.setFlags(Qt.ItemIsEnabled)
            source_item.setToolTip(field['source'])
            self.field_table.setItem(row, 0, source_item)

            type_item = QTableWidgetItem(field['source_type'])
            type_item.setFlags(Qt.ItemIsEnabled)
            type_item.setToolTip(field['source_type'])
            self.field_table.setItem(row, 1, type_item)

            name_edit = QLineEdit(field['name'])
            name_edit.setMaxLength(10)
            self.field_table.setCellWidget(row, 2, name_edit)

            type_combo = QComboBox()
            for code, label in DBF_FIELD_TYPES:
                type_combo.addItem(label, code)
            index = type_combo.findData(field['type'])
            type_combo.setCurrentIndex(index if index >= 0 else 0)
            type_combo.setMinimumWidth(110)
            self.field_table.setCellWidget(row, 3, type_combo)

            length_spin = QSpinBox()
            length_spin.setRange(1, DBF_MAX_CHARS)
            length_spin.setValue(field['length'])
            length_spin.setMinimumWidth(90)
            self.field_table.setCellWidget(row, 4, length_spin)

            decimal_spin = QSpinBox()
            decimal_spin.setRange(0, 18)
            decimal_spin.setValue(field['decimal'])
            decimal_spin.setMinimumWidth(90)
            self.field_table.setCellWidget(row, 5, decimal_spin)

            type_combo.currentIndexChanged.connect(
                lambda _index, r=row: self._apply_type_limits(r))
            self._apply_type_limits(row)
            self.field_table.setRowHeight(row, 30)

    def _restore_defaults(self):
        """恢复为按表结构推断的默认配置"""
        self._populate()

    def _apply_type_limits(self, row):
        """按字段类型限制长度/小数位的取值范围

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
            length_spin.setRange(1, DBF_MAX_CHARS)
            decimal_spin.setRange(0, 0)
            decimal_spin.setEnabled(False)
        elif field_type == 'N':
            length_spin.setRange(1, 20)
            decimal_spin.setRange(0, 18)
            decimal_spin.setEnabled(True)
        elif field_type == 'D':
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

    # ================= 结果收集 =================
    def get_output_path(self):
        """生成本次导出的完整文件路径

        时间戳在调用时生成: 每次导出都会得到新文件名, 不会覆盖上一次的结果。

        返回:
            str: 目录 + 按规则生成的文件名; 未填目录时返回空字符串
        """
        return self.output_row.build_path()

    def get_fields(self):
        """收集并校验字段配置（仅 DBF 需要）

        返回:
            list: [{'name','type','length','decimal'}, ...]; 校验失败返回 None
        """
        if not self.is_dbf:
            return []

        fields = []
        used_names = set()
        total_width = 0

        for row in range(self.field_table.rowCount()):
            name_edit = self.field_table.cellWidget(row, 2)
            type_combo = self.field_table.cellWidget(row, 3)
            length_spin = self.field_table.cellWidget(row, 4)
            decimal_spin = self.field_table.cellWidget(row, 5)

            name = name_edit.text().strip().upper()
            if not _FIELD_NAME_RE.match(name):
                warning(self, "字段名无效",
                        f"第 {row + 1} 行导出字段名『{name}』无效: "
                        "只能是字母/数字/下划线, 且不超过 10 个字符。")
                return None
            if name in used_names:
                warning(self, "字段名重复", f"导出字段名『{name}』重复, 请修改后再导出。")
                return None
            used_names.add(name)

            field_type = type_combo.currentData()
            length = int(length_spin.value())
            decimal = int(decimal_spin.value())

            if field_type == 'N':
                if length < 1 or length > 20:
                    warning(self, "长度无效", f"字段『{name}』的数值长度需在 1~20 之间。")
                    return None
                if decimal > max(0, length - 2):
                    warning(self, "小数位无效",
                            f"字段『{name}』的小数位需小于长度减 1（当前 {decimal}）。")
                    return None
                total_width += length
            elif field_type == 'C':
                length = max(1, min(DBF_MAX_CHARS, length))
                total_width += length
            elif field_type == 'D':
                length = 8
                total_width += 8
            else:
                length = 1
                total_width += 1

            fields.append({
                'name': name,
                'type': field_type,
                'length': length,
                'decimal': decimal,
            })

        if not fields:
            warning(self, "没有字段", "当前表没有可导出的字段。")
            return None

        if total_width > DBF_MAX_RECORD_BYTES:
            warning(self, "字段总宽度超限",
                    f"字段总宽度 {total_width} 字节, 超过 DBF 单条记录上限 "
                    f"{DBF_MAX_RECORD_BYTES} 字节, 请调小部分字段长度。")
            return None

        return fields

    def _on_accept(self):
        """确定: 校验目录与字段后关闭对话框"""
        if not self.output_row.directory().strip():
            warning(self, "缺少目录", "请选择导出文件的保存目录")
            return

        if self.is_dbf:
            fields = self.get_fields()
            if fields is None:
                return
            # 提前构建一次字段定义, 尽早暴露格式问题
            build_dbf_specs(fields)

        self.accept()


# 兼容旧名字: 早期只有 DBF 导出, 调用方可能仍按 DbfExportDialog 引用
DbfExportDialog = TableExportDialog
