# -*- coding: utf-8 -*-
"""
日志查看器
按日期与类型筛选操作日志, 支持清空显示与导出为文本文件。
作者: user-lwl
时间: 2026-11-26 10:40
"""

from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QTextEdit, QPushButton, QComboBox, QLineEdit,
                             QCheckBox, QFileDialog, QProgressBar, QMessageBox,
                             QGroupBox, QRadioButton, QButtonGroup, QSpinBox,
                             QDateEdit, QTimeEdit, QTableWidget, QTableWidgetItem,
                             QHeaderView, QMenu, QAction)
from PyQt5.QtCore import Qt, QDate, QTime
from datetime import datetime
from pathlib import Path


class LogViewer(QWidget):
    """日志查看页: 展示并筛选 logger 记录的操作日志"""

    def __init__(self, logger, parent=None):
        """初始化日志查看页

        参数:
            logger: Logger 实例, 负责读取操作日志
            parent: 父窗口
        """
        super().__init__(parent)
        self.logger = logger
        self.current_log_file = None
        self.init_ui()
        self.load_recent_logs()

    def init_ui(self):
        """构建界面: 顶部筛选条 + 日志文本框"""
        layout = QVBoxLayout()

        control_layout = QHBoxLayout()

        control_layout.addWidget(QLabel("日志类型:"))

        self.log_type_combo = QComboBox()
        self.log_type_combo.addItems(["全部日志", "操作日志", "错误日志", "备份日志", "还原日志"])
        self.log_type_combo.currentIndexChanged.connect(self.filter_logs)
        control_layout.addWidget(self.log_type_combo)

        control_layout.addWidget(QLabel("日期:"))

        self.date_edit = QDateEdit()
        self.date_edit.setDate(QDate.currentDate())
        self.date_edit.setCalendarPopup(True)
        self.date_edit.dateChanged.connect(self.filter_logs)
        control_layout.addWidget(self.date_edit)

        control_layout.addStretch()

        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.clicked.connect(self.load_recent_logs)
        control_layout.addWidget(self.refresh_btn)

        self.clear_btn = QPushButton("清空显示")
        self.clear_btn.clicked.connect(self.clear_display)
        control_layout.addWidget(self.clear_btn)

        self.export_btn = QPushButton("导出日志")
        self.export_btn.clicked.connect(self.export_logs)
        control_layout.addWidget(self.export_btn)

        layout.addLayout(control_layout)

        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setFontFamily("Courier New")
        self.log_text.setFontPointSize(9)
        layout.addWidget(self.log_text)

        self.setLayout(layout)

    def load_recent_logs(self):
        """按当前日期加载当天的操作日志并刷新显示"""
        self.log_text.clear()

        date_str = self.date_edit.date().toString("yyyyMMdd")
        logs = self.logger.get_operation_logs(date=date_str)

        for log in logs:
            self.append_log(log)

    def filter_logs(self):
        """按选择的日志类型过滤当前显示内容"""
        self.load_recent_logs()

        log_type = self.log_type_combo.currentText()

        if log_type != "全部日志":
            content = self.log_text.toPlainText()
            lines = content.split('\n')

            filtered_lines = []
            for line in lines:
                if log_type in line or (log_type == "错误日志" and "ERROR" in line):
                    filtered_lines.append(line)

            self.log_text.clear()
            for line in filtered_lines:
                self.append_log(line)

    def append_log(self, message):
        """追加一行日志, 按关键字着色

        参数:
            message: 日志文本
        """
        cursor = self.log_text.textCursor()
        cursor.movePosition(cursor.End)

        if "ERROR" in message:
            cursor.insertHtml(f'<span style="color: red;">{message}</span>')
        elif "WARNING" in message:
            cursor.insertHtml(f'<span style="color: orange;">{message}</span>')
        elif "BACKUP" in message:
            cursor.insertHtml(f'<span style="color: blue;">{message}</span>')
        elif "RESTORE" in message:
            cursor.insertHtml(f'<span style="color: green;">{message}</span>')
        else:
            cursor.insertText(message)

        cursor.insertBlock()
        self.log_text.setTextCursor(cursor)
        self.log_text.ensureCursorVisible()

    def clear_display(self):
        """清空当前日志显示（不删除日志文件）"""
        self.log_text.clear()

    def export_logs(self):
        """把当前显示的日志导出为 txt 文件"""
        if self.log_text.toPlainText().strip():
            file_path, _ = QFileDialog.getSaveFileName(
                self, "导出日志",
                f"log_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt",
                "文本文件 (*.txt);;所有文件 (*.*)"
            )

            if file_path:
                try:
                    with open(file_path, 'w', encoding='utf-8') as f:
                        f.write(self.log_text.toPlainText())
                    QMessageBox.information(self, "导出成功", "日志已成功导出")
                except Exception as e:
                    QMessageBox.critical(self, "导出失败", f"导出日志时出错: {str(e)}")
        else:
            QMessageBox.warning(self, "警告", "没有可导出的日志内容")
