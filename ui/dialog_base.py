# -*- coding: utf-8 -*-
"""
样式化对话框基类
统一所有弹窗: 应用级模态、居中于父窗口、白色卡片外观、统一底部按钮区
作者: user-lwl
时间: 2026-11-22 10:50
"""

from PyQt5.QtWidgets import (QAbstractScrollArea, QApplication, QDialog, QVBoxLayout,
                             QHBoxLayout, QLabel, QPushButton, QWidget, QFrame,
                             QScrollArea)
from PyQt5.QtCore import Qt


class StyledDialog(QDialog):
    """统一样式的模态对话框基类

    特性:
        - ApplicationModal: 阻断全部窗口，保证弹窗始终在主窗口之上
        - 弹出时自动居中于父窗口
        - 白色卡片式外观（配合全局 QSS）
        - 内容区可滚动, 底部按钮固定可见: 小分辨率屏幕下也不会把按钮挤出屏幕
        - 提供 add_button_row 统一底部按钮布局
    """

    def __init__(self, parent=None, title="", width=520):
        super().__init__(parent)
        self.setWindowTitle(title)
        # 应用级模态: 弹窗打开期间始终置顶于其它窗口之上
        self.setWindowModality(Qt.ApplicationModal)
        self.setModal(True)
        # 记住设计宽度: 小屏幕上按可用宽度收缩, 但不再低于该值以外的合理下限
        self._design_width = int(width)
        self.setMinimumWidth(width)
        # 标志: 首次显示时执行居中与屏幕适配
        self._need_center = True
        # 标志: 对话框是否已关闭（后台任务回调据此跳过界面更新, 避免访问已销毁控件）
        self._closed = False

        # 外层布局: 内容滚动区 + 固定底部按钮区
        self._outer_layout = QVBoxLayout(self)
        self._outer_layout.setContentsMargins(16, 12, 16, 12)
        self._outer_layout.setSpacing(8)

        # 内容区放进滚动区: 屏幕高度不足时只滚动内容, 按钮始终留在可见区域
        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        # 尺寸跟随内容: 屏幕放得下时对话框按内容自然高度显示, 放不下才滚动
        self._scroll.setSizeAdjustPolicy(QAbstractScrollArea.AdjustToContents)

        self._body = QWidget()
        self._root_layout = QVBoxLayout(self._body)
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.setSpacing(8)
        self._scroll.setWidget(self._body)
        self._outer_layout.addWidget(self._scroll, 1)

        # 底部按钮区: 不参与滚动
        self._button_layout = QVBoxLayout()
        self._button_layout.setContentsMargins(0, 0, 0, 0)
        self._button_layout.setSpacing(0)
        self._outer_layout.addLayout(self._button_layout)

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

        self._button_layout.addWidget(row)
        return mapping

    def _screen_of_dialog(self):
        """返回对话框当前所在的屏幕（取不到时退回主屏幕）

        返回:
            QScreen: 目标屏幕; 应用没有屏幕信息时返回 None
        """
        screen = None
        try:
            screen = QApplication.screenAt(self.frameGeometry().center())
        except Exception:
            screen = None
        if screen is None:
            screen = QApplication.primaryScreen()
        return screen

    def _apply_screen_limits(self, screen):
        """把对话框的最小/最大尺寸限制在屏幕可用区域内

        参数:
            screen: 目标屏幕（QScreen）

        返回:
            tuple: (最大宽度, 最大高度); screen 为空时返回 None
        """
        if screen is None:
            return None
        available = screen.availableGeometry()
        # 留出任务栏与窗口标题栏的余量, 避免贴边或被遮挡
        max_width = max(360, int(available.width() * 0.96))
        max_height = max(280, int(available.height() * 0.92))

        # 最小宽度不能超过屏幕可用宽度, 否则对话框无法收缩
        self.setMinimumWidth(min(self._design_width, max_width))
        self.setMaximumWidth(max_width)
        self.setMaximumHeight(max_height)
        return max_width, max_height

    def _content_size(self):
        """按内容计算对话框需要的尺寸（不含屏幕限制）

        返回:
            tuple: (内容宽度, 内容高度), 高度包含底部固定按钮区
        """
        margins = self._outer_layout.contentsMargins()
        body_hint = self._body.sizeHint()
        height = (body_hint.height() + self._button_layout.sizeHint().height()
                  + margins.top() + margins.bottom()
                  + self._outer_layout.spacing())
        width = body_hint.width() + margins.left() + margins.right()
        return width, height

    def _fit_to_screen(self, screen):
        """把对话框尺寸限制在屏幕可用区域内（小分辨率下内容滚动, 按钮仍可见）

        参数:
            screen: 目标屏幕（QScreen）
        """
        limits = self._apply_screen_limits(screen)
        if limits is None:
            return
        max_width, max_height = limits

        # 按内容实际高度决定对话框高度: 放得下就用完整高度, 放不下才压到屏幕内并滚动
        content_width, content_height = self._content_size()
        height = min(max(content_height, 200), max_height)
        width = min(max(content_width, self.minimumWidth()), max_width)
        if height < content_height:
            # 出现垂直滚动条时补一点宽度, 避免内容被滚动条压窄后换行变高
            width = min(width + self._scroll.verticalScrollBar().sizeHint().width(),
                        max_width)
        self.resize(width, height)

    def fit_to_content(self):
        """按当前内容重新贴合高度（展开/收起内容后调用）

        宽度保持当前值(内容更宽时适度放大), 只按内容高度调整:
        内容变多时窗口长高到屏幕上限, 变少时自动缩回, 不留下大片空白。
        """
        try:
            self._root_layout.activate()
            limits = self._apply_screen_limits(self._screen_of_dialog())
            if limits is None:
                return
            max_width, max_height = limits
            content_width, content_height = self._content_size()
            height = min(max(content_height, 200), max_height)
            width = min(max(self.width(), content_width), max_width)
            self.resize(width, height)
        except Exception:
            pass

    def showEvent(self, event):
        """显示事件: 首次显示时按屏幕可用区域适配尺寸并居中"""
        super().showEvent(event)
        if not self._need_center:
            return
        self._need_center = False

        parent = self.parentWidget()
        screen = None
        try:
            if parent is not None:
                if parent.isWindow():
                    center = parent.frameGeometry().center()
                else:
                    center = parent.mapToGlobal(parent.rect().center())
                screen = QApplication.screenAt(center)
            if screen is None:
                screen = QApplication.primaryScreen()
            # 先按屏幕收缩, 再按收缩后的尺寸居中, 否则小屏幕上会有一部分跑到屏幕外
            self._fit_to_screen(screen)
        except Exception:
            pass

        if parent is None or screen is None:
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
            available = screen.availableGeometry()
            x = min(max(x, available.left()),
                    max(available.left(), available.right() - geo.width()))
            y = min(max(y, available.top()),
                    max(available.top(), available.bottom() - geo.height()))
            self.move(x, y)
        except Exception:
            pass
