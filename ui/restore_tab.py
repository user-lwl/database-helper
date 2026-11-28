# -*- coding: utf-8 -*-
"""
还原标签页模块
卡片式布局: 连接状态卡 + 还原类型卡 + 还原文件卡 + 还原设置卡 + 执行卡(进度条/按钮/运行日志)
作者: user-lwl
时间: 2026-11-22 11:20
"""

from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QPushButton, QLineEdit, QFileDialog,
                             QProgressBar, QRadioButton, QButtonGroup,
                             QComboBox, QTextEdit, QSizePolicy)
from PyQt5.QtCore import Qt
from pathlib import Path
from datetime import datetime

from ui.msgbox import warning, error, success, confirm
from ui.widgets import Card, HLine, make_title_label, make_hint_label


class RestoreTab(QWidget):
    """还原标签页

    提供还原类型选择、备份文件选择验证、参数配置、执行控制与运行日志展示。
    """

    def __init__(self, restore_manager, main_window):
        super().__init__()
        self.restore_manager = restore_manager
        self.main_window = main_window
        self.connection_info = None
        self.selected_tables = []

        self.init_ui()

    def init_ui(self):
        """初始化界面布局（外层滚动容器, 小窗口下可纵向滚动查看全部卡片）"""
        from PyQt5.QtWidgets import QScrollArea

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        # 滚动容器: 透明背景、无边框、禁用横向滚动
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        # ===== 还原类型卡片（含数据库连接状态行, 合并原独立连接卡以压缩高度） =====
        type_card = Card()
        type_layout = QVBoxLayout(type_card)
        type_layout.setContentsMargins(10, 6, 10, 6)
        type_layout.setSpacing(5)

        # 首行: 标题 + 右侧连接状态
        type_head = QWidget()
        type_head_layout = QHBoxLayout(type_head)
        type_head_layout.setContentsMargins(0, 0, 0, 0)
        type_head_layout.setSpacing(10)
        type_head_layout.addWidget(make_title_label("还原类型"))
        type_head_layout.addStretch()
        self.connection_label = QLabel("未连接到数据库")
        self.connection_label.setStyleSheet("color: #dc2626; font-weight: bold; font-size: 9px;")
        type_head_layout.addWidget(self.connection_label)
        type_layout.addWidget(type_head)

        self.restore_type_group = QButtonGroup(self)

        self.full_restore_radio = QRadioButton("完整还原（整个数据库）")
        self.full_restore_radio.setChecked(True)
        self.full_restore_radio.toggled.connect(self.on_restore_type_changed)
        self.restore_type_group.addButton(self.full_restore_radio)
        type_layout.addWidget(self.full_restore_radio)

        self.partial_restore_radio = QRadioButton("选择性还原（指定表）")
        self.partial_restore_radio.toggled.connect(self.on_restore_type_changed)
        self.restore_type_group.addButton(self.partial_restore_radio)
        type_layout.addWidget(self.partial_restore_radio)

        # 已选择表行
        table_row = QWidget()
        table_row_layout = QHBoxLayout(table_row)
        table_row_layout.setContentsMargins(18, 0, 0, 0)
        table_row_layout.setSpacing(8)

        self.selected_tables_label = make_hint_label("未选择表")
        table_row_layout.addWidget(self.selected_tables_label)
        table_row_layout.addStretch()

        self.select_tables_btn = QPushButton("选择表")
        self.select_tables_btn.setObjectName("flatBtn")
        self.select_tables_btn.setEnabled(False)
        self.select_tables_btn.clicked.connect(self.show_table_selector)
        table_row_layout.addWidget(self.select_tables_btn)

        type_layout.addWidget(table_row)
        layout.addWidget(type_card)

        # ===== 还原配置卡片（合并原"还原文件"与"还原设置"两卡以压缩高度） =====
        settings_card = Card()
        settings_layout = QVBoxLayout(settings_card)
        settings_layout.setContentsMargins(10, 6, 10, 6)
        settings_layout.setSpacing(5)

        settings_layout.addWidget(make_title_label("还原配置"))

        # 备份文件选择行
        file_row = QWidget()
        file_row_layout = QHBoxLayout(file_row)
        file_row_layout.setContentsMargins(0, 0, 0, 0)
        file_row_layout.setSpacing(10)
        file_label = QLabel("备份文件")
        file_label.setFixedWidth(48)
        file_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        file_label.setStyleSheet("color: #4b5563;")
        self.file_edit = QLineEdit()
        self.file_edit.setPlaceholderText("选择要还原的备份文件...")
        self.file_edit.textChanged.connect(self.update_button_states)
        self.browse_btn = QPushButton("选择文件")
        self.browse_btn.setObjectName("primaryBtn")
        self.browse_btn.clicked.connect(self.browse_restore_file)
        file_row_layout.addWidget(file_label)
        file_row_layout.addWidget(self.file_edit, 1)
        file_row_layout.addWidget(self.browse_btn)
        settings_layout.addWidget(file_row)

        # 验证按钮 + 文件信息同行
        validate_row = QWidget()
        validate_layout = QHBoxLayout(validate_row)
        validate_layout.setContentsMargins(56, 0, 0, 0)
        validate_layout.setSpacing(8)
        self.validate_btn = QPushButton("验证文件")
        self.validate_btn.setEnabled(False)
        self.validate_btn.clicked.connect(self.validate_restore_file)
        validate_layout.addWidget(self.validate_btn)
        self.file_info_label = make_hint_label("选择文件后可进行验证")
        validate_layout.addWidget(self.file_info_label, 1)
        settings_layout.addWidget(validate_row)

        # 还原方法 + 目录对象同行（各占一半, 压缩纵向空间）
        method_dir_row = QWidget()
        method_dir_layout = QHBoxLayout(method_dir_row)
        method_dir_layout.setContentsMargins(0, 0, 0, 0)
        method_dir_layout.setSpacing(12)

        method_label = QLabel("还原方法")
        method_label.setFixedWidth(48)
        method_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        method_label.setStyleSheet("color: #4b5563;")
        self.method_combo = QComboBox()
        self.method_combo.addItems(["Data Pump (impdp)", "传统导入 (imp)"])

        directory_label = QLabel("目录对象")
        directory_label.setFixedWidth(48)
        directory_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        directory_label.setStyleSheet("color: #4b5563;")
        self.directory_edit = QLineEdit("DATA_PUMP_DIR")

        method_dir_layout.addWidget(method_label)
        method_dir_layout.addWidget(self.method_combo, 1)
        method_dir_layout.addSpacing(6)
        method_dir_layout.addWidget(directory_label)
        method_dir_layout.addWidget(self.directory_edit, 1)
        settings_layout.addWidget(method_dir_row)

        # 表存在时行
        action_row = QWidget()
        action_layout = QHBoxLayout(action_row)
        action_layout.setContentsMargins(0, 0, 0, 0)
        action_layout.setSpacing(10)
        action_label = QLabel("表存在时")
        action_label.setFixedWidth(48)
        action_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        action_label.setStyleSheet("color: #4b5563;")
        self.action_combo = QComboBox()
        self.action_combo.addItems(["替换 (REPLACE)", "跳过 (SKIP)", "追加 (APPEND)", "截断 (TRUNCATE)"])
        action_layout.addWidget(action_label)
        action_layout.addWidget(self.action_combo)
        action_layout.addStretch()
        settings_layout.addWidget(action_row)

        layout.addWidget(settings_card)

        # ===== 执行卡片 =====
        run_card = Card()
        run_layout = QVBoxLayout(run_card)
        run_layout.setContentsMargins(10, 6, 10, 6)
        run_layout.setSpacing(5)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        run_layout.addWidget(self.progress_bar)

        status_row = QWidget()
        status_layout = QHBoxLayout(status_row)
        status_layout.setContentsMargins(0, 0, 0, 0)
        self.status_label = QLabel("等待开始")
        self.status_label.setStyleSheet("font-weight: bold; color: #111827;")
        status_layout.addWidget(self.status_label)
        status_layout.addStretch()
        self.progress_hint = make_hint_label("等待任务启动")
        self.progress_hint.setWordWrap(False)
        status_layout.addWidget(self.progress_hint)
        run_layout.addWidget(status_row)

        # 按钮行: 预览 + 开始还原(主) + 取消
        btn_row = QWidget()
        btn_layout = QHBoxLayout(btn_row)
        btn_layout.setContentsMargins(0, 0, 0, 0)
        btn_layout.setSpacing(12)

        self.preview_btn = QPushButton("预览")
        self.preview_btn.setEnabled(False)
        self.preview_btn.clicked.connect(self.preview_restore)
        btn_layout.addWidget(self.preview_btn)

        self.start_btn = QPushButton("开始还原")
        self.start_btn.setObjectName("primaryBtn")
        self.start_btn.setMinimumWidth(86)
        self.start_btn.clicked.connect(self.start_restore)
        self.start_btn.setEnabled(False)
        btn_layout.addWidget(self.start_btn)

        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setMinimumWidth(86)
        self.cancel_btn.clicked.connect(self.cancel_restore)
        self.cancel_btn.setEnabled(False)
        btn_layout.addWidget(self.cancel_btn)

        btn_layout.addStretch()
        run_layout.addWidget(btn_row)

        # 运行日志区
        run_layout.addWidget(HLine())
        run_layout.addWidget(make_title_label("运行日志"))

        self.run_log_text = QTextEdit()
        self.run_log_text.setReadOnly(True)
        self.run_log_text.setProperty("logArea", True)
        self.run_log_text.setMinimumHeight(70)
        self.run_log_text.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        run_layout.addWidget(self.run_log_text, 1)

        layout.addWidget(run_card, 1)

        # 装载滚动容器
        scroll.setWidget(content)
        outer.addWidget(scroll)

    # ============ 连接状态 ============
    def set_connection_info(self, connection_info):
        """数据库连接成功后更新状态

        参数:
            connection_info: 连接信息字典
        """
        self.connection_info = connection_info
        display = (f"已连接: {connection_info['username']}@{connection_info['host']}:"
                   f"{connection_info['port']}/{connection_info['sid']}")
        self.connection_label.setText(display)
        self.connection_label.setStyleSheet("color: #16a34a; font-weight: bold;")
        self.update_button_states()

    def clear_connection(self):
        """连接断开后复位状态"""
        self.connection_info = None
        self.connection_label.setText("未连接到数据库")
        self.connection_label.setStyleSheet("color: #dc2626; font-weight: bold;")
        self.update_button_states()

    # ============ 还原类型 ============
    def on_restore_type_changed(self):
        """还原类型切换: 联动"选择表"按钮与提示文字"""
        is_partial = self.partial_restore_radio.isChecked()
        self.select_tables_btn.setEnabled(is_partial)

        if is_partial and not self.selected_tables:
            self.selected_tables_label.setText("未选择表")
        elif is_partial:
            self.selected_tables_label.setText(f"已选择 {len(self.selected_tables)} 个表")
        else:
            self.selected_tables_label.setText("完整还原, 还原整个数据库")

    def show_table_selector(self):
        """弹出表选择器对话框"""
        if not self.connection_info:
            warning(self, "警告", "请先连接数据库")
            return

        selector = self.main_window.show_table_selector(
            self.selected_tables,
            self.on_tables_selected
        )

        if selector:
            selector.exec_()

    def on_tables_selected(self, tables):
        """表选择确认回调: 更新已选表数量

        参数:
            tables: 选中的表名列表
        """
        self.selected_tables = tables
        self.selected_tables_label.setText(f"已选择 {len(tables)} 个表")

    # ============ 文件选择与验证 ============
    def browse_restore_file(self):
        """弹出打开文件对话框选择备份文件并自动验证"""
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择还原文件",
            str(Path.home() / "Desktop"),
            "Oracle Dump Files (*.dmp *.exp *.bak);;All Files (*.*)"
        )

        if file_path:
            self.file_edit.setText(file_path)
            self.validate_restore_file()

    def validate_restore_file(self):
        """验证所选还原文件的有效性并展示文件信息"""
        file_path = self.file_edit.text().strip()
        if not file_path:
            self.file_info_label.setText("请选择还原文件")
            return

        validation_result, validation_message = self.restore_manager.validate_restore_file(file_path)

        if validation_result:
            success_flag, file_info, info_message = self.restore_manager.get_restore_file_info(file_path)

            if success_flag:
                info_text = (f"文件: {file_info['name']}  |  "
                             f"大小: {file_info['size_mb']} MB  |  "
                             f"修改时间: {file_info['modified_time']}  |  "
                             f"状态: 有效")
                self.file_info_label.setText(info_text)
                self.file_info_label.setStyleSheet("color: #16a34a;")
            else:
                self.file_info_label.setText(info_message)
                self.file_info_label.setStyleSheet("color: #dc2626;")
        else:
            self.file_info_label.setText(validation_message)
            self.file_info_label.setStyleSheet("color: #dc2626;")

        self.update_button_states()

    def update_button_states(self):
        """根据连接与文件状态联动各按钮可用性"""
        has_connection = self.connection_info is not None
        has_file = bool(self.file_edit.text().strip())

        self.validate_btn.setEnabled(has_file)
        self.preview_btn.setEnabled(has_connection and has_file)
        self.start_btn.setEnabled(has_connection and has_file)

    # ============ 执行控制 ============
    def preview_restore(self):
        """预览还原内容（展示备份文件包含的表等信息）"""
        if not self.connection_info or not self.file_edit.text().strip():
            warning(self, "警告", "请确保已连接数据库并选择了还原文件")
            return

        use_data_pump = self.method_combo.currentIndex() == 0

        success_flag, tables, message = self.restore_manager.preview_restore(
            self.connection_info,
            self.file_edit.text().strip(),
            use_data_pump
        )

        if success_flag:
            success(self, "预览结果", message)
        else:
            warning(self, "预览失败", message)

    def start_restore(self):
        """开始还原: 参数校验 -> 前提条件检查 -> 确认对话框 -> 提交执行"""
        if not self.connection_info:
            warning(self, "警告", "请先连接数据库")
            return

        restore_file = self.file_edit.text().strip()
        if not restore_file:
            warning(self, "警告", "请选择还原文件")
            return

        validation_result, validation_message = self.restore_manager.validate_restore_file(restore_file)
        if not validation_result:
            warning(self, "警告", validation_message)
            return

        tables = self.selected_tables if self.partial_restore_radio.isChecked() else None
        use_data_pump = self.method_combo.currentIndex() == 0
        directory = self.directory_edit.text().strip()

        action_map = {
            "替换 (REPLACE)": "REPLACE",
            "跳过 (SKIP)": "SKIP",
            "追加 (APPEND)": "APPEND",
            "截断 (TRUNCATE)": "TRUNCATE"
        }
        table_exists_action = action_map[self.action_combo.currentText()]

        prereq_result, warnings, prereq_message = self.restore_manager.validate_restore_prerequisites(
            self.connection_info, restore_file, tables
        )

        if not prereq_result:
            warning(self, "验证失败", prereq_message)
            return

        confirmation_text = f"确定要开始还原吗？\n\n"
        confirmation_text += f"类型: {'选择性' if tables else '完整'}还原\n"
        confirmation_text += f"文件: {restore_file}\n"
        confirmation_text += f"方法: {'Data Pump' if use_data_pump else '传统导入'}\n"
        confirmation_text += f"表存在时: {self.action_combo.currentText()}\n"

        if tables:
            confirmation_text += f"表: {', '.join(tables)}\n"

        if warnings:
            confirmation_text += "\n警告:\n" + "\n".join(f"- {w}" for w in warnings)

        if confirm(self, '确认还原', confirmation_text):
            self.set_restore_running(True)
            self.append_run_log(f"[{datetime.now().strftime('%H:%M:%S')}] 开始还原任务...\n", "output")

            # perform_restore 内部会启动子线程执行命令, 立即返回
            success_flag, message = self.restore_manager.perform_restore(
                self.connection_info,
                restore_file,
                tables,
                use_data_pump,
                directory,
                table_exists_action
            )

            if not success_flag:
                self.set_restore_running(False)
                error(self, "还原失败", message)

    def cancel_restore(self):
        """取消当前还原操作（带确认）"""
        if self.restore_manager.is_restore_running():
            if confirm(self, '确认取消', '确定要取消当前还原操作吗？'):
                success_flag = self.restore_manager.cancel_restore()
                if success_flag:
                    self.status_label.setText("还原已取消")
                    self.append_run_log(f"[{datetime.now().strftime('%H:%M:%S')}] 用户取消了还原操作。\n", "output")
                    self.set_restore_running(False)
                else:
                    warning(self, "警告", "取消还原失败")

    def set_restore_running(self, running):
        """切换运行状态: 联动按钮可用性、进度条与状态文字

        参数:
            running: 是否运行中
        """
        self.start_btn.setEnabled(not running and self.connection_info is not None)
        self.cancel_btn.setEnabled(running)
        self.preview_btn.setEnabled(not running and self.connection_info is not None
                                    and bool(self.file_edit.text().strip()))
        self.select_tables_btn.setEnabled(not running and self.partial_restore_radio.isChecked())
        self.browse_btn.setEnabled(not running)

        if running:
            self.status_label.setText("还原进行中...")
            self.progress_hint.setText("命令执行中, 日志见下方运行日志区")
            self.progress_bar.setRange(0, 0)
        else:
            if self.status_label.text() != "还原已取消":
                self.status_label.setText("等待开始")
            self.progress_hint.setText("等待任务启动")
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)

    # ============ 进度与日志 ============
    def update_progress(self, value):
        """更新进度条数值

        参数:
            value: 0-100 进度值
        """
        self.progress_bar.setValue(value)

    def update_status(self, message):
        """更新状态文字

        参数:
            message: 状态文本
        """
        self.status_label.setText(message)

    def append_run_log(self, message, log_type="output"):
        """向运行日志区追加一条日志（仅主线程调用）

        参数:
            message: 日志文本
            log_type: output/error
        """
        cursor = self.run_log_text.textCursor()
        cursor.movePosition(cursor.End)

        if log_type == "error" or "[ERROR]" in message:
            cursor.insertHtml(f'<span style="color: #dc2626;">{_escape(message)}</span>')
        elif "WARNING" in message:
            cursor.insertHtml(f'<span style="color: #d97706;">{_escape(message)}</span>')
        else:
            cursor.insertText(message)

        self.run_log_text.setTextCursor(cursor)
        self.run_log_text.ensureCursorVisible()


def _escape(text):
    """HTML 转义, 防止日志内容破坏富文本显示

    参数:
        text: 原始文本

    返回:
        str: 转义后的文本
    """
    return (text.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;"))
