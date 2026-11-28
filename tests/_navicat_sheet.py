# -*- coding: utf-8 -*-
"""参考分析: 把导出的 64x64 图标拼成预览图（临时脚本, 分析后删除）"""

import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'windows')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont, QImage, QPainter, QPixmap
from PyQt5.QtWidgets import QApplication

FOLDER = r'C:\Users\om\AppData\Local\Temp\navicat_icons_0s1svtj1'
BASE = os.path.dirname(os.path.abspath(__file__))


def main():
    """生成拼图"""
    app = QApplication(sys.argv)

    names = [n for n in sorted(os.listdir(FOLDER))
             if n.startswith('png_') and n.endswith('_64x64.png')]
    names = names[:64]

    cell = 88
    columns = 8
    rows = (len(names) + columns - 1) // columns
    canvas = QPixmap(columns * cell, rows * cell)
    canvas.fill(QColor('#FFFFFF'))

    painter = QPainter(canvas)
    painter.setFont(QFont('Consolas', 7))
    for index, name in enumerate(names):
        row, column = divmod(index, columns)
        image = QImage(os.path.join(FOLDER, name))
        scaled = image.scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        x = column * cell + 12
        y = row * cell + 4
        painter.drawImage(x, y, scaled)
        painter.setPen(QColor('#666666'))
        painter.drawText(column * cell + 2, y + 76, name.split('_')[1])
    painter.end()

    target = os.path.join(BASE, '_navicat_sheet.png')
    canvas.save(target)
    print('已保存:', target, '数量:', len(names))


if __name__ == '__main__':
    main()
