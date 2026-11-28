# -*- coding: utf-8 -*-
"""
统一消息框模块
所有弹窗确保: 挂载父窗口、应用级模态、居中于父窗口、统一按钮文字与样式
解决"弹框不在同一层"的问题
作者: user-lwl
时间: 2026-11-22 10:45
"""

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QMessageBox, QPushButton


def _center_on_parent(dialog, parent):
    """将弹窗居中显示于父窗口中央

    参数:
        dialog: 弹窗对象
        parent: 父窗口对象
    """
    try:
        if parent is None:
            return
        # 以父窗口实际所在窗口为准（父控件可能是子控件）
        window = parent.window() if hasattr(parent, 'window') else parent
        geo = window.frameGeometry()
        center = geo.center()
        dialog.move(center.x() - dialog.width() // 2,
                    center.y() - dialog.height() // 2)
    except Exception:
        # 居中失败时保持默认位置，不影响功能
        pass


class _CenterMessageBox(QMessageBox):
    """显示时自动居中于父窗口的消息框

    QMessageBox 在 exec_ 前尺寸尚未确定, 提前 move 会算错位置（表现为弹到左上角）,
    因此在 showEvent 里居中, 并在事件循环下一轮再校正一次。
    """

    def __init__(self, icon, title, text, parent=None):
        super().__init__(icon, title, text, parent=parent)
        self._center_parent = parent

    def showEvent(self, event):
        """显示后立即居中, 并延迟校正一次尺寸变化"""
        super().showEvent(event)
        _center_on_parent(self, self._center_parent)
        QTimer.singleShot(0, lambda: _center_on_parent(self, self._center_parent))


def _ensure_buttons(box, buttons):
    """为消息框添加统一中文化的自定义按钮

    参数:
        box: QMessageBox 实例
        buttons: [(文字, 角色, 是否默认), ...] 列表

    返回:
        dict: {文字: 按钮} 映射
    """
    mapping = {}
    for text, role, is_default in buttons:
        btn = QPushButton(text)
        if is_default:
            btn.setDefault(True)
            btn.setObjectName("primaryBtn")
        box.addButton(btn, role)
        mapping[text] = btn
    return mapping


def info(parent, title, text, open_links=False):
    """信息提示框

    参数:
        parent: 父窗口
        title: 标题
        text: 内容
        open_links: 是否允许点击富文本里的链接（关于对话框用）
    """
    box = _CenterMessageBox(QMessageBox.Information, title, text, parent=parent)
    box.setModal(True)
    if open_links:
        # QMessageBox 内部标签默认不打开外链, 这里显式打开, 让主页地址可点击
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QLabel
        box.setTextFormat(Qt.RichText)
        box.setTextInteractionFlags(Qt.TextBrowserInteraction)
        label = box.findChild(QLabel, 'qt_msgbox_label')
        if label is not None:
            label.setOpenExternalLinks(True)
    _ensure_buttons(box, [("确定", QMessageBox.AcceptRole, True)])
    box.exec_()


def success(parent, title, text):
    """成功提示框（绿色图标语义，与 info 区分标题）

    参数:
        parent: 父窗口
        title: 标题
        text: 内容
    """
    box = _CenterMessageBox(QMessageBox.NoIcon, title, text, parent=parent)
    box.setModal(True)
    box.setIconPixmap(_make_pixmap("#16a34a", "✓"))
    _ensure_buttons(box, [("确定", QMessageBox.AcceptRole, True)])
    box.exec_()


def warning(parent, title, text):
    """警告提示框

    参数:
        parent: 父窗口
        title: 标题
        text: 内容
    """
    box = _CenterMessageBox(QMessageBox.Warning, title, text, parent=parent)
    box.setModal(True)
    _ensure_buttons(box, [("确定", QMessageBox.AcceptRole, True)])
    box.exec_()


def error(parent, title, text):
    """错误提示框

    参数:
        parent: 父窗口
        title: 标题
        text: 内容
    """
    box = _CenterMessageBox(QMessageBox.Critical, title, text, parent=parent)
    box.setModal(True)
    _ensure_buttons(box, [("确定", QMessageBox.AcceptRole, True)])
    box.exec_()


def confirm(parent, title, text, default_yes=False):
    """是/否确认框

    参数:
        parent: 父窗口
        title: 标题
        text: 内容
        default_yes: 默认按钮是否为"是"

    返回:
        bool: 用户点击"是"返回 True，否则 False
    """
    box = _CenterMessageBox(QMessageBox.Question, title, text, parent=parent)
    box.setModal(True)
    _ensure_buttons(box, [
        ("是", QMessageBox.YesRole, default_yes),
        ("否", QMessageBox.NoRole, not default_yes),
    ])
    box.exec_()
    clicked = box.clickedButton()
    return clicked is not None and clicked.text() == "是"


def _make_pixmap(color, glyph):
    """绘制彩色圆形图标（用于成功提示等自定义图标）

    参数:
        color: 圆形底色
        glyph: 中心字符

    返回:
        QPixmap: 图标位图
    """
    from PyQt5.QtGui import QPixmap, QPainter, QColor, QPen, QFont
    from PyQt5.QtCore import Qt, QRectF

    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor(color)))
    painter.setBrush(QColor(color))
    painter.drawEllipse(QRectF(4, 4, 56, 56))
    painter.setPen(QPen(QColor("#ffffff")))
    font = QFont("Microsoft YaHei UI", 26, QFont.Bold)
    painter.setFont(font)
    painter.drawText(pix.rect(), Qt.AlignCenter, glyph)
    painter.end()
    return pix
