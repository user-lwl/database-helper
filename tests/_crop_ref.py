# -*- coding: utf-8 -*-
"""参考分析: 输出 Navicat 图标的像素掩码（临时脚本, 分析后删除）"""

import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'windows')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtGui import QImage
from PyQt5.QtWidgets import QApplication

SOURCE = (r'C:\Users\om\AppData\Local\CodeBuddyExtension\Data\9177f4a0-0984-4489-ac4b-dfd41b181f59'
          r'\CodeBuddyIDE\9177f4a0-0984-4489-ac4b-dfd41b181f59\history'
          r'\79cbbaa2a2e0901452ebe0b6a3f555f6\fc10aba95d2d4730bc971a54c4e12351'
          r'\assets\image.66f74e6477.png')

REGIONS = {
    'sqlserver': (14, 23, 32, 16),
    'mysql': (14, 30, 32, 16),
    'oracle': (12, 44, 32, 16),
}


def main():
    """输出各图标的像素掩码"""
    app = QApplication(sys.argv)
    image = QImage(SOURCE)
    print('尺寸:', image.width(), image.height())

    for name, (x0, y0, _, _) in REGIONS.items():
        pass

    # 三个图标分别位于三行的左侧, 逐行定位
    bands = [(23, 47), (60, 90), (108, 130)]
    for name, (top, bottom) in zip(REGIONS.keys(), bands):
        print(f'\n== {name} ==')
        for y in range(top, bottom):
            line = ''
            for x in range(10, 48):
                color = image.pixelColor(x, y)
                r, g, b = color.red(), color.green(), color.blue()
                if r > 200 and g > 200 and b > 200:
                    line += '.'
                elif b > 230 and r > 190:
                    line += '.'      # 选中行浅蓝背景
                elif 60 <= r <= 200 and 60 <= g <= 205 and 70 <= b <= 220:
                    line += '#'
                else:
                    line += ','
            print(f'{y:3d} {line}')


if __name__ == '__main__':
    main()
