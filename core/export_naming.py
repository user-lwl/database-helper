# -*- coding: utf-8 -*-
"""
导出文件命名规则

统一约定: 基名(库名/表名) + [_时间戳] + [_注释] + 扩展名,
例如 appdb_20261127171300.dmp、appdb_20261127171300_结束备份.dmp。
时间戳默认添加, 由用户在界面上勾选控制; 不勾选时文件名为 基名[_注释].扩展名,
同名文件会被覆盖。时间戳在真正执行导出时生成, 因此每次导出都会得到新文件名。
作者: user-lwl
时间: 2026-11-27 13:10
"""

import os
import re
from datetime import datetime

# 注释最长字符数: 过长会让整条路径逼近 Windows 260 字符上限
MAX_NOTE_LENGTH = 40

# Windows 文件名非法字符（含路径分隔符）
_ILLEGAL_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]')


def sanitize_component(text, max_length=None):
    """清洗文件名片段: 去掉非法字符, 空白转下划线

    参数:
        text: 原始文本（库名/表名/注释）
        max_length: 最大长度, None 表示不限制

    返回:
        str: 可安全用于文件名的片段

    作者: user-lwl
    时间: 2026-11-27 13:10
    """
    cleaned = _ILLEGAL_CHARS.sub('_', str(text or '').strip())
    cleaned = re.sub(r'\s+', '_', cleaned)
    cleaned = cleaned.strip('._')
    if max_length:
        cleaned = cleaned[:max_length].strip('._')
    return cleaned


def timestamp_text(now=None):
    """生成 YYYYMMDDHHMMSS 形式的时间戳

    参数:
        now: 指定时间（测试用）, None 表示当前时间

    返回:
        str: 14 位时间戳, 例如 20261127171300

    作者: user-lwl
    时间: 2026-11-27 13:10
    """
    return (now or datetime.now()).strftime('%Y%m%d%H%M%S')


def normalize_suffix(suffix):
    """统一扩展名格式（保证以单个点开头）

    参数:
        suffix: '.dmp' / 'dmp' / '' 等形式

    返回:
        str: '.dmp' 形式; 无扩展名时返回空字符串

    作者: user-lwl
    时间: 2026-11-27 13:10
    """
    text = str(suffix or '').strip()
    if not text:
        return ''
    return '.' + text.lstrip('.')


def build_export_name(base, suffix, note='', now=None, with_timestamp=True):
    """按统一规则生成导出文件名

    规则: 基名[_时间戳][_注释].扩展名, 例如 appdb_20261127171300_结束备份.dmp
    时间戳默认添加; with_timestamp=False 时只保留基名与注释, 同名文件会被覆盖。

    参数:
        base: 库名或表名
        suffix: 扩展名（.dmp / .sql / .bak / .xlsx / .dbf）
        note: 可选注释, 空字符串表示不追加
        now: 指定时间（测试用）, None 表示当前时间
        with_timestamp: 是否在文件名中加入时间戳（默认 True）

    返回:
        str: 文件名（不含目录）

    作者: user-lwl
    时间: 2026-11-27 13:10
    """
    name_base = sanitize_component(base) or 'export'
    name = f"{name_base}_{timestamp_text(now)}" if with_timestamp else name_base
    note_text = sanitize_component(note, MAX_NOTE_LENGTH)
    if note_text:
        name = f"{name}_{note_text}"
    return name + normalize_suffix(suffix)


def build_export_path(directory, base, suffix, note='', now=None, with_timestamp=True):
    """在指定目录下生成完整导出路径

    参数:
        directory: 输出目录
        base: 库名或表名
        suffix: 扩展名
        note: 可选注释
        now: 指定时间（测试用）, None 表示当前时间
        with_timestamp: 是否在文件名中加入时间戳（默认 True）

    返回:
        str: 完整文件路径

    作者: user-lwl
    时间: 2026-11-27 13:10
    """
    name = build_export_name(base, suffix, note, now=now,
                             with_timestamp=with_timestamp)
    return os.path.join(str(directory or ''), name)
