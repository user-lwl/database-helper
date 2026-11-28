# -*- coding: utf-8 -*-
"""参考分析: 按颜色筛选 Navicat 内嵌图标（临时脚本, 分析后删除）"""

import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtGui import QImage
from PyQt5.QtWidgets import QApplication

FOLDER = r'C:\Users\om\AppData\Local\Temp\navicat_icons_0s1svtj1'


def classify(image):
    """按不透明像素的平均色归类

    参数:
        image: QImage

    返回:
        tuple: (类别, 平均色, 不透明像素数)
    """
    total_r = total_g = total_b = count = 0
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            if color.alpha() < 80:
                continue
            total_r += color.red()
            total_g += color.green()
            total_b += color.blue()
            count += 1
    if count == 0:
        return 'empty', (0, 0, 0), 0
    r, g, b = total_r / count, total_g / count, total_b / count

    if r > 140 and g < 110 and b < 110:
        return 'red', (r, g, b), count
    if g > 110 and b > 120 and r < 120:
        return 'teal', (r, g, b), count
    if b > 120 and r < 120 and g < 130:
        return 'blue', (r, g, b), count
    return 'gray', (r, g, b), count


def main():
    """筛选并输出候选"""
    app = QApplication(sys.argv)
    buckets = {'red': [], 'teal': [], 'blue': [], 'gray': []}

    for name in sorted(os.listdir(FOLDER)):
        if not name.endswith('.png'):
            continue
        path = os.path.join(FOLDER, name)
        image = QImage(path)
        if image.isNull():
            continue
        kind, color, count = classify(image)
        if count == 0:
            continue
        buckets[kind].append((name, tuple(round(v) for v in color), count))

    for kind in ('red', 'teal', 'blue'):
        print(f'== {kind} ==')
        for item in buckets[kind][:14]:
            print('  ', item)
    print('gray 数量:', len(buckets['gray']))


if __name__ == '__main__':
    main()
