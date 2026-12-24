# -*- coding: utf-8 -*-
"""
设计表对话框（修改表结构）
包含「字段」「索引」两个页签:
    1. 字段页签: 展示字段名/类型/长度/小数位/是否允许空/主键, 支持新增字段、
       删除字段、修改字段定义, 主键通过勾选复选框设置（支持联合主键）;
    2. 索引页签: 查看、新增、删除和修改普通索引与唯一索引。
确认后生成并执行 ALTER TABLE / CREATE INDEX / DROP INDEX 语句。
作者: user-lwl
时间: 2026-12-24 10:35
"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout,
                             QHeaderView, QLabel, QLineEdit, QPushButton, QSpinBox,
                             QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout,
                             QWidget)

from core.exporter import DBF_FIELD_TYPES
from ui.dialog_base import StyledDialog
from ui.msgbox import confirm, error as show_error, info, success, warning
from ui.widgets import make_form_row

# 界面类型选择（与各库 DDL 映射对应）
FIELD_TYPES = DBF_FIELD_TYPES


class ClickableLineEdit(QLineEdit):
    """只读输入框: 点击时触发回调（用于打开索引字段勾选对话框）

    作者: user-lwl
    时间: 2026-12-24 16:20
    """

    def __init__(self, on_click, parent=None):
        super().__init__(parent)
        self._on_click = on_click
        self.setReadOnly(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)

    def mouseReleaseEvent(self, event):
        """左键点击释放时打开字段勾选对话框"""
        if event.button() == Qt.LeftButton:
            self._on_click()
        super().mouseReleaseEvent(event)


class TableStructureDialog(StyledDialog):
    """设计表 / 新建表对话框

    参数:
        client: 已连接的数据库客户端
        schema: 库名/Schema
        table: 表名; 传入 None 表示新建表
        parent: 父窗口
    """

    def __init__(self, client, schema, table=None, parent=None):
        self.is_new = not table
        title = f"新建表 - {schema}" if self.is_new else f"设计表 - {schema}.{table}"
        super().__init__(parent, title=title, width=900)
        self.client = client
        self.schema = schema
        self.table = table or ''
        self.original = {}
        self.original_pk = []
        self.original_indexes = {}

        self._build_ui()
        if self.is_new:
            self._init_new_table()
        else:
            self._load_structure()

    # ================= 界面 =================
    def _build_ui(self):
        """初始化界面"""
        if self.is_new:
            self.add_header(
                f"在 {self.schema} 中新建表",
                "填写表名并定义字段、主键与索引; 保存后即按当前设计创建表。")
            self.table_name_edit = QLineEdit()
            self.table_name_edit.setPlaceholderText("表名, 例如 T_DEMO")
            self._root_layout.addWidget(make_form_row("表名", self.table_name_edit))
        else:
            self.add_header(
                f"设计表 {self.schema}.{self.table}",
                "可切换「字段」「索引」两个页签: 修改字段类型/长度/非空, "
                "勾选主键列, 查看与编辑普通索引; 字段名不支持重命名。")

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_fields_page(), "字段")
        self.tabs.addTab(self._build_indexes_page(), "索引")
        self._root_layout.addWidget(self.tabs, 1)

        self.add_button_row(
            [("创建表" if self.is_new else "保存修改", self._on_accept, "primaryBtn", True),
             ("取消", self.reject, "", False)])

    def _build_fields_page(self):
        """构建字段页签

        返回:
            QWidget: 字段页签容器

        作者: user-lwl
        时间: 2026-12-24 10:35
        """
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.field_table = QTableWidget(0, 6)
        self.field_table.setHorizontalHeaderLabels(
            ["字段名", "类型", "长度", "小数位", "允许空", "主键"])
        self.field_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.field_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.field_table.verticalHeader().setVisible(False)
        self.field_table.setShowGrid(False)
        self.field_table.setAlternatingRowColors(True)
        self.field_table.setMinimumHeight(230)

        header = self.field_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.setSectionResizeMode(2, QHeaderView.Fixed)
        header.setSectionResizeMode(3, QHeaderView.Fixed)
        header.setSectionResizeMode(4, QHeaderView.Fixed)
        header.setSectionResizeMode(5, QHeaderView.Fixed)
        self.field_table.setColumnWidth(1, 118)
        self.field_table.setColumnWidth(2, 96)
        self.field_table.setColumnWidth(3, 96)
        self.field_table.setColumnWidth(4, 86)
        self.field_table.setColumnWidth(5, 70)
        layout.addWidget(self.field_table, 1)

        button_row = QHBoxLayout()
        button_row.setSpacing(8)
        add_btn = QPushButton("新增字段")
        add_btn.clicked.connect(self.add_field)
        remove_btn = QPushButton("删除选中字段")
        remove_btn.setObjectName("dangerBtn")
        remove_btn.clicked.connect(self.remove_field)
        button_row.addWidget(add_btn)
        button_row.addWidget(remove_btn)
        button_row.addStretch(1)
        layout.addLayout(button_row)

        hint = QLabel(
            "提示: 勾选「主键」列可设置主键（支持多字段联合主键），主键字段会自动设为非空; "
            "新增字段若无默认值, 应允许为空; 大表修改字段类型可能耗时较长。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #6b7280;")
        layout.addWidget(hint)
        return page

    def _build_indexes_page(self):
        """构建索引页签

        返回:
            QWidget: 索引页签容器

        作者: user-lwl
        时间: 2026-12-24 10:35
        """
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.index_table = QTableWidget(0, 3)
        self.index_table.setHorizontalHeaderLabels(["索引名", "字段（逗号分隔）", "唯一"])
        self.index_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.index_table.setEditTriggers(
            QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.index_table.verticalHeader().setVisible(False)
        self.index_table.setShowGrid(False)
        self.index_table.setAlternatingRowColors(True)
        self.index_table.setMinimumHeight(230)

        header = self.index_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.Fixed)
        self.index_table.setColumnWidth(0, 220)
        self.index_table.setColumnWidth(2, 80)
        layout.addWidget(self.index_table, 1)

        button_row = QHBoxLayout()
        button_row.setSpacing(8)
        add_btn = QPushButton("新增索引")
        add_btn.clicked.connect(self.add_index)
        remove_btn = QPushButton("删除选中索引")
        remove_btn.setObjectName("dangerBtn")
        remove_btn.clicked.connect(self.remove_index)
        button_row.addWidget(add_btn)
        button_row.addWidget(remove_btn)
        button_row.addStretch(1)
        layout.addLayout(button_row)

        hint = QLabel(
            "提示: 主键请在「字段」页签勾选「主键」列设置; 这里管理普通索引与唯一索引, "
            "点击索引字段输入框从当前字段中勾选（多字段按字段顺序组成联合索引）; "
            "勾选「唯一」表示创建唯一索引。双击索引名可重命名。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #6b7280;")
        layout.addWidget(hint)
        return page

    # ================= 数据 =================
    def _init_new_table(self):
        """新建表模式: 预置一个可编辑的字段行

        作者: user-lwl
        时间: 2026-11-23 18:40
        """
        self._insert_row(0, {'name': 'ID', 'type': 'N', 'length': 10, 'decimal': 0,
                             'nullable': False, 'is_pk': False})
        self.table_name_edit.setFocus()

    def _load_structure(self):
        """读取并展示表结构与索引"""
        try:
            columns = self.client.get_table_structure(self.schema, self.table)
        except Exception as e:
            show_error(self, "读取结构失败", str(e))
            return

        self.original = {str(col['name']): col for col in columns}
        self.original_pk = [str(col['name']) for col in columns
                            if col.get('is_pk')]
        self.field_table.setRowCount(0)

        for row, column in enumerate(columns):
            self._insert_row(row, column)

        if not columns:
            info(self, "没有字段", "未读取到字段信息。")
        self._load_indexes()

    def _load_indexes(self):
        """读取并展示普通索引

        索引读取失败不影响字段设计, 仍允许修改字段并保存。

        作者: user-lwl
        时间: 2026-12-24 10:35
        """
        indexes = []
        try:
            indexes = self.client.get_indexes(self.schema, self.table) or []
        except Exception as e:
            show_error(self, "读取索引失败", str(e))

        self.original_indexes = {}
        for index in indexes:
            name = str(index.get('name') or '').strip()
            if not name:
                continue
            self.original_indexes[name] = {
                'name': name,
                'columns': [str(col) for col in (index.get('columns') or [])],
                'unique': bool(index.get('unique')),
            }

        self.index_table.setRowCount(0)
        for index in self.original_indexes.values():
            self._insert_index_row(index['name'], index)

    def _row_of_field_widget(self, widget, column):
        """查找字段表格中某个单元格控件所在的行

        参数:
            widget: 单元格控件
            column: 所在列号

        返回:
            int: 行号; 未找到返回 -1
        """
        for row in range(self.field_table.rowCount()):
            if self.field_table.cellWidget(row, column) is widget:
                return row
        return -1

    def _insert_row(self, row, column):
        """在指定行插入字段编辑行

        参数:
            row: 行号
            column: 字段定义（新字段时 name 可为空）
        """
        self.field_table.insertRow(row)

        is_new = not column.get('name')
        name = column.get('name') or self._next_field_name()
        name_item = QTableWidgetItem(str(name))
        name_item.setData(Qt.UserRole, {
            'origin': None if is_new else str(name),
            'is_new': is_new,
            'is_pk': bool(column.get('is_pk')),
        })
        if is_new:
            name_item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsEditable)
        else:
            # 原有字段只读: 改名的语法在各库差异较大, 此处不支持
            name_item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
        self.field_table.setItem(row, 0, name_item)

        type_combo = QComboBox()
        for code, label in FIELD_TYPES:
            type_combo.addItem(label, code)
        index = type_combo.findData(column.get('type', 'C'))
        type_combo.setCurrentIndex(index if index >= 0 else 0)
        type_combo.setMinimumWidth(110)
        self.field_table.setCellWidget(row, 1, type_combo)

        length_spin = QSpinBox()
        length_spin.setRange(1, 4000)
        length_spin.setValue(max(1, int(column.get('length') or 1)))
        length_spin.setMinimumWidth(90)
        self.field_table.setCellWidget(row, 2, length_spin)

        decimal_spin = QSpinBox()
        decimal_spin.setRange(0, 18)
        decimal_spin.setValue(max(0, int(column.get('decimal') or 0)))
        decimal_spin.setMinimumWidth(90)
        self.field_table.setCellWidget(row, 3, decimal_spin)

        is_pk = bool(column.get('is_pk'))
        nullable_box = QCheckBox()
        nullable_box.setChecked(bool(column.get('nullable', True)) and not is_pk)
        if is_pk:
            # 主键字段必须非空, 勾选主键后禁止再勾允许空
            nullable_box.setEnabled(False)
        self.field_table.setCellWidget(row, 4, nullable_box)

        pk_box = QCheckBox()
        pk_box.setChecked(is_pk)
        pk_box.toggled.connect(
            lambda checked, box=nullable_box: self._on_pk_toggled(box, checked))
        self.field_table.setCellWidget(row, 5, pk_box)

        # 通过控件反查行号, 避免删除/插入行后 lambda 中记录的行号失效
        type_combo.currentIndexChanged.connect(
            lambda _index, widget=type_combo: self._apply_limits_for_combo(widget))
        self._apply_type_limits(row)
        self.field_table.setRowHeight(row, 30)

    def _on_pk_toggled(self, nullable_box, checked):
        """主键勾选联动允许空: 主键必须非空

        参数:
            nullable_box: 该行的允许空复选框
            checked: 是否勾选主键

        作者: user-lwl
        时间: 2026-12-24 10:35
        """
        if checked:
            nullable_box.setChecked(False)
            nullable_box.setEnabled(False)
        else:
            nullable_box.setEnabled(True)

    def _apply_limits_for_combo(self, combo):
        """按类型下拉框所在行更新长度与小数位限制

        参数:
            combo: 类型下拉框控件

        作者: user-lwl
        时间: 2026-12-24 10:35
        """
        row = self._row_of_field_widget(combo, 1)
        if row >= 0:
            self._apply_type_limits(row)

    def _next_field_name(self):
        """为新字段生成不重复的默认名"""
        existing = {self.field_table.item(r, 0).text().upper()
                    for r in range(self.field_table.rowCount())
                    if self.field_table.item(r, 0) is not None}
        index = 1
        while True:
            name = f"NEW_COL{index}"
            if name not in existing:
                return name
            index += 1

    def _next_index_name(self):
        """为新索引生成不重复的默认名（兼容 Oracle 11g 30 字符限制）

        返回:
            str: 索引名

        作者: user-lwl
        时间: 2026-12-24 10:35
        """
        existing = set()
        for row in range(self.index_table.rowCount()):
            item = self.index_table.item(row, 0)
            if item is not None:
                existing.add(item.text().strip().upper())

        table_name = ''
        if self.is_new and hasattr(self, 'table_name_edit'):
            table_name = self.table_name_edit.text().strip()
        table_name = table_name or self.table or 'T'
        # 预留 "_序号" 的空间, 避免超过 Oracle 11g 的 30 字符标识符上限
        base = f"IDX_{table_name}"[:24].upper()
        index = 1
        while f"{base}_{index}" in existing:
            index += 1
        return f"{base}_{index}"

    def _apply_type_limits(self, row):
        """按类型限制长度与小数位

        参数:
            row: 行号
        """
        combo = self.field_table.cellWidget(row, 1)
        length_spin = self.field_table.cellWidget(row, 2)
        decimal_spin = self.field_table.cellWidget(row, 3)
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
        else:
            length_spin.setRange(1, 1)
            length_spin.setValue(1)
            decimal_spin.setRange(0, 0)
            decimal_spin.setValue(0)
            decimal_spin.setEnabled(False)

    def add_field(self):
        """新增一个空字段行"""
        row = self.field_table.rowCount()
        self._insert_row(row, {'name': '', 'type': 'C', 'length': 50,
                               'decimal': 0, 'nullable': True, 'is_pk': False})
        self.field_table.selectRow(row)
        self.field_table.editItem(self.field_table.item(row, 0))

    def remove_field(self):
        """删除选中字段行"""
        row = self.field_table.currentRow()
        if row < 0:
            warning(self, "未选中字段", "请先选中要删除的字段。")
            return

        pk_box = self.field_table.cellWidget(row, 5)
        if pk_box is not None and pk_box.isChecked():
            warning(self, "不能删除主键字段", "主键字段需要先取消「主键」勾选后才能删除。")
            return

        self.field_table.removeRow(row)

    def _make_index_fields_widget(self, text):
        """构造索引字段输入框控件（点击即可勾选索引字段）

        参数:
            text: 当前索引字段文本（逗号分隔）

        返回:
            QWidget: 包含只读输入框的容器

        作者: user-lwl
        时间: 2026-12-24 16:35
        """
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(0)

        edit = ClickableLineEdit(
            lambda: self._open_field_selector_for_widget(container))
        edit.setText(text)
        edit.setPlaceholderText("点击选择索引字段")
        edit.setToolTip("点击从当前字段中勾选索引字段")
        edit.setMinimumWidth(80)

        layout.addWidget(edit, 1)
        return container

    def _index_fields_edit(self, row):
        """获取指定索引行的字段输入框

        参数:
            row: 索引表格行号

        返回:
            ClickableLineEdit: 字段输入框; 不存在返回 None
        """
        container = self.index_table.cellWidget(row, 1)
        if container is None:
            return None
        return container.findChild(QLineEdit)

    def _find_index_row_by_widget(self, widget):
        """按字段单元格容器查找索引行号

        参数:
            widget: 字段单元格容器

        返回:
            int: 行号; 未找到返回 -1
        """
        for row in range(self.index_table.rowCount()):
            if self.index_table.cellWidget(row, 1) is widget:
                return row
        return -1

    def _open_field_selector_for_widget(self, container):
        """点击字段单元格后打开字段勾选对话框

        参数:
            container: 字段单元格容器

        作者: user-lwl
        时间: 2026-12-24 16:20
        """
        row = self._find_index_row_by_widget(container)
        if row >= 0:
            self._open_field_selector(row)

    def _open_field_selector(self, row):
        """打开字段勾选对话框并把结果回填到索引字段框

        参数:
            row: 索引表格行号

        作者: user-lwl
        时间: 2026-12-24 16:20
        """
        edit = self._index_fields_edit(row)
        if edit is None:
            return

        fields = self._collect_fields()
        if fields is None:
            return
        if not fields:
            warning(self, "没有字段", "当前表没有可用字段，请先在「字段」页签添加字段。")
            return

        raw = edit.text().replace('，', ',')
        selected = [part.strip() for part in raw.split(',') if part.strip()]
        dialog = IndexFieldDialog(fields, selected, self)
        if dialog.exec_() != dialog.Accepted:
            return
        edit.setText(", ".join(dialog.selected_columns))

    def _insert_index_row(self, name, index=None):
        """在索引表格末尾新增一行

        参数:
            name: 索引名
            index: 已有索引定义; 新建索引时传 None

        作者: user-lwl
        时间: 2026-12-24 16:20
        """
        row = self.index_table.rowCount()
        self.index_table.insertRow(row)

        name_item = QTableWidgetItem(str(name))
        name_item.setData(Qt.UserRole, {
            'origin': index.get('name') if index else None})
        self.index_table.setItem(row, 0, name_item)

        columns_text = ", ".join(index.get('columns') or []) if index else ""
        self.index_table.setCellWidget(
            row, 1, self._make_index_fields_widget(columns_text))

        unique_box = QCheckBox()
        unique_box.setChecked(bool(index.get('unique')) if index else False)
        self.index_table.setCellWidget(row, 2, unique_box)
        self.index_table.setRowHeight(row, 30)

    def add_index(self):
        """新增一个待创建的索引行

        作者: user-lwl
        时间: 2026-12-24 16:20
        """
        self._insert_index_row(self._next_index_name(), None)
        row = self.index_table.rowCount() - 1
        self.index_table.selectRow(row)

    def remove_index(self):
        """删除选中的索引行（保存时从数据库删除）

        作者: user-lwl
        时间: 2026-12-24 10:35
        """
        row = self.index_table.currentRow()
        if row < 0:
            warning(self, "未选中索引", "请先选中要删除的索引。")
            return
        self.index_table.removeRow(row)

    # ================= 提交 =================
    def _collect_fields(self):
        """读取界面上的字段定义

        返回:
            list: [{'name','type','length','decimal','nullable','is_pk','origin'}, ...]
                  （校验失败返回 None）
        """
        fields = []
        used = set()

        for row in range(self.field_table.rowCount()):
            name_item = self.field_table.item(row, 0)
            combo = self.field_table.cellWidget(row, 1)
            length_spin = self.field_table.cellWidget(row, 2)
            decimal_spin = self.field_table.cellWidget(row, 3)
            nullable_box = self.field_table.cellWidget(row, 4)
            pk_box = self.field_table.cellWidget(row, 5)
            if name_item is None or combo is None:
                continue

            name = name_item.text().strip()
            if not name:
                warning(self, "字段名不能为空", f"第 {row + 1} 行字段名为空。")
                return None
            if name.lower() in used:
                warning(self, "字段名重复", f"字段名『{name}』重复。")
                return None
            used.add(name.lower())

            is_pk = bool(pk_box.isChecked()) if pk_box is not None else False
            nullable = bool(nullable_box.isChecked()) if nullable_box is not None else True
            if is_pk:
                # 主键字段必须非空, 即使界面状态异常也按非空处理
                nullable = False

            meta = name_item.data(Qt.UserRole) or {}
            fields.append({
                'name': name,
                'type': combo.currentData(),
                'length': int(length_spin.value()),
                'decimal': int(decimal_spin.value()),
                'nullable': nullable,
                'is_pk': is_pk,
                'origin': meta.get('origin'),
            })

        return fields

    def _collect_changes(self, fields):
        """把当前字段与原始结构对比, 得到增/改/删

        参数:
            fields: _collect_fields 的结果

        返回:
            tuple: (add, modify, drop)
        """
        add, modify = [], []
        current = set()

        for field in fields:
            payload = {
                'name': field['name'],
                'type': field['type'],
                'length': field['length'],
                'decimal': field['decimal'],
                'nullable': field['nullable'],
                'is_pk': field['is_pk'],
            }
            current.add(str(field['origin'] or field['name']))

            if not field['origin']:
                add.append(payload)
                continue

            original = self.original.get(str(field['origin']))
            if original is None:
                add.append(payload)
                continue

            changed = (
                str(original.get('type')) != payload['type']
                or int(original.get('length') or 0) != payload['length']
                or int(original.get('decimal') or 0) != payload['decimal']
                or bool(original.get('nullable', True)) != payload['nullable']
            )
            if changed:
                modify.append(payload)

        drop = [name for name in self.original if name not in current]
        return add, modify, drop

    def _collect_indexes(self, fields):
        """读取并校验界面上的索引定义

        参数:
            fields: _collect_fields 的结果

        返回:
            list: [{'name','columns','unique','origin'}, ...]; 校验失败返回 None

        作者: user-lwl
        时间: 2026-12-24 10:35
        """
        field_map = {field['name'].lower(): field['name'] for field in fields}
        rows = []
        seen_names = set()

        for row in range(self.index_table.rowCount()):
            name_item = self.index_table.item(row, 0)
            cols_edit = self._index_fields_edit(row)
            unique_box = self.index_table.cellWidget(row, 2)
            if name_item is None or cols_edit is None:
                continue

            name = name_item.text().strip()
            if not name:
                warning(self, "索引名不能为空", f"第 {row + 1} 个索引的索引名为空。")
                return None
            if name.upper() == 'PRIMARY':
                warning(self, "索引名无效",
                        "索引名不能为 PRIMARY，主键请在「字段」页签勾选「主键」设置。")
                return None
            if name.lower() in seen_names:
                warning(self, "索引名重复", f"索引名『{name}』重复。")
                return None
            seen_names.add(name.lower())

            raw = cols_edit.text().replace('，', ',')
            parts = [part.strip() for part in raw.split(',') if part.strip()]
            if not parts:
                warning(self, "索引字段不能为空",
                        f"索引『{name}』至少需要填写一个字段。")
                return None

            columns = []
            seen_columns = set()
            for part in parts:
                canonical = field_map.get(part.lower())
                if canonical is None:
                    warning(self, "字段不存在",
                            f"索引『{name}』引用了不存在的字段『{part}』。")
                    return None
                if canonical.lower() in seen_columns:
                    warning(self, "字段重复",
                            f"索引『{name}』中的字段『{canonical}』重复。")
                    return None
                seen_columns.add(canonical.lower())
                columns.append(canonical)

            unique = bool(unique_box.isChecked()) if unique_box is not None else False
            meta = name_item.data(Qt.UserRole) or {}
            origin = meta.get('origin') if isinstance(meta, dict) else None
            if origin not in self.original_indexes:
                origin = None

            rows.append({
                'name': name,
                'columns': columns,
                'unique': unique,
                'origin': origin,
            })

        return rows

    def _collect_index_changes(self, fields):
        """对比索引变化, 得到需新建与删除的索引

        参数:
            fields: _collect_fields 的结果

        返回:
            dict: {'add','drop','new_names','changed_names','removed_names'};
                  校验失败返回 None

        作者: user-lwl
        时间: 2026-12-24 10:35
        """
        rows = self._collect_indexes(fields)
        if rows is None:
            return None

        add, drop = [], []
        new_names, changed_names, removed_names = [], [], []
        seen_origins = set()

        for row in rows:
            payload = {
                'name': row['name'],
                'columns': row['columns'],
                'unique': row['unique'],
            }
            origin = row['origin']
            if origin and origin in self.original_indexes:
                seen_origins.add(origin)
                original = self.original_indexes[origin]
                changed = (
                    str(origin).lower() != row['name'].lower()
                    or [col.lower() for col in original['columns']]
                    != [col.lower() for col in row['columns']]
                    or bool(original['unique']) != row['unique']
                )
                if changed:
                    # 索引改名/改字段/改唯一性: 各库均以删旧建新实现
                    drop.append(origin)
                    add.append(payload)
                    changed_names.append(row['name'])
            else:
                add.append(payload)
                new_names.append(row['name'])

        for original_name in self.original_indexes:
            if original_name not in seen_origins:
                drop.append(original_name)
                removed_names.append(original_name)

        return {
            'add': add,
            'drop': drop,
            'new_names': new_names,
            'changed_names': changed_names,
            'removed_names': removed_names,
        }

    def _on_accept(self):
        """校验并执行建表 / 表结构变更"""
        if self.is_new:
            self._create_table()
            return

        fields = self._collect_fields()
        if fields is None:
            return
        if not fields:
            warning(self, "没有字段", "请至少保留一个字段。")
            return

        index_diff = self._collect_index_changes(fields)
        if index_diff is None:
            return

        add, modify, drop = self._collect_changes(fields)

        current_pk = [field['name'] for field in fields if field.get('is_pk')]
        pk_changed = ([name.lower() for name in current_pk]
                      != [name.lower() for name in self.original_pk])
        primary_key = current_pk if pk_changed else None
        index_changed = bool(index_diff['add'] or index_diff['drop'])

        if not add and not modify and not drop and not pk_changed and not index_changed:
            info(self, "没有变更", "表结构未发生变化。")
            return

        lines = []
        if add:
            lines.append(f"新增 {len(add)} 个字段: " + ", ".join(c['name'] for c in add))
        if modify:
            lines.append(f"修改 {len(modify)} 个字段: " + ", ".join(c['name'] for c in modify))
        if drop:
            lines.append(f"删除 {len(drop)} 个字段: " + ", ".join(drop))
        if pk_changed:
            if current_pk:
                lines.append("设置主键: " + ", ".join(current_pk))
            else:
                lines.append("删除主键")
        if index_diff['new_names']:
            lines.append("新增索引: " + ", ".join(index_diff['new_names']))
        if index_diff['changed_names']:
            lines.append("修改索引: " + ", ".join(index_diff['changed_names']))
        if index_diff['removed_names']:
            lines.append("删除索引: " + ", ".join(index_diff['removed_names']))
        summary = "\n".join(lines)

        if not confirm(self, "确认修改表结构", f"{summary}\n\n确定执行吗？"):
            return

        ok, message = self.client.alter_table(
            self.schema, self.table, add_columns=add,
            modify_columns=modify, drop_columns=drop,
            primary_key=primary_key,
            add_indexes=index_diff['add'], drop_indexes=index_diff['drop'])
        if not ok:
            show_error(self, "修改失败", message)
            return

        success(self, "修改成功", message)
        self.accept()

    def _create_table(self):
        """按界面填写的内容创建新表（含主键与索引）

        作者: user-lwl
        时间: 2026-11-23 18:40
        """
        table_name = self.table_name_edit.text().strip()
        if not table_name:
            warning(self, "表名不能为空", "请填写要创建的表名。")
            self.table_name_edit.setFocus()
            return

        fields = self._collect_fields()
        if fields is None:
            return
        if not fields:
            warning(self, "没有字段", "请至少定义一个字段。")
            return

        index_diff = self._collect_index_changes(fields)
        if index_diff is None:
            return

        columns = [{
            'name': f['name'], 'type': f['type'], 'length': f['length'],
            'decimal': f['decimal'], 'nullable': f['nullable'], 'is_pk': f['is_pk'],
        } for f in fields]
        summary = ", ".join(f"{c['name']}({c['type']},{c['length']})" for c in columns[:8])
        if len(columns) > 8:
            summary += f" ... 共 {len(columns)} 个字段"
        lines = [summary]
        pk_columns = [f['name'] for f in fields if f.get('is_pk')]
        if pk_columns:
            lines.append("主键: " + ", ".join(pk_columns))
        if index_diff['add']:
            lines.append("索引: " + ", ".join(i['name'] for i in index_diff['add']))
        detail = "\n".join(lines)

        if not confirm(self, "确认建表",
                       f"将在 {self.schema} 中创建表 {table_name}:\n{detail}\n\n确定创建吗？"):
            return

        ok, message = self.client.create_table(
            self.schema, table_name, columns, indexes=index_diff['add'])
        if not ok:
            show_error(self, "创建失败", message)
            return

        self.table = table_name
        success(self, "创建成功", message)
        self.accept()


class IndexFieldDialog(StyledDialog):
    """索引字段勾选对话框

    列出当前表的全部字段供勾选, 确认后按字段顺序返回选中字段名列表,
    由设计表窗口写入索引字段输入框, 避免手写字段名出错。

    参数:
        fields: 当前字段定义列表（_collect_fields 的结果）
        selected: 当前索引已选字段名列表（用于回显勾选状态）
        parent: 父窗口

    作者: user-lwl
    时间: 2026-12-24 16:20
    """

    def __init__(self, fields, selected=None, parent=None):
        super().__init__(parent, title="选择索引字段", width=430)
        self._fields = fields or []
        self.selected_columns = []

        selected_lower = {str(col).strip().lower()
                          for col in (selected or []) if str(col).strip()}
        self.add_header(
            "勾选索引字段",
            "勾选需要加入索引的字段，确认后自动填回索引字段框；"
            "多字段按字段列表顺序组成联合索引。")

        list_widget = QWidget()
        list_layout = QVBoxLayout(list_widget)
        list_layout.setContentsMargins(4, 4, 4, 4)
        list_layout.setSpacing(6)

        self._boxes = []
        for field in self._fields:
            name = str(field.get('name') or '')
            checkbox = QCheckBox(f"{name}    {self._type_text(field)}")
            checkbox.setChecked(name.strip().lower() in selected_lower)
            list_layout.addWidget(checkbox)
            self._boxes.append((name, checkbox))
        list_layout.addStretch(1)

        self._root_layout.addWidget(list_widget)
        self._root_layout.addStretch(1)
        self.add_button_row(
            [("确定", self._on_accept, "primaryBtn", True),
             ("取消", self.reject, "", False)])

    @staticmethod
    def _type_text(field):
        """生成字段类型展示文本

        参数:
            field: 字段定义字典

        返回:
            str: 例如 C(50) / N(10,2) / D
        """
        code = str(field.get('type') or 'C')
        if code in ('D', 'L'):
            return code
        length = int(field.get('length') or 0)
        decimal = int(field.get('decimal') or 0)
        if code == 'N' and decimal:
            return f"N({length},{decimal})"
        return f"{code}({length})"

    def _on_accept(self):
        """校验至少勾选一个字段后接受对话框"""
        selected = [name for name, box in self._boxes if box.isChecked()]
        if not selected:
            warning(self, "未选择字段", "请至少勾选一个索引字段。")
            return
        self.selected_columns = selected
        self.accept()
