# -*- coding: utf-8 -*-
"""
界面缩放适配（分辨率 + 系统缩放比例）

只开启 Qt 的 AA_EnableHighDpiScaling 时, "高分辨率 + 系统 100% 缩放" 的
机器上界面与文字会显得特别小; 而系统缩放为 125% / 150% 时, Qt 默认按
Round 策略取整（150% -> 2.0）, 若强行改成 PassThrough 精确缩放,
非整数倍率反而会让文字发虚。

这里沿用「网评正式库制作工具」的做法:
    自动模式: 目标总缩放 = max(Qt 基础缩放, 屏幕物理高度 / 基准等效高度)
              只放大、不缩小, 让「字号 / 屏幕高度」的比例与基准机一致;
    手动模式: 直接指定总缩放（1.0 ~ 2.0）, 按 Qt 基础缩放精确换算。

两种模式都通过环境变量 QT_SCALE_FACTOR 传递, 必须在创建 QApplication
之前调用 apply_scale_env()。

作者: user-lwl
时间: 2026-11-23 18:25
"""

import ctypes
import math
import os

# 基准等效逻辑高度: 1080p（100% 缩放）下轻微放大 1.2 倍即可让界面清晰可读,
# 而 2240×1400 + 150% 缩放（Qt 取整后为 2.0）时 1400/900 < 2.0,
# 自动模式不会额外放大, 保持系统原生整数缩放, 文字最清晰
BASE_EQUIV_HEIGHT = 900.0

# 自动模式额外缩放的上下限（不缩小、最多放大到 2 倍总缩放）
_EXTRA_MIN = 1.0
_EXTRA_MAX = 2.0

_dpi_aware_done = False


def _ensure_dpi_aware():
    """确保进程为 DPI 感知模式

    未感知时 Windows 会对 GetSystemMetrics / GetDeviceCaps 做虚拟化,
    读到的分辨率和 DPI 都不是真实值。必须在创建 QApplication 之前调用。

    作者: user-lwl
    时间: 2026-11-23 18:25
    """
    global _dpi_aware_done
    if _dpi_aware_done:
        return
    _dpi_aware_done = True
    try:
        # 优先 Per-Monitor V2（Win10 1703+，与 Qt 默认一致）
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def system_scale():
    """读取主屏系统 DPI 缩放比例（96 DPI = 100%）

    返回:
        float: 系统缩放比例, 读取失败时返回 1.0

    作者: user-lwl
    时间: 2026-11-23 18:25
    """
    _ensure_dpi_aware()
    try:
        user32 = ctypes.windll.user32
        dc = user32.GetDC(0)
        try:
            dpi = ctypes.windll.gdi32.GetDeviceCaps(dc, 88)  # LOGPIXELSX
        finally:
            user32.ReleaseDC(0, dc)
        if dpi > 0:
            return max(1.0, dpi / 96.0)
    except Exception:
        pass
    return 1.0


def screen_height():
    """读取主屏物理像素高度

    返回:
        int: 主屏高度（物理像素）, 读取失败时返回 1080

    作者: user-lwl
    时间: 2026-11-23 18:25
    """
    _ensure_dpi_aware()
    try:
        height = ctypes.windll.user32.GetSystemMetrics(1)  # SM_CYSCREEN
        if height > 0:
            return int(height)
    except Exception:
        pass
    return 1080


def _qt_base_scale(sys_scale):
    """计算 Qt 基础缩放

    AA_EnableHighDpiScaling 默认按 Round 策略对系统缩放取整:
    150% 取整为 2.0、125% 取整为 1.0, 额外缩放必须相对该基础值换算。

    参数:
        sys_scale: 系统 DPI 缩放比例

    返回:
        float: Qt 基础缩放

    作者: user-lwl
    时间: 2026-11-23 18:25
    """
    return max(1.0, float(math.floor(sys_scale + 0.5)))


def compute_extra_scale(setting, height, sys_scale):
    """计算额外缩放倍率（QT_SCALE_FACTOR, 与 Qt 基础缩放叠加后为总缩放）

    参数:
        setting: 界面大小设置, "auto" 或 "1.0"/"1.25"/"1.5"/"1.75"/"2.0"
        height: 主屏物理像素高度
        sys_scale: 系统 DPI 缩放比例

    返回:
        float: 额外缩放倍率; 1.0 表示不做额外缩放

    作者: user-lwl
    时间: 2026-11-23 18:25
    """
    sys_scale = max(0.5, float(sys_scale or 1.0))
    # Qt 会把系统缩放取整为基础缩放, 两种模式都按该基础值换算
    qt_base = _qt_base_scale(sys_scale)
    setting = (setting or "auto").strip().lower()

    if setting != "auto":
        # 手动档位为总缩放目标, 按 Qt 基础缩放精确换算（允许缩小、不做取整）
        try:
            target = float(setting)
        except ValueError:
            return 1.0
        if target < 0.5:
            return 1.0
        return max(0.5, min(_EXTRA_MAX, target / qt_base))

    # 自动模式: 目标总缩放 = max(Qt 基础缩放, 屏幕物理高度 / 基准等效逻辑高度)
    # 只放大、不缩小, 使「字号 / 屏幕高度」比例与基准机一致
    target = max(qt_base, min(_EXTRA_MAX, height / BASE_EQUIV_HEIGHT))
    return max(_EXTRA_MIN, min(_EXTRA_MAX, target / qt_base))


def apply_scale_env(setting=""):
    """计算并设置 QT_SCALE_FACTOR 环境变量（创建 QApplication 之前调用）

    参数:
        setting: 界面大小设置; 留空时读取本地配置的 settings.ui_scale（缺省 auto）

    作者: user-lwl
    时间: 2026-11-23 18:25
    """
    if not setting:
        setting = _read_ui_scale_setting()

    extra = compute_extra_scale(setting, screen_height(), system_scale())
    if extra > 1.005 or extra < 0.995:
        os.environ["QT_SCALE_FACTOR"] = "%g" % extra


def _read_ui_scale_setting():
    """从配置文件读取界面大小设置

    返回:
        str: "auto" 或具体倍率文本

    作者: user-lwl
    时间: 2026-11-23 18:25
    """
    try:
        import json

        from config import get_config_file
        with open(get_config_file(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return str((data.get("settings") or {}).get("ui_scale") or "auto")
    except Exception:
        return "auto"
