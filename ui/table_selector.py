# -*- coding: utf-8 -*-
"""
表选择器对话框
基于 StyledDialog 基类: 搜索过滤 + 左右双列表穿梭选择 + 底部计数与按钮区
作者: user-lwl
时间: 2026-11-22 12:10
"""

from PyQt5.QtWidgets import (QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QPushButton,
                             QWidget, QAbstractItemView)
from PyQt5.QtCore import Qt
from typing import List, Optional, Callable

from ui.dialog_base import StyledDialog
from ui.msgbox import error as show_error, confirm as ask_confirm
from ui.widgets import make_hint_label


class TableSelector(StyledDialog):
    """表选择器对话框

    从数据库加载可用表, 支持搜索过滤与双列表穿梭多选。
    """

    def __init__(self, backup_manager, connection_info, current_tables=None, parent=None):
        super().__init__(parent, title="选择备份表", width=760)
        self.backup_manager = backup_manager
        self.connection_info = connection_info
        self.current_tables = current_tables or []
        self.callback = None
        self.selected_tables = []

        self.init_ui()
        self.load_tables()

    def init_ui(self):
        """初始化对话框布局"""
        self.add_header("选择表", "双击表名可快速移动, 支持关键词搜索过滤")

        # 搜索行
        search_row = QWidget()
        search_layout = QHBoxLayout(search_row)
        search_layout.setContentsMargins(0, 0, 0, 0)
        search_layout.setSpacing(10)

        search_label = QLabel("搜索")
        search_label.setFixedWidth(36)
        search_label.setStyleSheet("color: #4b5563;")
        search_layout.addWidget(search_label)

        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("searchInput")
        self.search_edit.setPlaceholderText("输入表名进行搜索...")
        self.search_edit.textChanged.connect(self.filter_tables)
        search_layout.addWidget(self.search_edit, 1)

        self._root_layout.addWidget(search_row)

        # 左右列表 + 中间按钮区
        lists_row = QWidget()
        lists_layout = QHBoxLayout(lists_row)
        lists_layout.setContentsMargins(0, 0, 0, 0)
        lists_layout.setSpacing(10)

        # 左侧: 可用表
        left_col = QVBoxLayout()
        left_label = QLabel("可用表")
        left_label.setStyleSheet("color: #4b5563; font-weight: bold;")
        left_col.addWidget(left_label)

        self.available_list = QListWidget()
        self.available_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.available_list.itemDoubleClicked.connect(self.add_selected_tables)
        left_col.addWidget(self.available_list, 1)
        lists_layout.addLayout(left_col, 1)

        # 中间: 移动按钮列
        middle_col = QVBoxLayout()
        middle_col.addStretch()
        middle_col.setSpacing(6)

        self.add_btn = QPushButton(">")
        self.add_btn.setMinimumWidth(56)
        self.add_btn.clicked.connect(self.add_selected_tables)
        middle_col.addWidget(self.add_btn)

        self.remove_btn = QPushButton("<")
        self.remove_btn.setMinimumWidth(56)
        self.remove_btn.clicked.connect(self.remove_selected_tables)
        middle_col.addWidget(self.remove_btn)

        self.add_all_btn = QPushButton("全部 >")
        self.add_all_btn.setMinimumWidth(56)
        self.add_all_btn.clicked.connect(self.add_all_tables)
        middle_col.addWidget(self.add_all_btn)

        self.remove_all_btn = QPushButton("< 全部")
        self.remove_all_btn.setMinimumWidth(56)
        self.remove_all_btn.clicked.connect(self.remove_all_tables)
        middle_col.addWidget(self.remove_all_btn)

        middle_col.addStretch()
        lists_layout.addLayout(middle_col)

        # 右侧: 已选择表
        right_col = QVBoxLayout()
        right_label = QLabel("已选择表")
        right_label.setStyleSheet("color: #4b5563; font-weight: bold;")
        right_col.addWidget(right_label)

        self.selected_list = QListWidget()
        self.selected_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.selected_list.itemDoubleClicked.connect(self.remove_selected_tables)
        right_col.addWidget(self.selected_list, 1)
        lists_layout.addLayout(right_col, 1)

        self._root_layout.addWidget(lists_row, 1)

        # 底部计数
        self.count_label = make_hint_label("已选择: 0 个表")
        self._root_layout.addWidget(self.count_label)

        # 按钮区
        self.add_button_row(
            [
                ("确定", self.validate_and_accept, "primaryBtn", True),
                ("取消", self.reject, "", False),
            ],
            left_buttons=[
                ("刷新", self.load_tables, ""),
            ],
        )

    def load_tables(self):
        """从数据库加载可用表列表（保留已选项）"""
        self.available_list.clear()

        self.backup_manager.connect_to_database(self.connection_info)

        success_flag, tables, message = self.backup_manager.get_available_tables()

        if success_flag:
            self.all_tables = tables

            for table in tables:
                # 已选中的表不在左侧重复展示
                if table not in self.selected_tables:
                    self.available_list.addItem(self.table_to_item(table))

            self.update_count_label()
        else:
            show_error(self, "加载失败", f"无法加载表列表: {message}")

    def table_to_item(self, table_name):
        """创建携带表名数据的列表项

        参数:
            table_name: 表名

        返回:
            QListWidgetItem: 列表项
        """
        item = QListWidgetItem(table_name)
        item.setData(Qt.UserRole, table_name)
        return item

    def filter_tables(self):
        """按搜索关键词过滤左侧可用表列表"""
        search_text = self.search_edit.text().lower()

        for i in range(self.available_list.count()):
            item = self.available_list.item(i)
            table_name = item.data(Qt.UserRole).lower()

            item.setHidden(search_text not in table_name)

    def add_selected_tables(self):
        """将左侧选中项移入右侧已选列表"""
        selected_items = self.available_list.selectedItems()

        for item in selected_items:
            table_name = item.data(Qt.UserRole)

            if table_name not in self.selected_tables:
                self.selected_tables.append(table_name)
                self.selected_list.addItem(self.table_to_item(table_name))
                self.available_list.takeItem(self.available_list.row(item))

        self.update_count_label()

    def remove_selected_tables(self):
        """将右侧选中项移回左侧可用列表"""
        selected_items = self.selected_list.selectedItems()

        for item in selected_items:
            table_name = item.data(Qt.UserRole)

            if table_name in self.selected_tables:
                self.selected_tables.remove(table_name)
                self.selected_list.takeItem(self.selected_list.row(item))
                self.available_list.addItem(self.table_to_item(table_name))

        self.update_count_label()

    def add_all_tables(self):
        """将左侧全部可见表移入已选列表"""
        for i in range(self.available_list.count() - 1, -1, -1):
            item = self.available_list.item(i)
            if not item.isHidden():
                table_name = item.data(Qt.UserRole)

                if table_name not in self.selected_tables:
                    self.selected_tables.append(table_name)
                    self.selected_list.addItem(self.table_to_item(table_name))

                self.available_list.takeItem(i)

        self.update_count_label()

    def remove_all_tables(self):
        """清空已选列表并将全部表移回左侧"""
        self.selected_tables.clear()
        self.selected_list.clear()
        self.load_tables()

    def update_count_label(self):
        """更新已选择表计数文字"""
        self.count_label.setText(f"已选择: {len(self.selected_tables)} 个表")

    def validate_and_accept(self):
        """确认选择: 未选择任何表时询问是否继续"""
        if not self.selected_tables:
            if not ask_confirm(self, '确认', '没有选择任何表，确定要继续吗？'):
                return

        if self.callback:
            self.callback(self.selected_tables)

        self.accept()

    def get_selected_tables(self) -> List[str]:
        """获取已选表名列表

        返回:
            List[str]: 表名列表
        """
        return self.selected_tables

    def set_callback(self, callback: Callable[[List[str]], None]):
        """设置确认回调函数

        参数:
            callback: 回调函数
        """
        self.callback = callback

    def set_current_tables(self, tables: List[str]):
        """设置当前已选表（编辑场景）

        参数:
            tables: 表名列表
        """
        self.selected_tables = tables.copy()
        self.selected_list.clear()

        for table in tables:
            self.selected_list.addItem(self.table_to_item(table))

        # 从左侧列表移除已选项, 避免重复
        for i in range(self.available_list.count() - 1, -1, -1):
            item = self.available_list.item(i)
            if item.data(Qt.UserRole) in self.selected_tables:
                self.available_list.takeItem(i)

        self.update_count_label()
