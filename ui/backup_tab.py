# -*- coding: utf-8 -*-
"""
备份标签页模块
卡片式布局: 连接状态卡 + 备份类型卡 + 备份设置卡 + 执行卡(进度条/按钮/运行日志)
作者: user-lwl
时间: 2026-11-22 11:10
"""

from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QPushButton, QLineEdit, QCheckBox, QFileDialog,
                             QProgressBar, QRadioButton, QButtonGroup,
                             QComboBox, QTextEdit, QFrame, QSizePolicy)
from PyQt5.QtCore import Qt
from pathlib import Path
from datetime import datetime

from ui.msgbox import warning, error, success, confirm
from ui.widgets import Card, HLine, make_title_label, make_hint_label


class BackupTab(QWidget):
    """备份标签页

    提供备份类型选择、参数配置、执行控制与运行日志展示。
    """

    def __init__(self, backup_manager, main_window):
        super().__init__()
        self.backup_manager = backup_manager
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

        # ===== 备份类型卡片（含数据库连接状态行, 合并原独立连接卡以压缩高度） =====
        type_card = Card()
        type_layout = QVBoxLayout(type_card)
        type_layout.setContentsMargins(10, 6, 10, 6)
        type_layout.setSpacing(5)

        # 首行: 标题 + 右侧连接状态
        type_head = QWidget()
        type_head_layout = QHBoxLayout(type_head)
        type_head_layout.setContentsMargins(0, 0, 0, 0)
        type_head_layout.setSpacing(10)
        type_head_layout.addWidget(make_title_label("备份类型"))
        type_head_layout.addStretch()
        self.connection_label = QLabel("未连接到数据库")
        self.connection_label.setStyleSheet("color: #dc2626; font-weight: bold; font-size: 9px;")
        type_head_layout.addWidget(self.connection_label)
        type_layout.addWidget(type_head)

        self.backup_type_group = QButtonGroup(self)

        self.full_backup_radio = QRadioButton("完整备份（整个数据库）")
        self.full_backup_radio.setChecked(True)
        self.full_backup_radio.toggled.connect(self.on_backup_type_changed)
        self.backup_type_group.addButton(self.full_backup_radio)
        type_layout.addWidget(self.full_backup_radio)

        self.partial_backup_radio = QRadioButton("选择性备份（指定表）")
        self.partial_backup_radio.toggled.connect(self.on_backup_type_changed)
        self.backup_type_group.addButton(self.partial_backup_radio)
        type_layout.addWidget(self.partial_backup_radio)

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

        # ===== 备份设置卡片 =====
        settings_card = Card()
        settings_layout = QVBoxLayout(settings_card)
        settings_layout.setContentsMargins(10, 6, 10, 6)
        settings_layout.setSpacing(5)

        settings_layout.addWidget(make_title_label("备份设置"))

        # 备份方法 + 目录对象同行（各占一半, 压缩纵向空间）
        method_dir_row = QWidget()
        method_dir_layout = QHBoxLayout(method_dir_row)
        method_dir_layout.setContentsMargins(0, 0, 0, 0)
        method_dir_layout.setSpacing(12)

        method_label = QLabel("备份方法")
        method_label.setFixedWidth(48)
        method_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        method_label.setStyleSheet("color: #4b5563;")
        self.method_combo = QComboBox()
        self.method_combo.addItems(["Data Pump (expdp)", "传统导出 (exp)"])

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

        # 备份文件行（输入框 + 浏览按钮，与截图中"源文件夹"行一致）
        file_row = QWidget()
        file_layout = QHBoxLayout(file_row)
        file_layout.setContentsMargins(0, 0, 0, 0)
        file_layout.setSpacing(10)
        file_label = QLabel("备份文件")
        file_label.setFixedWidth(48)
        file_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        file_label.setStyleSheet("color: #4b5563;")
        self.file_edit = QLineEdit()
        self.file_edit.setPlaceholderText("选择备份文件保存位置...")
        self.browse_btn = QPushButton("选择文件")
        self.browse_btn.setObjectName("primaryBtn")
        self.browse_btn.clicked.connect(self.browse_backup_file)
        file_layout.addWidget(file_label)
        file_layout.addWidget(self.file_edit, 1)
        file_layout.addWidget(self.browse_btn)
        settings_layout.addWidget(file_row)

        # 压缩选项
        self.compress_check = QCheckBox("压缩备份文件")
        compress_wrap = QWidget()
        compress_layout = QHBoxLayout(compress_wrap)
        compress_layout.setContentsMargins(0, 0, 0, 0)
        compress_layout.addWidget(self.compress_check)
        compress_layout.addStretch()
        settings_layout.addWidget(compress_wrap)

        layout.addWidget(settings_card)

        # ===== 执行卡片（进度 + 按钮 + 运行日志，对应截图底部区域） =====
        run_card = Card()
        run_layout = QVBoxLayout(run_card)
        run_layout.setContentsMargins(10, 6, 10, 6)
        run_layout.setSpacing(5)

        # 进度条（细圆角条）
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        run_layout.addWidget(self.progress_bar)

        # 状态行: 左侧状态文字 + 右侧提示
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

        # 按钮行: 开始备份(主) + 取消 + 弹性 + 保存为定时任务
        btn_row = QWidget()
        btn_layout = QHBoxLayout(btn_row)
        btn_layout.setContentsMargins(0, 0, 0, 0)
        btn_layout.setSpacing(12)

        self.start_btn = QPushButton("开始备份")
        self.start_btn.setObjectName("primaryBtn")
        self.start_btn.setMinimumWidth(86)
        self.start_btn.clicked.connect(self.start_backup)
        self.start_btn.setEnabled(False)
        btn_layout.addWidget(self.start_btn)

        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setMinimumWidth(86)
        self.cancel_btn.clicked.connect(self.cancel_backup)
        self.cancel_btn.setEnabled(False)
        btn_layout.addWidget(self.cancel_btn)

        btn_layout.addStretch()

        self.save_task_btn = QPushButton("保存为定时任务")
        self.save_task_btn.setEnabled(False)
        self.save_task_btn.clicked.connect(self.save_as_task)
        btn_layout.addWidget(self.save_task_btn)

        run_layout.addWidget(btn_row)

        # 运行日志区（等宽字体, 深色文字）
        run_layout.addWidget(HLine())
        log_title = make_title_label("运行日志")
        run_layout.addWidget(log_title)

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
        """数据库连接成功后更新状态并启用相关控件

        参数:
            connection_info: 连接信息字典
        """
        self.connection_info = connection_info
        display = (f"已连接: {connection_info['username']}@{connection_info['host']}:"
                   f"{connection_info['port']}/{connection_info['sid']}")
        self.connection_label.setText(display)
        self.connection_label.setStyleSheet("color: #16a34a; font-weight: bold;")
        self.start_btn.setEnabled(True)
        self.save_task_btn.setEnabled(True)
        self.progress_hint.setText("参数就绪, 点击『开始备份』执行")

    def clear_connection(self):
        """连接断开后复位状态并禁用相关控件"""
        self.connection_info = None
        self.connection_label.setText("未连接到数据库")
        self.connection_label.setStyleSheet("color: #dc2626; font-weight: bold;")
        self.start_btn.setEnabled(False)
        self.save_task_btn.setEnabled(False)
        self.progress_hint.setText("等待任务启动")

    # ============ 备份类型 ============
    def on_backup_type_changed(self):
        """备份类型切换: 联动"选择表"按钮与提示文字"""
        is_partial = self.partial_backup_radio.isChecked()
        self.select_tables_btn.setEnabled(is_partial)

        if is_partial and not self.selected_tables:
            self.selected_tables_label.setText("未选择表")
        elif is_partial:
            self.selected_tables_label.setText(f"已选择 {len(self.selected_tables)} 个表")
        else:
            self.selected_tables_label.setText("完整备份, 备份整个数据库")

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

    # ============ 文件选择 ============
    def browse_backup_file(self):
        """弹出保存文件对话框选择备份文件路径"""
        default_dir = Path.home() / "Desktop"
        default_name = f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.dmp"

        file_path, _ = QFileDialog.getSaveFileName(
            self, "选择备份文件",
            str(default_dir / default_name),
            "Oracle Dump Files (*.dmp);;All Files (*.*)"
        )

        if file_path:
            self.file_edit.setText(file_path)

    # ============ 执行控制 ============
    def start_backup(self):
        """开始备份: 参数校验 -> 确认对话框 -> 提交执行"""
        if not self.connection_info:
            warning(self, "警告", "请先连接数据库")
            return

        if self.partial_backup_radio.isChecked() and not self.selected_tables:
            warning(self, "警告", "请选择要备份的表")
            return

        backup_file = self.file_edit.text().strip()
        if not backup_file:
            warning(self, "警告", "请指定备份文件路径")
            return

        validation_result, validation_message = self.backup_manager.validate_backup_file(backup_file)
        if not validation_result:
            warning(self, "警告", validation_message)
            return

        tables = self.selected_tables if self.partial_backup_radio.isChecked() else None
        use_data_pump = self.method_combo.currentIndex() == 0
        directory = self.directory_edit.text().strip()

        confirm_text = (
            f"确定要开始备份吗？\n\n"
            f"类型: {'选择性' if tables else '完整'}备份\n"
            f"文件: {backup_file}\n"
            f"方法: {'Data Pump' if use_data_pump else '传统导出'}\n"
            f"{'表: ' + ', '.join(tables) if tables else ''}"
        )

        if confirm(self, '确认备份', confirm_text):
            self.set_backup_running(True)
            self.append_run_log(f"[{datetime.now().strftime('%H:%M:%S')}] 开始备份任务...\n", "output")

            # perform_backup 内部会启动子线程执行命令, 立即返回
            success_flag, message = self.backup_manager.perform_backup(
                self.connection_info,
                backup_file,
                tables,
                use_data_pump,
                directory
            )

            if not success_flag:
                self.set_backup_running(False)
                error(self, "备份失败", message)

    def cancel_backup(self):
        """取消当前备份操作（带确认）"""
        if self.backup_manager.is_backup_running():
            if confirm(self, '确认取消', '确定要取消当前备份操作吗？'):
                success_flag = self.backup_manager.cancel_backup()
                if success_flag:
                    self.status_label.setText("备份已取消")
                    self.append_run_log(f"[{datetime.now().strftime('%H:%M:%S')}] 用户取消了备份操作。\n", "output")
                    self.set_backup_running(False)
                else:
                    warning(self, "警告", "取消备份失败")

    def set_backup_running(self, running):
        """切换运行状态: 联动按钮可用性、进度条与状态文字

        参数:
            running: 是否运行中
        """
        self.start_btn.setEnabled(not running)
        self.cancel_btn.setEnabled(running)
        self.select_tables_btn.setEnabled(not running and self.partial_backup_radio.isChecked())
        self.browse_btn.setEnabled(not running)

        if running:
            self.status_label.setText("备份进行中...")
            self.progress_hint.setText("命令执行中, 日志见下方运行日志区")
            self.progress_bar.setRange(0, 0)
        else:
            if self.status_label.text() != "备份已取消":
                self.status_label.setText("等待开始")
            self.progress_hint.setText("参数就绪, 点击『开始备份』执行")
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)

    def save_as_task(self):
        """将当前备份配置保存为定时任务"""
        if not self.connection_info:
            warning(self, "警告", "请先连接数据库")
            return

        if self.partial_backup_radio.isChecked() and not self.selected_tables:
            warning(self, "警告", "请选择要备份的表")
            return

        backup_file = self.file_edit.text().strip()
        if not backup_file:
            warning(self, "警告", "请指定备份文件路径")
            return

        from ui.task_dialog import TaskDialog
        dialog = TaskDialog(self.connection_info, self)

        if dialog.exec_() == dialog.Accepted:
            task_info = dialog.get_task_info()

            task_info.update({
                'backup_file': backup_file,
                'tables': self.selected_tables if self.partial_backup_radio.isChecked() else None,
                'use_data_pump': self.method_combo.currentIndex() == 0,
                'directory': self.directory_edit.text().strip(),
                'type': 'partial' if self.partial_backup_radio.isChecked() else 'full'
            })

            self.backup_manager.config_manager.save_backup_task(task_info)
            success(self, "成功", "定时任务已保存")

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
