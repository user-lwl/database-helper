# -*- coding: utf-8 -*-
"""
公共 UI 控件模块
提供卡片容器、分隔线、标题徽章等卡片式通用控件
作者: user-lwl
时间: 2026-11-22 10:40
"""

from PyQt5.QtWidgets import (QAbstractSpinBox, QCalendarWidget, QComboBox, QFrame,
                             QLabel, QVBoxLayout, QHBoxLayout, QWidget,
                             QSizePolicy, QTabBar)
from PyQt5.QtCore import QEvent, QObject, Qt


class ComfortTabBar(QTabBar):
    """主界面标签栏: 在默认标签宽度上额外增加水平余量

    加粗文字实际渲染宽度可能比标签宽度计算结果略宽, 加上关闭按钮占位后,
    首尾字符边缘容易被裁掉 1~2 像素; 这里统一给每个标签多留余量,
    文字居中后两侧都有缓冲。

    作者: user-lwl
    时间: 2026-12-24 16:45
    """

    # 每个标签额外增加的宽度（左右各约一半）
    H_EXTRA = 10

    def tabSizeHint(self, index):
        """在默认标签尺寸上增加水平余量

        参数:
            index: 标签索引

        返回:
            QSize: 加宽后的标签尺寸
        """
        size = super().tabSizeHint(index)
        size.setWidth(size.width() + self.H_EXTRA)
        return size


class Card(QFrame):
    """白色圆角卡片容器

    用法: card = Card(); layout = QVBoxLayout(card); ...
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        # 卡片样式由全局 QSS 中 QFrame#card 提供
        self.setObjectName("card")


class HLine(QFrame):
    """水平细分隔线"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("line")
        self.setFixedHeight(1)


def make_title_label(text):
    """创建卡片内标题标签

    参数:
        text: 标题文本

    返回:
        QLabel: 标题标签
    """
    label = QLabel(text)
    label.setObjectName("cardTitle")
    return label


def make_hint_label(text):
    """创建弱化提示标签

    参数:
        text: 提示文本

    返回:
        QLabel: 提示标签
    """
    label = QLabel(text)
    label.setObjectName("subTitle")
    label.setWordWrap(True)
    return label


def make_form_row(label_text, widget, label_width=72):
    """创建 '标签 + 控件' 的表单行（标签右对齐、固定宽度，保证纵向对齐）

    参数:
        label_text: 标签文本
        widget: 行内控件
        label_width: 标签固定宽度

    返回:
        QWidget: 行容器
    """
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(10)

    label = QLabel(label_text)
    label.setFixedWidth(label_width)
    label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    label.setStyleSheet("color: #4b5563;")

    layout.addWidget(label)
    layout.addWidget(widget, 1)
    return row


def tidy_calendar_popup(edit):
    """把日期/时间控件的弹出日历整理为简洁样式

    QCalendarWidget 默认在最左侧显示 ISO 周数（44、45...）, 既多余又挤压日期列,
    这里统一去掉, 并从周一开始排列。

    参数:
        edit: QDateEdit / QDateTimeEdit（需先 setCalendarPopup(True)）

    返回:
        QCalendarWidget: 创建好的日历（便于后续定制）

    作者: user-lwl
    时间: 2026-11-23 20:15
    """
    calendar = QCalendarWidget(edit)
    calendar.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
    calendar.setHorizontalHeaderFormat(QCalendarWidget.ShortDayNames)
    calendar.setFirstDayOfWeek(Qt.Monday)
    calendar.setGridVisible(False)
    edit.setCalendarWidget(calendar)
    return calendar


def make_stretch():
    """创建水平弹性占位

    返回:
        int: 布局 addWidget 用的弹性占位（QSpacerItem 更明确）
    """
    spacer = QWidget()
    spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    return spacer


# 主色文字样式（状态标签用）
STYLE_OK = "color: #16a34a; font-weight: bold;"
STYLE_ERR = "color: #dc2626; font-weight: bold;"
STYLE_MUTED = "color: #9ca3af;"


class WheelGuard(QObject):
    """屏蔽下拉框 / 数值框的滚轮改值

    QComboBox、QSpinBox 默认响应滚轮, 在表单或表格里上下滚动页面时,
    鼠标划过这些控件就会把字段类型、长度改掉, 属于高频误操作。
    这里用应用级事件过滤器统一吞掉它们的滚轮事件（下拉弹出的列表不受影响）。

    作者: user-lwl
    时间: 2026-11-23 18:20
    """

    # 需要屏蔽滚轮的控件类型
    GUARD_TYPES = (QComboBox, QAbstractSpinBox)

    def eventFilter(self, obj, event):
        """拦截目标控件的滚轮事件

        参数:
            obj: 事件目标
            event: 事件对象

        返回:
            bool: True 表示事件已消费, 不再传给控件本身
        """
        if event.type() == QEvent.Wheel and isinstance(obj, self.GUARD_TYPES):
            event.ignore()
            return True
        return super().eventFilter(obj, event)


def install_wheel_guard(app):
    """为整个应用安装滚轮防误触过滤器

    参数:
        app: QApplication 实例

    返回:
        WheelGuard: 过滤器对象（需保持引用, 否则会被回收）
    """
    guard = WheelGuard(app)
    app.installEventFilter(guard)
    return guard
