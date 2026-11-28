# -*- coding: utf-8 -*-
"""参考对比: 16px 实际尺寸下 Navicat 图标与本项目图标对比（临时脚本）"""

import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'windows')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont, QImage, QPainter, QPixmap
from PyQt5.QtWidgets import QApplication

from ui.icons import connection_icon

SOURCE = (r'C:\Users\om\AppData\Local\CodeBuddyExtension\Data\9177f4a0-0984-4489-ac4b-dfd41b181f59'
          r'\CodeBuddyIDE\9177f4a0-0984-4489-ac4b-dfd41b181f59\history'
          r'\79cbbaa2a2e0901452ebe0b6a3f555f6\fc10aba95d2d4730bc971a54c4e12351'
          r'\assets\image.66f74e6477.png')
BASE = os.path.dirname(os.path.abspath(__file__))

# 参考截图中三个图标的 16x16 区域（截图是 2x 缩放, 取 32x32 后缩到 16）
REGIONS = [
    ('sqlserver', 14, 22, 30, 24),
    ('mysql', 14, 60, 30, 28),
    ('oracle', 12, 110, 32, 16),
]


def main():
    """生成对比图"""
    app = QApplication(sys.argv)
    source = QImage(SOURCE)

    scale = 5
    cell_w, cell_h = 120, 200
    canvas = QPixmap(cell_w * 3, cell_h)
    canvas.fill(QColor('#FFFFFF'))
    painter = QPainter(canvas)
    painter.setFont(QFont('Microsoft YaHei UI', 8))

    for index, (name, x, y, w, h) in enumerate(REGIONS):
        base_x = index * cell_w
        # 参考图（最近邻放大, 保留原始像素观感）
        reference = source.copy(x, y, w, h).scaled(16 * scale, 16 * scale,
                                                  Qt.IgnoreAspectRatio,
                                                  Qt.FastTransformation)
        painter.drawImage(base_x + 12, 26, reference)

        # 我们绘制的图标
        ours = connection_icon(name, False).pixmap(16, 16).scaled(
            16 * scale, 16 * scale, Qt.IgnoreAspectRatio, Qt.FastTransformation)
        painter.drawPixmap(base_x + 12, 110, ours)

        painter.setPen(QColor('#333333'))
        painter.drawText(base_x + 12, 16, f'{name}: 参考(上) / 本项目(下)')

    painter.end()
    target = os.path.join(BASE, '_compare_16.png')
    canvas.save(target)
    print('已保存:', target)


if __name__ == '__main__':
    main()
