# -*- coding: utf-8 -*-
"""
路径配置模块
统一管理配置文件、日志目录位置:
    - 源码运行: 使用项目根目录
    - PyInstaller 打包运行: 使用 exe 所在目录（避免写入临时解包目录导致配置丢失）
作者: user-lwl
时间: 2026-11-22 16:40
"""

import os
import sys
from pathlib import Path


def _get_base_dir():
    """获取应用基础目录

    打包(frozen)模式下返回 exe 所在目录, 保证 config.json/log 目录
    在多次运行之间持久保存; 源码模式返回本文件所在目录。

    返回:
        Path: 基础目录
    """
    if getattr(sys, 'frozen', False):
        # PyInstaller 打包运行: exe 真实所在目录
        return Path(sys.executable).parent
    return Path(__file__).parent


# 基础目录: 配置与日志的存放根
PROJECT_ROOT = _get_base_dir()

# 资源目录: 打包时解包到 _MEIPASS, 源码运行时为项目 resources 目录
if getattr(sys, 'frozen', False):
    RESOURCE_DIR = Path(getattr(sys, '_MEIPASS', PROJECT_ROOT)) / "resources"
else:
    RESOURCE_DIR = PROJECT_ROOT / "resources"

LOG_DIR = PROJECT_ROOT / "log"
CONFIG_FILE = PROJECT_ROOT / "config.json"


def ensure_directories():
    """确保运行所需目录存在"""
    LOG_DIR.mkdir(exist_ok=True)


def get_log_dir():
    """获取日志目录路径

    返回:
        str: 日志目录字符串
    """
    return str(LOG_DIR)


def get_config_file():
    """获取配置文件路径

    返回:
        str: 配置文件路径字符串
    """
    return str(CONFIG_FILE)


def get_resource_file(relative_name):
    """获取资源文件绝对路径（兼容打包与源码运行）

    参数:
        relative_name: 相对 resources 目录的文件名

    返回:
        str: 资源文件路径
    """
    return str(RESOURCE_DIR / relative_name)
