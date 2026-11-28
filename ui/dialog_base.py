# -*- coding: utf-8 -*-
"""
样式化对话框基类
统一所有弹窗: 应用级模态、居中于父窗口、白色卡片外观、统一底部按钮区
作者: user-lwl
时间: 2026-11-22 10:50
"""

from PyQt5.QtWidgets import (QApplication, QDialog, QVBoxLayout, QHBoxLayout,
                             QLabel, QPushButton, QWidget, QFrame)
from PyQt5.QtCore import Qt


class StyledDialog(QDialog):
    """统一样式的模态对话框基类

    特性:
        - ApplicationModal: 阻断全部窗口，保证弹窗始终在主窗口之上
        - 弹出时自动居中于父窗口
        - 白色卡片式外观（配合全局 QSS）
        - 提供 add_button_row 统一底部按钮布局
    """

    def __init__(self, parent=None, title="", width=520):
        super().__init__(parent)
        self.setWindowTitle(title)
        # 应用级模态: 弹窗打开期间始终置顶于其它窗口之上
        self.setWindowModality(Qt.ApplicationModal)
        self.setModal(True)
        self.setMinimumWidth(width)
        # 标志: 首次显示时执行居中
        self._need_center = True
        # 标志: 对话框是否已关闭（后台任务回调据此跳过界面更新, 避免访问已销毁控件）
        self._closed = False

        # 主布局: 白色卡片内边距
        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(16, 12, 16, 12)
        self._root_layout.setSpacing(8)

    def done(self, result):
        """关闭对话框（标记已关闭并等待短任务收尾）

        标记 _closed 让后台回调跳过界面更新; 再短暂等待后台线程,
        避免对话框销毁后回调仍访问已释放的控件。

        参数:
            result: QDialog.Accepted / QDialog.Rejected
        """
        self._closed = True
        runner = getattr(self, 'runner', None)
        if runner is not None:
            try:
                runner.wait_all(0.2)
            except Exception:
                pass
        super().done(result)

    def add_header(self, title, subtitle=""):
        """添加对话框头部（标题 + 可选副标题 + 分隔线）

        参数:
            title: 标题文本
            subtitle: 副标题文本（可为空）
        """
        title_label = QLabel(title)
        title_label.setObjectName("cardTitle")
        self._root_layout.addWidget(title_label)

        if subtitle:
            sub_label = QLabel(subtitle)
            sub_label.setObjectName("subTitle")
            sub_label.setWordWrap(True)
            self._root_layout.addWidget(sub_label)

        line = QFrame()
        line.setObjectName("line")
        line.setFixedHeight(1)
        self._root_layout.addWidget(line)

    def add_button_row(self, buttons, left_buttons=None, stretch_before=True):
        """添加统一底部按钮行（右侧主按钮组 + 可选左侧辅助按钮组）

        参数:
            buttons: [(文字, 点击回调, objectName, 是否默认), ...] 右侧按钮组
            left_buttons: [(文字, 点击回调, objectName), ...] 左侧辅助按钮组（如"测试连接"）
            stretch_before: 是否在右侧按钮组前加弹性占位

        返回:
            dict: {文字: 按钮} 便于后续更新状态
        """
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 2, 0, 0)
        layout.setSpacing(8)

        mapping = {}

        # 左侧辅助按钮（紧跟行首）
        if left_buttons:
            for text, callback, obj_name in left_buttons:
                btn = QPushButton(text)
                btn.setObjectName(obj_name if obj_name else "")
                if callback:
                    btn.clicked.connect(callback)
                layout.addWidget(btn)
                mapping[text] = btn

        if stretch_before:
            from PyQt5.QtWidgets import QSpacerItem, QSizePolicy
            layout.addItem(QSpacerItem(10, 10, QSizePolicy.Expanding, QSizePolicy.Minimum))

        for text, callback, obj_name, is_default in buttons:
            btn = QPushButton(text)
            btn.setObjectName(obj_name if obj_name else "")
            if callback:
                btn.clicked.connect(callback)
            if is_default:
                btn.setDefault(True)
            layout.addWidget(btn)
            mapping[text] = btn

        self._root_layout.addWidget(row)
        return mapping

    def showEvent(self, event):
        """显示事件: 首次显示时居中于父窗口（多显示器下以父窗口所在屏幕为准）"""
        super().showEvent(event)
        if not self._need_center:
            return
        self._need_center = False

        parent = self.parentWidget()
        if parent is None:
            return

        try:
            # 父控件可能是标签页等内容控件: 子控件的 frameGeometry 是父内坐标,
            # 必须换算成屏幕坐标, 否则弹窗会被摆到主窗口左上角
            if parent.isWindow():
                center = parent.frameGeometry().center()
            else:
                center = parent.mapToGlobal(parent.rect().center())

            geo = self.frameGeometry()
            x = center.x() - geo.width() // 2
            y = center.y() - geo.height() // 2

            # 限制在父窗口所在屏幕的可用区域内, 避免弹窗跑出屏幕
            screen = QApplication.screenAt(center) or QApplication.primaryScreen()
            if screen is not None:
                available = screen.availableGeometry()
                x = min(max(x, available.left()),
                        max(available.left(), available.right() - geo.width()))
                y = min(max(y, available.top()),
                        max(available.top(), available.bottom() - geo.height()))
            self.move(x, y)
        except Exception:
            pass
