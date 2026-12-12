# -*- coding: utf-8 -*-
"""
导出表配置对话框

统一处理 Excel(.xlsx) 与 DBF(.dbf) 两种导出:
顶部选择输出目录并可选追加注释, 文件名按 <表名>[_时间戳][_注释].<扩展名>
在执行时生成（时间戳默认添加, 可取消）; 两种格式都可以勾选需要导出的字段,
DBF 额外提供字段名/类型/长度配置。
作者: user-lwl
时间: 2026-11-23 11:05
"""

import re

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHeaderView,
                             QHBoxLayout, QLabel, QLineEdit, QSpinBox, QTableWidget,
                             QTableWidgetItem, QWidget)

from core.exporter import (DBF_DEFAULT_CODEPAGE, DBF_ENCODINGS, DBF_FIELD_TYPES,
                           DBF_MAX_CHARS, DBF_MAX_FIELDS, DBF_MAX_RECORD_BYTES,
                           FORMAT_DBF, FORMAT_LABELS, build_dbf_specs,
                           suggest_dbf_fields)
from ui.dialog_base import StyledDialog
from ui.export_path_row import ExportPathRow
from ui.msgbox import warning

# 字段名合法格式: 字母/数字/下划线, 1~10 个字符
_FIELD_NAME_RE = re.compile(r'^[A-Za-z0-9_]{1,10}$')

# 字段表列下标: 勾选/原字段名/原类型 为两种格式共有, 后面四列仅 DBF 使用
_COL_CHECK = 0
_COL_SOURCE = 1
_COL_SOURCE_TYPE = 2
_COL_NAME = 3
_COL_TYPE = 4
_COL_LENGTH = 5
_COL_DECIMAL = 6


class _CheckHeader(QHeaderView):
    """字段表表头: 第一列显示勾选框, 点击切换全选 / 全不选

    勾选列的表头不再写"导出"两个字, 直接用一个勾选框代替,
    符合"点表头全选"的常见习惯; 部分勾选时显示为半选状态。

    勾选框用真实的 QCheckBox 控件浮在表头上: 表头自绘在全局样式表下
    会被样式背景覆盖导致看不见, 控件方式在各主题下都能正常显示。
    """

    toggle_all = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self._check_state = Qt.Checked
        self._box = None
        self.setSectionsClickable(True)
        self.setHighlightSections(False)
        # 列宽或表头高度变化时重新摆放勾选框
        self.sectionResized.connect(lambda *args: self.place_box())

    def attach_box(self, box):
        """绑定浮在表头上的勾选框控件

        参数:
            box: QCheckBox, 父控件必须是本表头
        """
        self._box = box
        self.place_box()

    def place_box(self):
        """把勾选框居中摆放到第一列表头内

        第一列被横向滚动移出视野时隐藏勾选框, 避免它浮在别的列上面。
        """
        if self._box is None:
            return
        left = self.sectionViewportPosition(_COL_CHECK)
        size = self.sectionSize(_COL_CHECK)
        if left + size <= 0 or left >= self.viewport().width():
            self._box.setVisible(False)
            return
        self._box.setVisible(True)
        x = left + (size - self._box.width()) // 2
        y = (self.height() - self._box.height()) // 2
        self._box.move(max(0, x), max(0, y))

    def resizeEvent(self, event):
        """表头尺寸变化时重新摆放勾选框"""
        super().resizeEvent(event)
        self.place_box()

    def set_check_state(self, state):
        """更新表头勾选框状态（全选 / 半选 / 未选）

        参数:
            state: Qt.Checked / Qt.PartiallyChecked / Qt.Unchecked
        """
        changed = state != self._check_state
        self._check_state = state
        # 即使状态没变也校正一次控件: 用户点击后控件可能先自行转到下一档,
        # 若这里直接返回, 控件会停留在与实际勾选情况不符的状态
        if self._box is not None and self._box.checkState() != state:
            self._box.blockSignals(True)
            self._box.setCheckState(state)
            self._box.blockSignals(False)
        if changed:
            self.viewport().update()

    def check_state(self):
        """返回表头勾选框当前状态"""
        return self._check_state

    def mousePressEvent(self, event):
        """点击第一列表头时切换全选, 其它列保持默认行为"""
        if (event.button() == Qt.LeftButton
                and self.logicalIndexAt(event.pos()) == _COL_CHECK):
            self.toggle_all.emit(self._check_state != Qt.Checked)
            return
        super().mousePressEvent(event)


class TableExportDialog(StyledDialog):
    """导出表配置对话框（目录 + 注释 + 字段勾选 + 可选字段配置）

    参数:
        columns: 表字段定义列表（get_columns 的返回值, 两种格式都需要）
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
        subtitle = (f"表 {self.table}: 选择输出目录, 勾选需要导出的字段, "
                    f"可修改字段名、类型与长度。"
                    if self.is_dbf else
                    f"表 {self.table}: 选择输出目录并勾选需要导出的字段, "
                    f"文件名按 表名[_时间戳][_注释] 生成。")
        self.add_header(self.windowTitle(), subtitle)

        # 输出目录与命名配置放在最上面: 导出前就能看到最终文件名
        self.output_row = ExportPathRow(
            label_text="输出目录", suffix=f".{self.fmt}", base=self.table, parent=self)
        self.output_row.set_directory(default_dir)
        self._root_layout.addWidget(self.output_row)

        if self.is_dbf:
            self._root_layout.addWidget(self._build_encoding_row())

        self._build_field_table()

        if not self.is_dbf:
            hint = QLabel("提示: 仅导出勾选的字段, 点击表头勾选框可全选/全不选; "
                          "大表分页写出, 不需要配置字段类型。")
            hint.setWordWrap(True)
            hint.setStyleSheet("color: #6b7280;")
            self._root_layout.addWidget(hint)
            self.add_button_row(
                [("确定", self._on_accept, "primaryBtn", True),
                 ("取消", self.reject, "", False)])
            return

        hint = QLabel(
            "提示: 点击表头勾选框可全选/全不选; DBF 字段名最多 10 个字符, "
            "只能是字母/数字/下划线; 字符型长度按所选编码的字节数计算"
            "(GBK 一个汉字占 2 字节, UTF-8 占 3 字节); "
            f"单个 DBF 最多 {DBF_MAX_FIELDS} 个字段, 记录总宽不超过 {DBF_MAX_RECORD_BYTES} 字节。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #6b7280;")
        self._root_layout.addWidget(hint)

        self.add_button_row(
            [("确定", self._on_accept, "primaryBtn", True),
             ("取消", self.reject, "", False)],
            left_buttons=[("恢复默认", self._restore_defaults, "")])

    def _build_encoding_row(self):
        """构建 DBF 文本编码选择行

        默认 GBK（简体中文最常见）; 中文内容按所选编码写入,
        字段长度也按该编码的字节数计算, 避免中文被截断。

        返回:
            QWidget: 编码选择行
        """
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        label = QLabel("编码")
        label.setFixedWidth(64)
        label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        label.setStyleSheet("color: #4b5563;")

        self.encoding_combo = QComboBox()
        for code, _encoding, text in DBF_ENCODINGS:
            self.encoding_combo.addItem(text, code)
        index = self.encoding_combo.findData(DBF_DEFAULT_CODEPAGE)
        if index >= 0:
            self.encoding_combo.setCurrentIndex(index)
        self.encoding_combo.setToolTip(
            "DBF 文件的文本编码, 中文内容按该编码写入; 导出的文件用其它软件打开乱码时"
            "可以换成对应编码重新导出")

        layout.addWidget(label)
        layout.addWidget(self.encoding_combo, 0)
        layout.addStretch(1)
        return row

    def current_codepage(self):
        """返回当前选择的 DBF 编码

        返回:
            str: dbf 代码页名; 非 DBF 导出时返回默认编码
        """
        if not self.is_dbf:
            return DBF_DEFAULT_CODEPAGE
        return self.encoding_combo.currentData() or DBF_DEFAULT_CODEPAGE

    def _build_field_table(self):
        """创建字段选择表

        第一列表头是勾选框, 点击即可全选 / 全不选;
        Excel 只需要勾选字段, 表格显示勾选/字段名/类型三列;
        DBF 在勾选列后追加可编辑的导出字段名、类型、长度与小数位。
        """
        headers = (["", "原字段名", "原类型"] if not self.is_dbf else
                   ["", "原字段名", "原类型", "导出字段名", "类型", "长度", "小数位"])
        self.field_table = QTableWidget(0, len(headers))

        # 自定义表头: 第一列放勾选框, 代替原来的"全选 / 全不选"按钮
        header = _CheckHeader(self.field_table)
        header.toggle_all.connect(self._set_all_checked)
        self.field_table.setHorizontalHeader(header)
        self.field_table.setHorizontalHeaderLabels(headers)
        self.field_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.field_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.field_table.verticalHeader().setVisible(False)
        self.field_table.setShowGrid(False)
        self.field_table.setAlternatingRowColors(True)
        # 勾选状态变化时同步表头的全选 / 半选状态
        self.field_table.itemChanged.connect(self._on_field_item_changed)

        # 表头第一列的真实勾选框: 点击即全选 / 全不选, 半选表示只选了一部分
        self.header_check = QCheckBox(header)
        self.header_check.setTristate(True)
        self.header_check.setCheckState(Qt.Checked)
        self.header_check.setToolTip("全选 / 全不选（导出该列所有字段）")
        self.header_check.setCursor(Qt.PointingHandCursor)
        self.header_check.setFixedSize(20, 20)
        self.header_check.clicked.connect(self._on_header_check_clicked)
        header.attach_box(self.header_check)
        # 横向滚动会改变第一列的位置, 跟着重新摆放勾选框
        self.field_table.horizontalScrollBar().valueChanged.connect(
            lambda _value: header.place_box())

        header.setSectionResizeMode(_COL_CHECK, QHeaderView.Fixed)
        header.setSectionResizeMode(_COL_SOURCE, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(_COL_SOURCE_TYPE, QHeaderView.ResizeToContents)
        self.field_table.setColumnWidth(_COL_CHECK, 44)
        if self.is_dbf:
            header.setSectionResizeMode(_COL_NAME, QHeaderView.Stretch)
            # 类型/长度/小数位用固定宽度, 避免数字被微调按钮挤到显示不全
            header.setSectionResizeMode(_COL_TYPE, QHeaderView.Fixed)
            header.setSectionResizeMode(_COL_LENGTH, QHeaderView.Fixed)
            header.setSectionResizeMode(_COL_DECIMAL, QHeaderView.Fixed)
            self.field_table.setColumnWidth(_COL_TYPE, 118)
            self.field_table.setColumnWidth(_COL_LENGTH, 96)
            self.field_table.setColumnWidth(_COL_DECIMAL, 96)
        else:
            # Excel 没有导出字段名配置, 类型列占满剩余宽度即可
            header.setSectionResizeMode(_COL_SOURCE, QHeaderView.Stretch)
            header.setSectionResizeMode(_COL_SOURCE_TYPE, QHeaderView.Fixed)
            self.field_table.setColumnWidth(_COL_SOURCE_TYPE, 200)

        self._root_layout.addWidget(self.field_table, 1)

    def _populate(self):
        """按表结构填充字段表（默认全部勾选）"""
        self.field_table.setRowCount(0)

        if not self.is_dbf:
            self._populate_plain_fields()
            self._sync_header_state()
            return

        for row, field in enumerate(self._defaults):
            self.field_table.insertRow(row)
            self.field_table.setItem(row, _COL_CHECK, self._check_item())

            source_item = QTableWidgetItem(field['source'])
            source_item.setFlags(Qt.ItemIsEnabled)
            source_item.setToolTip(field['source'])
            self.field_table.setItem(row, _COL_SOURCE, source_item)

            type_item = QTableWidgetItem(field['source_type'])
            type_item.setFlags(Qt.ItemIsEnabled)
            type_item.setToolTip(field['source_type'])
            self.field_table.setItem(row, _COL_SOURCE_TYPE, type_item)

            name_edit = QLineEdit(field['name'])
            name_edit.setMaxLength(10)
            self.field_table.setCellWidget(row, _COL_NAME, name_edit)

            type_combo = QComboBox()
            for code, label in DBF_FIELD_TYPES:
                type_combo.addItem(label, code)
            index = type_combo.findData(field['type'])
            type_combo.setCurrentIndex(index if index >= 0 else 0)
            type_combo.setMinimumWidth(110)
            self.field_table.setCellWidget(row, _COL_TYPE, type_combo)

            length_spin = QSpinBox()
            length_spin.setRange(1, DBF_MAX_CHARS)
            length_spin.setValue(field['length'])
            length_spin.setMinimumWidth(90)
            self.field_table.setCellWidget(row, _COL_LENGTH, length_spin)

            decimal_spin = QSpinBox()
            decimal_spin.setRange(0, 18)
            decimal_spin.setValue(field['decimal'])
            decimal_spin.setMinimumWidth(90)
            self.field_table.setCellWidget(row, _COL_DECIMAL, decimal_spin)

            type_combo.currentIndexChanged.connect(
                lambda _index, r=row: self._apply_type_limits(r))
            self._apply_type_limits(row)
            self.field_table.setRowHeight(row, 30)

        self._sync_header_state()

    def _populate_plain_fields(self):
        """填充 Excel 的字段列表（只有勾选/字段名/类型, 不可编辑）"""
        for row, column in enumerate(self.columns):
            self.field_table.insertRow(row)
            self.field_table.setItem(row, _COL_CHECK, self._check_item())

            source_item = QTableWidgetItem(str(column.get('name', '')))
            source_item.setFlags(Qt.ItemIsEnabled)
            source_item.setToolTip(str(column.get('name', '')))
            self.field_table.setItem(row, _COL_SOURCE, source_item)

            type_item = QTableWidgetItem(str(column.get('type', '')))
            type_item.setFlags(Qt.ItemIsEnabled)
            type_item.setToolTip(str(column.get('type', '')))
            self.field_table.setItem(row, _COL_SOURCE_TYPE, type_item)

            self.field_table.setRowHeight(row, 26)

    def _check_item(self, checked=True):
        """创建带勾选框的表格项

        参数:
            checked: 是否默认勾选

        返回:
            QTableWidgetItem: 可勾选的项
        """
        item = QTableWidgetItem()
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
        item.setToolTip("勾选后导出该字段")
        return item

    def _set_all_checked(self, checked):
        """全选 / 全不选（表头勾选框点击时调用）

        参数:
            checked: True 全选, False 全不选
        """
        state = Qt.Checked if checked else Qt.Unchecked
        for row in range(self.field_table.rowCount()):
            item = self.field_table.item(row, _COL_CHECK)
            if item is not None:
                item.setCheckState(state)
        self._sync_header_state()

    def _on_header_check_clicked(self, checked):
        """表头勾选框被点击: 全选 / 全不选

        三态勾选框点击后会先自行转到下一档, 这里按点击结果统一处理:
        变成勾选则全选, 其余情况全不选, 最终状态由 _sync_header_state 校正。

        参数:
            checked: 点击后是否处于勾选状态
        """
        self._set_all_checked(bool(checked))

    def _on_field_item_changed(self, item):
        """字段勾选变化时同步表头勾选框状态

        参数:
            item: 发生变化的表格项
        """
        if item is not None and item.column() == _COL_CHECK:
            self._sync_header_state()

    def _sync_header_state(self):
        """按当前勾选情况更新表头: 全选 / 半选 / 未选"""
        total = self.field_table.rowCount()
        checked = 0
        for row in range(total):
            item = self.field_table.item(row, _COL_CHECK)
            if item is not None and item.checkState() == Qt.Checked:
                checked += 1

        if total == 0 or checked == 0:
            state = Qt.Unchecked
        elif checked == total:
            state = Qt.Checked
        else:
            state = Qt.PartiallyChecked

        header = self.field_table.horizontalHeader()
        if isinstance(header, _CheckHeader):
            header.set_check_state(state)

    def _restore_defaults(self):
        """恢复为按表结构推断的默认配置（字段全部勾选）"""
        self._populate()

    def _apply_type_limits(self, row):
        """按字段类型限制长度/小数位的取值范围

        参数:
            row: 行号
        """
        combo = self.field_table.cellWidget(row, _COL_TYPE)
        length_spin = self.field_table.cellWidget(row, _COL_LENGTH)
        decimal_spin = self.field_table.cellWidget(row, _COL_DECIMAL)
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

        文件名按当前勾选生成: 默认带时间戳, 取消后同名文件会被覆盖。

        返回:
            str: 目录 + 按规则生成的文件名; 未填目录时返回空字符串
        """
        return self.output_row.build_path()

    def get_selected_columns(self):
        """收集勾选的源字段名（按表中原有顺序）

        返回:
            list: 源字段名列表; 未勾选任何字段时返回空列表
        """
        selected = []
        for row in range(self.field_table.rowCount()):
            check_item = self.field_table.item(row, _COL_CHECK)
            if check_item is None or check_item.checkState() != Qt.Checked:
                continue
            source_item = self.field_table.item(row, _COL_SOURCE)
            if source_item is not None:
                selected.append(source_item.text())
        return selected

    def get_fields(self):
        """收集并校验勾选的 DBF 字段配置（仅 DBF 需要）

        未勾选的行直接跳过, 不参与字段名/长度校验, 也不计入记录总宽。

        返回:
            list: [{'source','name','type','length','decimal'}, ...]; 校验失败返回 None
        """
        if not self.is_dbf:
            return []

        fields = []
        used_names = set()
        total_width = 0

        for row in range(self.field_table.rowCount()):
            check_item = self.field_table.item(row, _COL_CHECK)
            if check_item is None or check_item.checkState() != Qt.Checked:
                continue

            source_item = self.field_table.item(row, _COL_SOURCE)
            source = source_item.text() if source_item is not None else ''

            name_edit = self.field_table.cellWidget(row, _COL_NAME)
            type_combo = self.field_table.cellWidget(row, _COL_TYPE)
            length_spin = self.field_table.cellWidget(row, _COL_LENGTH)
            decimal_spin = self.field_table.cellWidget(row, _COL_DECIMAL)

            name = name_edit.text().strip().upper()
            if not _FIELD_NAME_RE.match(name):
                warning(self, "字段名无效",
                        f"字段『{source}』的导出字段名『{name}』无效: "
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
                'source': source,
                'name': name,
                'type': field_type,
                'length': length,
                'decimal': decimal,
            })

        if not fields:
            warning(self, "没有字段", "请至少勾选一个需要导出的字段。")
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

        if not self.get_selected_columns():
            warning(self, "没有选择字段", "请至少勾选一个需要导出的字段。")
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
