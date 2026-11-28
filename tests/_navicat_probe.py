# -*- coding: utf-8 -*-
"""参考分析: 扫描 Navicat 可执行文件内嵌的 PNG 图标（临时脚本, 分析后删除）

只读取文件、导出到系统临时目录用于观察, 不修改也不复制到项目中。
作者: user-lwl
时间: 2026-11-23 15:20
"""

import os
import struct
import sys
import tempfile


def scan_png(path, out_dir, max_size=64):
    """扫描文件中所有 PNG 图片

    参数:
        path: 目标文件
        out_dir: 输出目录
        max_size: 只导出宽高不超过该值的图标

    返回:
        list: [(宽, 高, 偏移, 字节数, 输出路径), ...]
    """
    with open(path, 'rb') as f:
        data = f.read()

    results = []
    signature = b'\x89PNG\r\n\x1a\n'
    start = 0
    index = 0
    while True:
        position = data.find(signature, start)
        if position < 0:
            break
        start = position + 8
        if position + 33 > len(data):
            break
        try:
            width, height = struct.unpack('>II', data[position + 16:position + 24])
        except struct.error:
            continue
        if width > max_size or height > max_size or width == 0 or height == 0:
            continue
        # 找 IEND 结束
        end = data.find(b'IEND', position)
        if end < 0:
            continue
        chunk_end = end + 8
        blob = data[position:chunk_end]
        index += 1
        target = os.path.join(out_dir, f'png_{index:03d}_{width}x{height}.png')
        with open(target, 'wb') as f:
            f.write(blob)
        results.append((width, height, position, len(blob), target))
    return results


def main():
    """执行扫描"""
    exe = r'D:\soft\navicat\Navicat Premium 15\navicat.exe'
    if not os.path.exists(exe):
        print('未找到 navicat.exe')
        sys.exit(1)

    out_dir = tempfile.mkdtemp(prefix='navicat_icons_')
    results = scan_png(exe, out_dir, max_size=64)
    print('共导出 PNG:', len(results))
    for width, height, offset, size, target in results[:60]:
        print(f'{width}x{height} offset={offset} size={size} -> {os.path.basename(target)}')
    print('目录:', out_dir)


if __name__ == '__main__':
    main()
