# -*- coding: utf-8 -*-
"""
表数据标签页
提供表数据分页浏览、单元格编辑与提交、整表导出（XLSX / DBF）。
作者: user-lwl
时间: 2026-11-22 19:40
"""

import datetime
from decimal import Decimal

from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QPushButton, QComboBox, QTableView, QAbstractItemView,
                             QHeaderView, QMessageBox, QFrame, QProgressBar)
from PyQt5.QtGui import QStandardItemModel, QStandardItem, QBrush, QColor, QFont
from PyQt5.QtCore import Qt, QTimer

from core.db_client import create_client
from core.exporter import FORMAT_XLSX, FORMAT_DBF, export_table
from core.task_runner import TaskRunner
from ui.msgbox import warning, error as show_error, success, confirm
from ui.widgets import Card


class TableTab(QWidget):
    """表数据标签页

    对应一张已打开的表, 支持分页、编辑提交与导出。
    """

    def __init__(self, client, schema, table, config_manager, parent=None, conn_info=None):
        super().__init__(parent)
        self.client = client
        self.schema = schema
        self.table = table
        self.config_manager = config_manager
        # 连接配置: 导出时用于新建独立连接, 避免与页面加载共用同一连接
        self.conn_info = conn_info
        self.runner = TaskRunner(self)

        self.page_index = 0
        self.page_size = config_manager.get_page_size()
        self.total_rows = 0
        self.editable = False
        # 定位方式: pk=主键/ROWID, row=无主键时按整行值匹配
        self.key_mode = 'pk'
        self.key_columns = []
        self.key_values = []
        self.page_rows = []
        self.columns = []
        self._loading = False
        # 正在写入单元格样式: 此时忽略 itemChanged, 避免把样式变更当成用户编辑
        self._styling = False
        # 修改记录: {(row, col): new_value}
        self._changed = {}

        self.init_ui()
        self.reload()

    # ================= 界面 =================
    def init_ui(self):
        """初始化界面布局"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        # 工具栏卡片
        bar_card = Card()
        bar_layout = QHBoxLayout(bar_card)
        bar_layout.setContentsMargins(10, 6, 10, 6)
        bar_layout.setSpacing(8)

        self.title_label = QLabel(f"{self.schema}.{self.table}")
        self.title_label.setStyleSheet("font-weight: bold; font-size: 12px;")
        bar_layout.addWidget(self.title_label)

        self.info_label = QLabel("")
        self.info_label.setStyleSheet("color: #9ca3af;")
        bar_layout.addWidget(self.info_label)
        bar_layout.addStretch()

        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.clicked.connect(self.reload)
        bar_layout.addWidget(self.refresh_btn)

        self.design_btn = QPushButton("设计表")
        self.design_btn.clicked.connect(self.open_structure_dialog)
        bar_layout.addWidget(self.design_btn)

        self.export_btn = QPushButton("导出")
        self.export_btn.setObjectName("primaryBtn")
        self.export_btn.clicked.connect(self.export_table)
        bar_layout.addWidget(self.export_btn)

        # 导出进度条: 默认隐藏, 导出时按实际行数显示进度
        self.export_progress = QProgressBar()
        self.export_progress.setFixedWidth(160)
        self.export_progress.setRange(0, 100)
        self.export_progress.setValue(0)
        self.export_progress.setTextVisible(True)
        self.export_progress.setVisible(False)
        bar_layout.addWidget(self.export_progress)

        layout.addWidget(bar_card)

        # 数据表格卡片
        table_card = Card()
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(8, 8, 8, 8)
        table_layout.setSpacing(6)

        self.model = QStandardItemModel()
        self.view = QTableView()
        self.view.setModel(self.model)
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.view.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.view.verticalHeader().setDefaultSectionSize(24)
        self.view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.view.horizontalHeader().setStretchLastSection(True)
        table_layout.addWidget(self.view, 1)

        # 分页与提交栏
        page_bar = QWidget()
        page_layout = QHBoxLayout(page_bar)
        page_layout.setContentsMargins(0, 2, 0, 0)
        page_layout.setSpacing(8)

        self.prev_btn = QPushButton("上一页")
        self.prev_btn.clicked.connect(self.prev_page)
        page_layout.addWidget(self.prev_btn)

        self.next_btn = QPushButton("下一页")
        self.next_btn.clicked.connect(self.next_page)
        page_layout.addWidget(self.next_btn)

        self.page_label = QLabel("第 1 / 1 页")
        self.page_label.setStyleSheet("color: #4b5563;")
        page_layout.addWidget(self.page_label)

        page_layout.addWidget(QLabel("每页"))
        self.page_size_combo = QComboBox()
        for size in (100, 200, 500, 1000):
            self.page_size_combo.addItem(str(size), size)
        index = self.page_size_combo.findData(self.page_size)
        if index >= 0:
            self.page_size_combo.setCurrentIndex(index)
        self.page_size_combo.currentIndexChanged.connect(self.on_page_size_changed)
        page_layout.addWidget(self.page_size_combo)

        page_layout.addStretch()

        self.change_label = QLabel("")
        self.change_label.setStyleSheet("color: #d97706;")
        page_layout.addWidget(self.change_label)

        self.revert_btn = QPushButton("撤销更改")
        self.revert_btn.setEnabled(False)
        self.revert_btn.clicked.connect(self.revert_changes)
        page_layout.addWidget(self.revert_btn)

        self.submit_btn = QPushButton("提交更改")
        self.submit_btn.setObjectName("primaryBtn")
        self.submit_btn.setEnabled(False)
        self.submit_btn.clicked.connect(self.submit_changes)
        page_layout.addWidget(self.submit_btn)

        table_layout.addWidget(page_bar)
        layout.addWidget(table_card, 1)

        self.model.itemChanged.connect(self.on_item_changed)
        # 编辑结束(回车/失焦)后强制重绘: 个别情况下视图会残留"编辑中"的空白外观
        self.view.itemDelegate().closeEditor.connect(self.on_editor_closed)

    # ================= 数据加载 =================
    def reload(self):
        """重新加载当前页数据"""
        offset = self.page_index * self.page_size

        def _work(progress_cb, message_cb):
            return self.client.fetch_rows(self.schema, self.table, offset, self.page_size)

        def _done(result, error):
            if error:
                show_error(self, "加载失败", f"读取表数据失败:\n{error}")
                return
            self.apply_page(result)

        self.runner.run(_work, on_done=_done, name=f"load-{self.table}")

    def apply_page(self, page):
        """将查询结果填充到表格

        参数:
            page: fetch_rows 返回的数据字典
        """
        self._loading = True
        try:
            self.columns = page['columns']
            self.rows = page['rows']
            self.key_values = page['key_values']
            self.key_columns = page['key_columns']
            self.total_rows = page['total']
            self.editable = page['editable']
            # 定位方式: pk=主键/ROWID, row=无主键时按整行值匹配
            self.key_mode = page.get('key_mode', 'pk')
            self.page_rows = page['rows']
            self._changed = {}

            headers = [c['name'] for c in self.columns]
            self.model.clear()
            self.model.setHorizontalHeaderLabels(headers)

            for col_idx, col in enumerate(self.columns):
                self.model.setHeaderData(col_idx, Qt.Horizontal, col['name'], Qt.ToolTipRole)

            for row in self.rows:
                items = []
                for col_idx, value in enumerate(row):
                    item = QStandardItem(self.format_value(value))
                    item.setEditable(self.editable)
                    if value is None:
                        item.setForeground(QBrush(QColor("#9ca3af")))
                        item.setText("(NULL)")
                        item.setData(None, Qt.UserRole)
                    else:
                        item.setData(value, Qt.UserRole)
                    # 数值右对齐
                    if isinstance(value, (int, float, Decimal)):
                        item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    items.append(item)
                self.model.appendRow(items)

            self.view.resizeColumnsToContents()
            for col_idx in range(self.model.columnCount()):
                if self.view.columnWidth(col_idx) > 260:
                    self.view.setColumnWidth(col_idx, 260)

            # 无主键表按整行匹配更新; 有主键/ROWID 时保持简洁提示
            hint = "  (无主键, 按整行匹配更新)" if self.key_mode == 'row' else ""
            if not self.editable:
                hint = "  (只读)"
            self.info_label.setText(f"{self.total_rows} 行{hint}")
            self.update_pager()
            self.update_change_state()
        finally:
            self._loading = False

    @staticmethod
    def format_value(value):
        """将数据库值格式化用于展示

        参数:
            value: 原始值

        返回:
            str: 展示文本
        """
        if value is None:
            return ""
        if isinstance(value, datetime.datetime):
            return value.strftime('%Y-%m-%d %H:%M:%S')
        if isinstance(value, datetime.date):
            return value.strftime('%Y-%m-%d')
        if isinstance(value, (bytes, bytearray)):
            return f"<二进制 {len(value)} 字节>"
        return str(value)

    # ================= 分页 =================
    def total_pages(self):
        """计算总页数

        返回:
            int: 总页数
        """
        if self.page_size <= 0:
            return 1
        pages = (self.total_rows + self.page_size - 1) // self.page_size
        return max(1, pages)

    def update_pager(self):
        """更新分页按钮状态与页码文本"""
        pages = self.total_pages()
        self.page_label.setText(f"第 {self.page_index + 1} / {pages} 页")
        self.prev_btn.setEnabled(self.page_index > 0)
        self.next_btn.setEnabled(self.page_index + 1 < pages)

    def prev_page(self):
        """翻到上一页（有未提交更改时提示）"""
        if not self.check_pending_changes():
            return
        if self.page_index > 0:
            self.page_index -= 1
            self.reload()

    def next_page(self):
        """翻到下一页（有未提交更改时提示）"""
        if not self.check_pending_changes():
            return
        if self.page_index + 1 < self.total_pages():
            self.page_index += 1
            self.reload()

    def on_page_size_changed(self):
        """每页行数改变: 保存设置并回到第一页"""
        size = self.page_size_combo.currentData()
        if not size:
            return
        self.page_size = int(size)
        self.config_manager.update_settings({'page_size': self.page_size})
        self.page_index = 0
        self.reload()

    def check_pending_changes(self):
        """检查是否有未提交的更改

        返回:
            bool: 允许继续操作返回 True
        """
        if not self._changed:
            return True
        return confirm(self, "未提交的更改",
                       f"当前有 {len(self._changed)} 处修改尚未提交，继续操作将丢失这些修改。是否继续？")

    # ================= 编辑 =================
    def on_item_changed(self, item):
        """单元格编辑事件: 记录变更并高亮

        参数:
            item: 被修改的单元格项
        """
        if self._loading or self._styling or not self.editable:
            return

        row = item.row()
        col = item.column()
        if row >= len(self.page_rows) or col >= len(self.columns):
            return

        original = self.page_rows[row][col]
        new_text = item.text().strip()

        # 与原始值比较（None 显示为 (NULL)）
        original_text = self.format_value(original)
        if new_text == original_text or (original is None and new_text in ("", "(NULL)")):
            self._changed.pop((row, col), None)
            self.schedule_row_style(row)
            self.update_change_state()
            return

        self._changed[(row, col)] = self.coerce_value(new_text, original)
        self.schedule_row_style(row)
        self.update_change_state()

    def on_editor_closed(self, editor=None, hint=None):
        """单元格编辑结束时的收尾处理

        编辑器关闭后主动刷新视口, 避免该单元格按"正在编辑"状态绘制成空白
        （数据其实已经写入模型, 但用户看起来像是数据消失了）。

        参数:
            editor: 关闭的编辑器控件
            hint: 关闭原因（QAbstractItemDelegate.EndEditHint）
        """
        QTimer.singleShot(0, self.view.viewport().update)

    @staticmethod
    def coerce_value(text, original):
        """按原始值类型转换编辑后的文本

        参数:
            text: 用户输入的文本
            original: 原始值（用于推断类型）

        返回:
            转换后的值
        """
        if text == "(NULL)" or text == "":
            if original is None:
                return None
            # 原值非空但用户清空: 字符串列写空串, 其他写 None
            return None if not isinstance(original, str) else ""
        if isinstance(original, bool):
            return text.lower() in ("1", "true", "是", "y", "yes")
        if isinstance(original, int):
            try:
                return int(text)
            except ValueError:
                return text
        if isinstance(original, (float, Decimal)):
            try:
                return float(text)
            except ValueError:
                return text
        return text

    def schedule_row_style(self, row):
        """延迟刷新行高亮（下一轮事件循环执行）

        不能在 itemChanged 槽里同步修改同一行的背景/前景: delegate 此时仍在
        执行 setModelData, 视图的编辑态尚未复位, 提前改样式会打断
        QAbstractItemView 的收尾流程, 刚回车确认的单元格会继续按"编辑中"
        绘制（显示为空白）, 表现为"修改后这一格的数据消失"。
        因此统一延迟到事件循环下一轮再着色。

        参数:
            row: 行号
        """
        QTimer.singleShot(0, lambda r=row: self.refresh_row_style(r))

    def refresh_row_style(self, row):
        """按当前变更集合刷新指定行的背景色

        参数:
            row: 行号
        """
        if row < 0 or row >= self.model.rowCount():
            return
        if any(r == row for r, _ in self._changed):
            self.mark_row_changed(row)
        else:
            self.reset_row_background(row)
        self.view.viewport().update()

    def mark_row_changed(self, row):
        """将被修改的行标记为浅黄色

        自定义背景会盖住选中行的蓝色背景, 而选中文字仍是白色, 导致文字
        与浅黄背景同色不可见（悬停时才因 hover 样式变回深色）,
        所以必须显式指定深色前景。

        参数:
            row: 行号
        """
        self._styling = True
        try:
            for col in range(self.model.columnCount()):
                item = self.model.item(row, col)
                if item is not None:
                    item.setBackground(QBrush(QColor("#fff7e6")))
                    item.setForeground(QBrush(QColor("#111827")))
        finally:
            self._styling = False
        self.view.viewport().update()

    def reset_row_background(self, row):
        """恢复行的默认背景与前景

        参数:
            row: 行号
        """
        has_change = any(r == row for r, _ in self._changed)
        self._styling = True
        try:
            for col in range(self.model.columnCount()):
                item = self.model.item(row, col)
                if item is not None:
                    if has_change:
                        item.setBackground(QBrush(QColor("#fff7e6")))
                        item.setForeground(QBrush(QColor("#111827")))
                    else:
                        item.setBackground(QBrush())
                        # NULL 值保持灰色提示, 其它恢复默认文字色
                        is_null = (row < len(self.page_rows)
                                   and col < len(self.page_rows[row])
                                   and self.page_rows[row][col] is None)
                        if is_null:
                            item.setForeground(QBrush(QColor("#9ca3af")))
                        else:
                            item.setForeground(QBrush())
        finally:
            self._styling = False
        self.view.viewport().update()

    def update_change_state(self):
        """更新变更计数与提交/撤销按钮状态"""
        count = len(self._changed)
        self.change_label.setText(f"{count} 处待提交" if count else "")
        self.submit_btn.setEnabled(count > 0)
        self.revert_btn.setEnabled(count > 0)

    def revert_changes(self):
        """撤销所有未提交修改（重新加载当前页）"""
        if self._changed and confirm(self, "撤销更改", f"确定撤销 {len(self._changed)} 处修改吗？"):
            self.reload()

    def submit_changes(self):
        """提交所有修改到数据库"""
        if not self._changed:
            return
        if not self.key_columns:
            warning(self, "无法提交", "该表没有可用的定位列，暂不支持编辑。")
            return

        # 按行分组变更
        row_changes = {}
        for (row, col), value in self._changed.items():
            col_name = self.columns[col]['name']
            row_changes.setdefault(row, {})[col_name] = value

        def _work(progress_cb, message_cb):
            results = []
            for row, changes in row_changes.items():
                key_values = self.key_values[row]
                ok, msg = self.client.update_row(
                    self.schema, self.table, self.key_columns, key_values, changes,
                    key_mode=self.key_mode)
                results.append((ok, msg))
            return results

        def _done(results, error):
            if error:
                show_error(self, "提交失败", error)
                return
            failures = [msg for ok, msg in results if not ok]
            success_count = len(results) - len(failures)
            if failures:
                show_error(self, "部分提交失败",
                           f"成功 {success_count} 行，失败 {len(failures)} 行:\n" + "\n".join(failures[:5]))
            else:
                success(self, "提交成功", f"已提交 {success_count} 行修改")
            self.reload()

        self.submit_btn.setEnabled(False)
        self.runner.run(_work, on_done=_done, name=f"submit-{self.table}")

    # ================= 导出 =================
    def open_structure_dialog(self):
        """打开设计表对话框, 修改当前表结构

        父对象取主窗口而不是表格标签页自身: 以标签页为父对象居中时,
        弹窗会偏向右侧工作区, 取主窗口才能居中显示。
        """
        from ui.table_structure_dialog import TableStructureDialog
        dialog = TableStructureDialog(self.client, self.schema, self.table,
                                      self.window())
        if dialog.exec_() == dialog.Accepted:
            self.reload()

    def export_table(self):
        """导出整表数据为 XLSX 或 DBF

        空表同样允许导出: 只写出字段结构(表头), 便于用户先拿到模板。
        不再以界面上的行数判断, 一律交由数据库实际读取结果决定。
        """
        # 选择格式
        box = QMessageBox(self)
        box.setWindowTitle("导出表")
        box.setIcon(QMessageBox.Question)
        box.setText(f"将表 {self.schema}.{self.table} 的全部数据导出为：")
        xlsx_btn = box.addButton("Excel (*.xlsx)", QMessageBox.AcceptRole)
        dbf_btn = box.addButton("DBF (*.dbf)", QMessageBox.AcceptRole)
        # 两种格式按钮都用主按钮蓝色, 让用户一眼看出可以点击;
        # QMessageBox 内部按钮无法通过 #primaryBtn 选择器着色, 用内联样式保证生效
        from ui.styles import PRIMARY_BUTTON_QSS
        xlsx_btn.setObjectName("primaryBtn")
        dbf_btn.setObjectName("primaryBtn")
        xlsx_btn.setStyleSheet(PRIMARY_BUTTON_QSS)
        dbf_btn.setStyleSheet(PRIMARY_BUTTON_QSS)
        box.addButton("取消", QMessageBox.RejectRole)
        box.exec_()

        clicked = box.clickedButton()
        if clicked is xlsx_btn:
            fmt = FORMAT_XLSX
        elif clicked is dbf_btn:
            fmt = FORMAT_DBF
        else:
            return

        default_dir = self.config_manager.get_settings().get(
            'default_export_dir', str(__import__('pathlib').Path.home() / 'Desktop'))

        # 选完格式直接进入配置对话框: 目录 + 注释 + 字段勾选 (DBF 还可配字段类型),
        # 不再先弹保存框再弹字段框; 文件名在对话框里按规则预览, 执行时按勾选生成
        try:
            columns = self.client.get_columns(self.schema, self.table)
        except Exception as e:
            show_error(self, "读取字段失败", f"无法读取表字段信息:\n{e}")
            return

        from ui.dbf_export_dialog import TableExportDialog
        dialog = TableExportDialog(columns, self.table, self, fmt=fmt,
                                   default_dir=default_dir)
        if dialog.exec_() != dialog.Accepted:
            return

        dbf_fields = dialog.get_fields() if fmt == FORMAT_DBF else None
        if fmt == FORMAT_DBF and not dbf_fields:
            return

        # DBF 以字段配置里的源字段为准, 保证字段定义与取值下标一一对应
        selected_columns = ([field['source'] for field in dbf_fields] if dbf_fields
                            else dialog.get_selected_columns())
        if not selected_columns:
            return

        file_path = dialog.get_output_path()
        if not file_path:
            return

        # 在界面线程取一次编码, 后台导出线程不再访问控件
        dbf_codepage = dialog.current_codepage() if fmt == FORMAT_DBF else None

        # 记住本次目录, 下次导出默认沿用
        try:
            self.config_manager.save_setting(
                'default_export_dir', dialog.output_row.directory())
        except Exception:
            pass

        self.export_btn.setEnabled(False)
        self.export_btn.setText("导出中...")
        # 先显示忙碌态, 拿到总行数后切换为具体进度
        self.export_progress.setRange(0, 0)
        self.export_progress.setValue(0)
        self.export_progress.setVisible(True)
        # 导出期间借用信息栏展示进度, 结束后恢复行数提示
        original_info = self.info_label.text()

        def _work(progress_cb, message_cb):
            # 导出使用独立连接: 页面首次加载与导出可能并发, 共用同一连接不安全
            export_client = self.client
            temp_client = None
            if self.conn_info:
                temp_client = create_client(self.conn_info)
                ok_conn, msg_conn = temp_client.connect()
                if not ok_conn:
                    return False, f"连接数据库失败: {msg_conn}"
                export_client = temp_client
            try:
                # 空表也允许导出: export_table 内部会按字段结构写出表头
                return export_table(
                    export_client, self.schema, self.table, file_path, fmt,
                    progress_cb=progress_cb, dbf_fields=dbf_fields,
                    selected_columns=selected_columns, dbf_codepage=dbf_codepage)
            finally:
                if temp_client is not None:
                    try:
                        temp_client.close()
                    except Exception:
                        pass

        def _on_progress(current, total, text):
            if total:
                self.export_progress.setRange(0, total)
                self.export_progress.setValue(min(current, total))
            else:
                self.export_progress.setRange(0, 0)
            self.info_label.setText(text or "正在导出...")

        def _done(result, error):
            self.info_label.setText(original_info)
            self.export_btn.setEnabled(True)
            self.export_btn.setText("导出")
            self.export_progress.setVisible(False)
            self.export_progress.setRange(0, 100)
            self.export_progress.setValue(0)
            if error:
                show_error(self, "导出失败", error)
                return
            ok, msg = result
            if ok:
                success(self, "导出成功", msg)
            else:
                show_error(self, "导出失败", msg)

        self.runner.run(_work, on_done=_done, on_progress=_on_progress,
                        name=f"export-{self.table}")
