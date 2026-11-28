# -*- coding: utf-8 -*-
"""图标预览（临时脚本, 放大输出便于和 Navicat 对比）"""

import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'windows')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont, QPainter, QPixmap
from PyQt5.QtWidgets import QApplication

from ui.icons import connection_icon, database_icon, table_icon

BASE = os.path.dirname(os.path.abspath(__file__))


def main():
    """绘制预览图"""
    app = QApplication(sys.argv)

    items = [
        ('Oracle 已连接', connection_icon('oracle', True)),
        ('Oracle 未连接', connection_icon('oracle', False)),
        ('MySQL 已连接', connection_icon('mysql', True)),
        ('MySQL 未连接', connection_icon('mysql', False)),
        ('SQLServer 已连接', connection_icon('sqlserver', True)),
        ('SQLServer 未连接', connection_icon('sqlserver', False)),
        ('库 已打开', database_icon(True)),
        ('库 未打开', database_icon(False)),
        ('表', table_icon()),
    ]

    cell_w, cell_h = 110, 130
    canvas = QPixmap(cell_w * len(items), cell_h)
    canvas.fill(QColor('#FFFFFF'))
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.setFont(QFont('Microsoft YaHei UI', 9))

    for index, (label, icon) in enumerate(items):
        x = index * cell_w
        pixmap = icon.pixmap(20, 20).scaled(64, 64, Qt.KeepAspectRatio,
                                            Qt.SmoothTransformation)
        painter.drawPixmap(x + 23, 20, pixmap)
        painter.setPen(QColor('#333333'))
        painter.drawText(x, 100, cell_w, 26, Qt.AlignCenter, label)

    painter.end()
    target = os.path.join(BASE, '_icons_preview.png')
    canvas.save(target)
    print('已保存:', target)


if __name__ == '__main__':
    main()
