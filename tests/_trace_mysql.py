# -*- coding: utf-8 -*-
"""参考分析: 从 Navicat 截图描摹 MySQL 海豚轮廓坐标（临时脚本, 分析后删除）

输出 0..20 坐标系下的轮廓点, 供 ui/icons.py 用多边形重绘。
"""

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


def build_grid(image, x0, y0, width, height):
    """把截图区域二值化为网格（2x2 合并）

    参数:
        image: 源图
        x0: 起始 x
        y0: 起始 y
        width: 宽度（2x 像素）
        height: 高度（2x 像素）

    返回:
        list: 二维布尔网格
    """
    grid = []
    for gy in range(height // 2):
        row = []
        for gx in range(width // 2):
            dark = 0
            for dy in range(2):
                for dx in range(2):
                    color = image.pixelColor(x0 + gx * 2 + dx, y0 + gy * 2 + dy)
                    r, g, b = color.red(), color.green(), color.blue()
                    if r > 200 and g > 200 and b > 200:
                        continue
                    if b > 230 and r > 190:
                        continue
                    if 60 <= r <= 200 and 60 <= g <= 205 and 70 <= b <= 220:
                        dark += 1
            row.append(dark >= 2)
        grid.append(row)
    return grid


def trace(grid):
    """Moore 邻域轮廓追踪（取最上最左前景点的外轮廓）

    参数:
        grid: 二维布尔网格

    返回:
        list: [(x, y), ...] 网格坐标
    """
    height = len(grid)
    width = len(grid[0])

    start = None
    for y in range(height):
        for x in range(width):
            if grid[y][x]:
                start = (x, y)
                break
        if start:
            break
    if start is None:
        return []

    # 8 邻域, 从右开始顺时针
    neighbors = [(1, 0), (1, 1), (0, 1), (-1, 1),
                 (-1, 0), (-1, -1), (0, -1), (1, -1)]

    def inside(x, y):
        return 0 <= x < width and 0 <= y < height and grid[y][x]

    contour = [start]
    current = start
    back = (start[0] - 1, start[1])

    for _ in range(width * height * 8):
        back_index = neighbors.index((back[0] - current[0], back[1] - current[1]))
        found = None
        for step in range(1, 9):
            dx, dy = neighbors[(back_index + step) % 8]
            candidate = (current[0] + dx, current[1] + dy)
            if inside(*candidate):
                found = candidate
                prev_index = (back_index + step - 1) % 8
                back = (current[0] + neighbors[prev_index][0],
                        current[1] + neighbors[prev_index][1])
                break
        if found is None:
            break
        if found == start and len(contour) > 2:
            break
        contour.append(found)
        current = found
    return contour


def simplify(points, step=2):
    """等间隔取点简化轮廓

    参数:
        points: 原始点
        step: 间隔

    返回:
        list: 简化后的点
    """
    if len(points) <= 8:
        return points
    result = points[::step]
    if points[-1] not in result:
        result.append(points[-1])
    return result


def main():
    """输出轮廓坐标"""
    app = QApplication(sys.argv)
    image = QImage(SOURCE)

    # MySQL 图标区域: x 14..44, y 60..90（2x 像素）
    grid = build_grid(image, 14, 60, 30, 30)
    for row in grid:
        print(''.join('#' if cell else '.' for cell in row))

    contour = trace(grid)
    print('轮廓点数:', len(contour))

    height = len(grid)
    scale = 20.0 / max(len(grid), len(grid[0]))
    points = simplify(contour, 1)
    converted = [(round(x * scale + scale / 2, 1), round(y * scale + scale / 2, 1))
                 for x, y in points]
    print('归一化坐标:')
    print(converted)


if __name__ == '__main__':
    main()
