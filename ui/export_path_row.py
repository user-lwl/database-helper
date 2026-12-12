# -*- coding: utf-8 -*-
"""
导出位置设置控件

供备份 / 转储 SQL / 定时任务 / 导出表复用:
选择输出目录 + 可选时间戳 + 可选注释, 文件名按
<库名或表名>[_时间戳][_注释].<扩展名> 规则在执行时实时生成;
时间戳默认添加, 取消后同名文件会被覆盖。
作者: user-lwl
时间: 2026-11-27 13:15
"""

import os
from pathlib import Path

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QCheckBox, QFileDialog, QHBoxLayout, QLabel,
                             QLineEdit, QPushButton, QVBoxLayout, QWidget)

from core.export_naming import build_export_name, normalize_suffix

# 标签列宽度: 与其它表单行保持一致（默认值, 使用方可覆盖）
_LABEL_WIDTH = 64
# 标签与输入框间距: 与其它表单行保持一致（默认值, 使用方可覆盖）
_ROW_SPACING = 8
_MUTED_STYLE = "color: #6b7280; font-size: 11px;"


class ExportPathRow(QWidget):
    """导出位置设置行（目录 + 文件名预览 + 可选注释）

    参数:
        label_text: 目录行标签文字
        suffix: 导出扩展名, 例如 .dmp
        base: 文件名基名（库名/表名）
        local_browse: 浏览按钮是否选择本机目录; False 时由使用方提供回调
        label_width: 标签列宽度, 需与所在表单的其它行一致
        row_spacing: 标签与输入框间距, 需与所在表单的其它行一致
        parent: 父控件
    """

    # 目录或注释变化时通知使用方刷新预览/校验
    changed = pyqtSignal()
    # 用户主动选择了目录（浏览按钮）, 与程序自动填充目录区分开
    path_picked = pyqtSignal()

    def __init__(self, label_text="输出目录", suffix=".dmp", base="export",
                 local_browse=True, label_width=_LABEL_WIDTH,
                 row_spacing=_ROW_SPACING, parent=None):
        super().__init__(parent)
        self.suffix = normalize_suffix(suffix) or ".dmp"
        self.base = base or "export"
        self.local_browse = local_browse
        # 与所在表单保持相同的标签列宽与间距, 否则输入框会与其它行错位
        self.label_width = label_width
        self.row_spacing = row_spacing
        # 自定义浏览行为（例如 SQL Server 的服务器端目录不能选本机路径）
        self.browse_handler = None

        self._build_ui(label_text)
        self._refresh_preview()

    def _build_ui(self, label_text):
        """初始化四行布局: 目录 / 文件名预览 / 时间戳选项 / 注释"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        # 目录行
        dir_row = QWidget()
        dir_layout = QHBoxLayout(dir_row)
        dir_layout.setContentsMargins(0, 0, 0, 0)
        dir_layout.setSpacing(self.row_spacing)

        self.label = QLabel(label_text)
        self.label.setFixedWidth(self.label_width)
        self.label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.label.setStyleSheet("color: #4b5563;")

        self.directory_edit = QLineEdit()
        self.directory_edit.setPlaceholderText("选择导出文件保存的文件夹")
        self.directory_edit.textChanged.connect(self._refresh_preview)

        self.browse_btn = QPushButton("浏览")
        self.browse_btn.clicked.connect(self.browse)

        dir_layout.addWidget(self.label)
        dir_layout.addWidget(self.directory_edit, 1)
        dir_layout.addWidget(self.browse_btn)
        layout.addWidget(dir_row)

        # 文件名预览: 让用户明确知道最终会生成什么名字
        preview_row = QWidget()
        preview_layout = QHBoxLayout(preview_row)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.setSpacing(self.row_spacing)

        preview_label = QLabel("文件名")
        preview_label.setFixedWidth(self.label_width)
        preview_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        preview_label.setStyleSheet("color: #4b5563;")

        self.preview_label = QLabel()
        self.preview_label.setStyleSheet(_MUTED_STYLE)
        self.preview_label.setWordWrap(True)

        preview_layout.addWidget(preview_label)
        preview_layout.addWidget(self.preview_label, 1)
        layout.addWidget(preview_row)

        # 时间戳行: 默认勾选, 取消后文件名只保留基名与注释（会覆盖同名文件）
        timestamp_row = QWidget()
        timestamp_layout = QHBoxLayout(timestamp_row)
        timestamp_layout.setContentsMargins(self.label_width + self.row_spacing, 0, 0, 0)
        timestamp_layout.setSpacing(8)

        self.timestamp_check = QCheckBox("文件名带时间戳")
        self.timestamp_check.setChecked(True)
        self.timestamp_check.setToolTip(
            "默认在文件名中加入导出时刻的时间戳, 多次导出不会互相覆盖;\n"
            "取消后文件名为 库名或表名[_注释].扩展名, 重复导出会覆盖同名文件。")
        self.timestamp_check.toggled.connect(self._refresh_preview)

        timestamp_layout.addWidget(self.timestamp_check)
        timestamp_layout.addStretch()
        layout.addWidget(timestamp_row)

        # 注释行: 勾选后才启用输入框
        note_row = QWidget()
        note_layout = QHBoxLayout(note_row)
        note_layout.setContentsMargins(self.label_width + self.row_spacing, 0, 0, 0)
        note_layout.setSpacing(8)

        self.note_check = QCheckBox("文件名后追加注释")
        self.note_check.toggled.connect(self.on_note_toggled)
        self.note_edit = QLineEdit()
        self.note_edit.setPlaceholderText("例如 结束备份（仅字母数字与中文，空格会转成下划线）")
        self.note_edit.setEnabled(False)
        self.note_edit.textChanged.connect(self._refresh_preview)

        note_layout.addWidget(self.note_check)
        note_layout.addWidget(self.note_edit, 1)
        layout.addWidget(note_row)

    # ================= 交互 =================
    def on_note_toggled(self, checked):
        """勾选注释时启用输入框, 取消时保留文本但禁用"""
        self.note_edit.setEnabled(bool(checked))
        self._refresh_preview()

    def browse(self):
        """浏览按钮: 默认选择本机目录, 也可由使用方接管"""
        if self.browse_handler is not None:
            self.browse_handler()
            return
        self.browse_local()

    def browse_local(self):
        """弹出本机目录选择框"""
        start = self.directory() or str(Path.home() / "Desktop")
        path = QFileDialog.getExistingDirectory(self, "选择输出目录", start)
        if path:
            self.directory_edit.setText(path)
            # setText 不会触发 textEdited, 这里单独通知使用方"用户已选目录"
            self.path_picked.emit()

    def _refresh_preview(self):
        """刷新文件名预览与提示"""
        with_timestamp = self.timestamp_enabled()
        name = build_export_name(self.base, self.suffix, self.note(),
                                 with_timestamp=with_timestamp)
        tip = ("（时间戳按导出时刻生成）" if with_timestamp
               else "（不含时间戳，同名文件会被覆盖）")
        self.preview_label.setText(f"{name}{tip}")
        self.changed.emit()

    # ================= 数据 =================
    def set_base_name(self, base):
        """设置文件名基名（库名/表名）"""
        self.base = str(base or "").strip() or "export"
        self._refresh_preview()

    def set_suffix(self, suffix):
        """切换扩展名（备份方式变化时调用）"""
        self.suffix = normalize_suffix(suffix) or ".dmp"
        self._refresh_preview()

    def timestamp_enabled(self):
        """是否在文件名中加入时间戳（默认 True）"""
        return bool(self.timestamp_check.isChecked())

    def set_timestamp(self, enabled):
        """设置是否在文件名中加入时间戳

        参数:
            enabled: True 带时间戳, False 不带（同名文件会被覆盖）
        """
        self.timestamp_check.setChecked(bool(enabled))

    def directory(self):
        """返回当前目录（去除首尾空白）"""
        return self.directory_edit.text().strip()

    def set_directory(self, path):
        """设置目录（不触发用户编辑标记）"""
        self.directory_edit.setText(str(path or ""))

    def note(self):
        """返回注释文本; 未勾选"追加注释"时返回空字符串"""
        if not self.note_check.isChecked():
            return ""
        return self.note_edit.text().strip()

    def set_note(self, note):
        """按已有配置回填注释: 有值则自动勾选"""
        text = str(note or "").strip()
        self.note_check.setChecked(bool(text))
        self.note_edit.setText(text)
        self.note_edit.setEnabled(bool(text))

    def preview_name(self):
        """返回当前规则下的示例文件名（是否含时间戳按勾选状态）"""
        return build_export_name(self.base, self.suffix, self.note(),
                                 with_timestamp=self.timestamp_enabled())

    def build_path(self):
        """返回执行时使用的完整路径（时间戳取调用时刻）

        返回:
            str: 目录 + 按规则生成的文件名
        """
        name = build_export_name(self.base, self.suffix, self.note(),
                                 with_timestamp=self.timestamp_enabled())
        return os.path.join(self.directory(), name) if self.directory() else ""

    def set_tooltip(self, text):
        """设置目录输入框的悬停说明（例如服务器端路径提示）"""
        self.directory_edit.setToolTip(text)
