# -*- coding: utf-8 -*-
"""
设计表对话框（修改表结构, 仿 Navicat）
展示字段名/类型/长度/小数位/是否允许空, 支持新增字段、删除字段、修改字段定义,
确认后生成并执行 ALTER TABLE 语句。
作者: user-lwl
时间: 2026-11-23 12:20
"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHeaderView,
                             QLabel, QLineEdit, QSpinBox, QTableWidget,
                             QTableWidgetItem)

from core.exporter import DBF_FIELD_TYPES
from ui.dialog_base import StyledDialog
from ui.msgbox import confirm, error as show_error, info, success, warning
from ui.widgets import make_form_row

# 界面类型选择（与各库 DDL 映射对应）
FIELD_TYPES = DBF_FIELD_TYPES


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
        super().__init__(parent, title=title, width=880)
        self.client = client
        self.schema = schema
        self.table = table or ''
        self.original = {}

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
                "填写表名并定义字段; 保存后即按当前字段创建表。")
            self.table_name_edit = QLineEdit()
            self.table_name_edit.setPlaceholderText("表名, 例如 T_DEMO")
            self._root_layout.addWidget(make_form_row("表名", self.table_name_edit))
        else:
            self.add_header(
                f"设计表 {self.schema}.{self.table}",
                "可新增、删除字段, 或修改字段类型/长度/非空; 字段名不支持重命名。")

        self.field_table = QTableWidget(0, 6)
        self.field_table.setHorizontalHeaderLabels(
            ["字段名", "类型", "长度", "小数位", "允许空", "主键"])
        self.field_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.field_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.field_table.verticalHeader().setVisible(False)
        self.field_table.setShowGrid(False)
        self.field_table.setAlternatingRowColors(True)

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
        self._root_layout.addWidget(self.field_table, 1)

        hint = QLabel(
            "提示: 主键字段请勿删除或改为允许空; 大表修改字段类型可能耗时较长。"
            "新增字段若无默认值, 应允许为空。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #6b7280;")
        self._root_layout.addWidget(hint)

        self.add_button_row(
            [("创建表" if self.is_new else "保存修改", self._on_accept, "primaryBtn", True),
             ("取消", self.reject, "", False)],
            left_buttons=[("新增字段", self.add_field, ""),
                          ("删除选中字段", self.remove_field, "dangerBtn")])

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
        """读取并展示表结构"""
        try:
            columns = self.client.get_table_structure(self.schema, self.table)
        except Exception as e:
            show_error(self, "读取结构失败", str(e))
            return

        self.original = {str(col['name']): col for col in columns}
        self.field_table.setRowCount(0)

        for row, column in enumerate(columns):
            self._insert_row(row, column)

        if not columns:
            info(self, "没有字段", "未读取到字段信息。")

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

        nullable_box = QCheckBox()
        nullable_box.setChecked(bool(column.get('nullable', True)))
        self.field_table.setCellWidget(row, 4, nullable_box)

        pk_item = QTableWidgetItem("是" if column.get('is_pk') else "")
        pk_item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
        pk_item.setTextAlignment(Qt.AlignCenter)
        self.field_table.setItem(row, 5, pk_item)

        type_combo.currentIndexChanged.connect(
            lambda _index, target=row: self._apply_type_limits(target))
        self._apply_type_limits(row)
        self.field_table.setRowHeight(row, 30)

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

        item = self.field_table.item(row, 0)
        meta = item.data(Qt.UserRole) or {}
        if meta.get('is_pk'):
            warning(self, "不能删除主键", "主键字段需要先删除主键约束后才能删除。")
            return

        self.field_table.removeRow(row)

    # ================= 提交 =================
    def _collect_fields(self):
        """读取界面上的字段定义

        返回:
            list: [{'name','type','length','decimal','nullable','origin'}, ...]（校验失败返回 None）
        """
        fields = []
        used = set()

        for row in range(self.field_table.rowCount()):
            name_item = self.field_table.item(row, 0)
            combo = self.field_table.cellWidget(row, 1)
            length_spin = self.field_table.cellWidget(row, 2)
            decimal_spin = self.field_table.cellWidget(row, 3)
            nullable_box = self.field_table.cellWidget(row, 4)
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

            meta = name_item.data(Qt.UserRole) or {}
            fields.append({
                'name': name,
                'type': combo.currentData(),
                'length': int(length_spin.value()),
                'decimal': int(decimal_spin.value()),
                'nullable': bool(nullable_box.isChecked()),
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

    def _on_accept(self):
        """校验并执行建表 / 表结构变更"""
        if self.is_new:
            self._create_table()
            return

        fields = self._collect_fields()
        if fields is None:
            return

        add, modify, drop = self._collect_changes(fields)
        if not add and not modify and not drop:
            info(self, "没有变更", "表结构未发生变化。")
            return

        lines = []
        if add:
            lines.append(f"新增 {len(add)} 个字段: " + ", ".join(c['name'] for c in add))
        if modify:
            lines.append(f"修改 {len(modify)} 个字段: " + ", ".join(c['name'] for c in modify))
        if drop:
            lines.append(f"删除 {len(drop)} 个字段: " + ", ".join(drop))
        summary = "\n".join(lines)

        if not confirm(self, "确认修改表结构", f"{summary}\n\n确定执行吗？"):
            return

        ok, message = self.client.alter_table(
            self.schema, self.table, add_columns=add,
            modify_columns=modify, drop_columns=drop)
        if not ok:
            show_error(self, "修改失败", message)
            return

        success(self, "修改成功", message)
        self.accept()

    def _create_table(self):
        """按界面填写的内容创建新表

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

        columns = [{'name': f['name'], 'type': f['type'], 'length': f['length'],
                    'decimal': f['decimal'], 'nullable': f['nullable']} for f in fields]
        summary = ", ".join(f"{c['name']}({c['type']},{c['length']})" for c in columns[:8])
        if len(columns) > 8:
            summary += f" ... 共 {len(columns)} 个字段"

        if not confirm(self, "确认建表",
                       f"将在 {self.schema} 中创建表 {table_name}:\n{summary}\n\n确定创建吗？"):
            return

        ok, message = self.client.create_table(self.schema, table_name, columns)
        if not ok:
            show_error(self, "创建失败", message)
            return

        self.table = table_name
        success(self, "创建成功", message)
        self.accept()
