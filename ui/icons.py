# -*- coding: utf-8 -*-
"""
图标模块
用代码绘制连接树图标（数据库圆柱 / 数据表网格 / Oracle、MySQL、SQL Server 品牌标识）
以及 QSS 需要的小图标（关闭叉、箭头、勾选等）。
全部以绘制方式生成, 不依赖二进制图片资源, 便于打包与高分屏适配。
作者: user-lwl
时间: 2026-11-23 14:40
"""

import tempfile
from pathlib import Path

from PyQt5.QtCore import QPointF, QRectF, QSize, Qt
from PyQt5.QtGui import (QColor, QFont, QIcon, QPainter, QPainterPath, QPen,
                         QPixmap, QPolygonF)
from PyQt5.QtWidgets import QApplication, QStyle

# 图标画布尺寸（树上以 18px 显示更清晰）
ICON_SIZE = 20

# 品牌色
ORACLE_RED = QColor('#C74634')
MYSQL_BLUE = QColor('#2F86A6')
MSSQL_BLUE = QColor('#3B6EA5')
DB_GREEN = QColor('#2E9E5B')
TABLE_BLUE = QColor('#3B82F6')
DISABLED = QColor('#A9B2C1')

# 缓存: 同一图标反复使用, 避免重复绘制
_CACHE = {}
# QSS 图标路径缓存
_ICON_PATHS = None


def _new_pixmap(size):
    """创建透明画布

    参数:
        size: 边长（像素）

    返回:
        QPixmap: 透明画布
    """
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    return pixmap


def _painter(pixmap):
    """创建开启抗锯齿的画笔

    参数:
        pixmap: 目标画布

    返回:
        QPainter: 画笔
    """
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    return painter


# ==================== 树图标 ====================
def database_icon(opened=True, size=ICON_SIZE):
    """数据库（圆柱）图标

    参数:
        opened: 库是否已打开（已展开加载表时为绿色, 未展开为灰色）
        size: 边长（像素）

    返回:
        QIcon: 数据库图标
    """
    key = ('database', opened, size)
    if key in _CACHE:
        return _CACHE[key]

    pixmap = _new_pixmap(size)
    painter = _painter(pixmap)

    # 打开态用鲜明绿色, 关闭态用中性深灰, 保证在树中一眼可辨
    body = QColor('#27A567') if opened else QColor('#96A1B0')
    edge = body.darker(140)

    width = size - 6
    left = 3
    top = 3
    height = size - 7

    # 柱身
    painter.setPen(QPen(edge, 1))
    painter.setBrush(body)
    painter.drawRect(QRectF(left, top + 3, width, height - 6))
    # 顶部圆面
    painter.drawEllipse(QRectF(left, top, width, 6))
    # 柱身分隔线（两条亮色弧线, 接近常见数据库图标）
    line_color = QColor('#FFFFFF') if opened else QColor('#EDEFF3')
    painter.setPen(QPen(line_color, 1))
    painter.drawArc(QRectF(left, top + 4, width, 6), 0, -180 * 16)
    painter.drawArc(QRectF(left, top + 8, width, 6), 0, -180 * 16)
    # 底部弧线
    painter.setPen(QPen(edge, 1))
    painter.drawArc(QRectF(left, top + height - 7, width, 6), 0, -180 * 16)
    painter.end()

    icon = QIcon(pixmap)
    _CACHE[key] = icon
    return icon


def table_icon(size=ICON_SIZE):
    """数据表（网格）图标

    参数:
        size: 边长（像素）

    返回:
        QIcon: 表图标
    """
    key = ('table', size)
    if key in _CACHE:
        return _CACHE[key]

    pixmap = _new_pixmap(size)
    painter = _painter(pixmap)

    # 表格底板
    painter.setPen(QPen(TABLE_BLUE.darker(120), 1))
    painter.setBrush(TABLE_BLUE)
    painter.drawRoundedRect(QRectF(2, 3, size - 4, size - 6), 2, 2)

    # 表头与网格线
    painter.setPen(QPen(QColor('#FFFFFF'), 1))
    left = 2
    right = size - 2
    top = 3
    bottom = size - 3
    header = top + 4
    row1 = top + 8
    row2 = top + 12
    middle = left + (right - left) / 2

    painter.drawLine(QPointF(left, header), QPointF(right, header))
    painter.drawLine(QPointF(left, row1), QPointF(right, row1))
    painter.drawLine(QPointF(left, row2), QPointF(right, row2))
    painter.drawLine(QPointF(middle, top), QPointF(middle, bottom))
    painter.end()

    icon = QIcon(pixmap)
    _CACHE[key] = icon
    return icon


def connection_icon(db_type, connected=True, size=ICON_SIZE):
    """数据库连接图标（按品牌绘制图形, 不再使用字母方块）

    参数:
        db_type: oracle / mysql / sqlserver
        connected: 是否已连接（未连接整体置灰）
        size: 边长（像素）

    返回:
        QIcon: 连接图标
    """
    key = ('connection', db_type, connected, size)
    if key in _CACHE:
        return _CACHE[key]

    db_type = str(db_type).lower()
    pixmap = _new_pixmap(size)
    painter = _painter(pixmap)
    painter.setPen(Qt.NoPen)

    if db_type == 'mysql':
        _draw_mysql(painter, size, MYSQL_BLUE if connected else DISABLED)
    elif db_type == 'sqlserver':
        _draw_sqlserver(painter, size, MSSQL_BLUE if connected else DISABLED)
    else:
        _draw_oracle(painter, size, ORACLE_RED if connected else DISABLED)

    painter.end()
    icon = QIcon(pixmap)
    _CACHE[key] = icon
    return icon


def _draw_oracle(painter, size, color):
    """绘制 Oracle 红色椭圆环标识

    参数:
        painter: 画笔
        size: 边长
        color: 颜色
    """
    outer = QRectF(size * 0.03, size * 0.29, size * 0.94, size * 0.42)
    inner = QRectF(size * 0.21, size * 0.365, size * 0.58, size * 0.26)

    ring = QPainterPath()
    ring.addEllipse(outer)
    hole = QPainterPath()
    hole.addEllipse(inner)
    painter.fillPath(ring.subtracted(hole), color)


def _draw_mysql(painter, size, color):
    """绘制 MySQL 海豚剪影（头部在左上, 胸鳍在左下, 尾鳍在右下）

    参数:
        painter: 画笔
        size: 边长
        color: 颜色
    """
    s = size / 20.0

    # 身体: 吻部在左上, 背脊向右上拱起后顺势下弯, 尾部在右下收成细尾柄
    body = QPainterPath()
    body.moveTo(2.9 * s, 7.9 * s)
    body.cubicTo(3.7 * s, 5.7 * s, 5.7 * s, 4.3 * s, 8.1 * s, 4.2 * s)
    body.cubicTo(10.3 * s, 4.2 * s, 11.8 * s, 5.5 * s, 12.3 * s, 7.4 * s)
    body.cubicTo(12.7 * s, 9.1 * s, 12.7 * s, 10.5 * s, 12.2 * s, 11.4 * s)
    body.cubicTo(11.4 * s, 12.1 * s, 10.5 * s, 12.1 * s, 9.8 * s, 11.5 * s)
    body.cubicTo(8.1 * s, 10.5 * s, 6.5 * s, 10.1 * s, 5.3 * s, 9.7 * s)
    body.cubicTo(4.1 * s, 9.3 * s, 3.1 * s, 8.7 * s, 2.9 * s, 7.9 * s)
    body.closeSubpath()
    painter.fillPath(body, color)

    # 背鳍（向后倾斜的弧形三角, 基部压进背部避免出现缝隙）
    fin = QPainterPath()
    fin.moveTo(7.3 * s, 5.3 * s)
    fin.cubicTo(7.5 * s, 3.9 * s, 7.8 * s, 2.9 * s, 8.3 * s, 2.3 * s)
    fin.cubicTo(8.9 * s, 3.4 * s, 9.5 * s, 4.5 * s, 10.0 * s, 5.4 * s)
    fin.closeSubpath()
    painter.fillPath(fin, color)

    # 尾鳍（根部宽且压进尾柄, 上下两叶张开后于中段内凹成燕尾）
    tail = QPainterPath()
    tail.moveTo(12.4 * s, 10.8 * s)
    tail.cubicTo(13.7 * s, 10.2 * s, 15.1 * s, 10.0 * s, 16.5 * s, 10.2 * s)
    tail.cubicTo(15.8 * s, 11.3 * s, 14.8 * s, 12.3 * s, 14.0 * s, 13.0 * s)
    tail.cubicTo(15.0 * s, 14.1 * s, 15.8 * s, 15.3 * s, 16.1 * s, 16.6 * s)
    tail.cubicTo(13.6 * s, 15.6 * s, 11.6 * s, 13.6 * s, 10.2 * s, 11.9 * s)
    tail.closeSubpath()
    painter.fillPath(tail, color)

    # 胸鳍（自腹部向左下伸展的弧形叶片, 根部整条压在身体内部）
    flipper = QPainterPath()
    flipper.moveTo(5.2 * s, 9.0 * s)
    flipper.cubicTo(4.7 * s, 10.6 * s, 4.2 * s, 12.2 * s, 4.0 * s, 13.6 * s)
    flipper.cubicTo(5.6 * s, 12.9 * s, 6.8 * s, 12.1 * s, 7.6 * s, 10.6 * s)
    flipper.closeSubpath()
    painter.fillPath(flipper, color)

    # 眼睛
    painter.setBrush(QColor('#FFFFFF'))
    painter.drawEllipse(QPointF(5.3 * s, 7.1 * s), 0.75 * s, 0.75 * s)


def _draw_sqlserver(painter, size, color):
    """绘制 SQL Server 立体方块标识（上凹下凸的六边形, 中缝分左右两面）

    参数:
        painter: 画笔
        size: 边长
        color: 颜色
    """
    s = size / 20.0

    # 整体轮廓: 左右顶点 + 顶部中间凹陷 + 底部中间凸起
    left_face = QPolygonF([
        QPointF(1.2 * s, 3.4 * s), QPointF(10 * s, 7.4 * s),
        QPointF(10 * s, 17.2 * s), QPointF(1.2 * s, 11.2 * s),
    ])
    right_face = QPolygonF([
        QPointF(10 * s, 7.4 * s), QPointF(18.8 * s, 3.4 * s),
        QPointF(18.8 * s, 11.2 * s), QPointF(10 * s, 17.2 * s),
    ])

    # 两面色差 + 细描边, 保证灰色状态下轮廓也清晰
    edge = color.darker(150)
    painter.setPen(QPen(edge, max(0.8, size * 0.05)))
    painter.setBrush(color.lighter(165))
    painter.drawPolygon(left_face)
    painter.setBrush(color.darker(105))
    painter.drawPolygon(right_face)


def folder_icon():
    """文件夹图标（用于 SQL Server 的 dbo 分组）

    返回:
        QIcon: 系统文件夹图标
    """
    key = ('folder', ICON_SIZE)
    if key in _CACHE:
        return _CACHE[key]

    style = QApplication.style()
    icon = style.standardIcon(QStyle.SP_DirIcon)
    _CACHE[key] = icon
    return icon


def icon_size():
    """树中使用的图标尺寸

    返回:
        QSize: 图标尺寸
    """
    return QSize(18, 18)


# ==================== QSS 小图标 ====================
def _icon_dir():
    """获取 QSS 图标缓存目录（优先应用目录, 不可写时退回系统临时目录）

    返回:
        Path: 可写目录
    """
    candidates = []
    try:
        from config import PROJECT_ROOT
        candidates.append(Path(PROJECT_ROOT) / 'cache' / 'icons')
    except Exception:
        pass
    candidates.append(Path(tempfile.gettempdir()) / 'oracle_helper_icons')

    for folder in candidates:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            probe = folder / '.write_test'
            probe.write_text('ok', encoding='utf-8')
            probe.unlink()
            return folder
        except OSError:
            continue
    return Path(tempfile.gettempdir())


def _save_cross(path, size, color):
    """保存叉号图标

    参数:
        path: 输出路径
        size: 边长
        color: 颜色
    """
    pixmap = _new_pixmap(size)
    painter = _painter(pixmap)
    painter.setPen(QPen(QColor(color), max(1.0, size * 0.14),
                        Qt.SolidLine, Qt.RoundCap))
    margin = size * 0.3
    painter.drawLine(QPointF(margin, margin), QPointF(size - margin, size - margin))
    painter.drawLine(QPointF(size - margin, margin), QPointF(margin, size - margin))
    painter.end()
    pixmap.save(path)


def _save_chevron(path, size, color, direction):
    """保存箭头图标

    参数:
        path: 输出路径
        size: 边长
        color: 颜色
        direction: down / up / right
    """
    pixmap = _new_pixmap(size)
    painter = _painter(pixmap)
    painter.setPen(QPen(QColor(color), max(1.0, size * 0.12),
                        Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))

    line = QPainterPath()
    if direction == 'down':
        line.moveTo(size * 0.24, size * 0.40)
        line.lineTo(size * 0.50, size * 0.64)
        line.lineTo(size * 0.76, size * 0.40)
    elif direction == 'up':
        line.moveTo(size * 0.24, size * 0.62)
        line.lineTo(size * 0.50, size * 0.38)
        line.lineTo(size * 0.76, size * 0.62)
    elif direction == 'left':
        line.moveTo(size * 0.62, size * 0.24)
        line.lineTo(size * 0.38, size * 0.50)
        line.lineTo(size * 0.62, size * 0.76)
    else:
        line.moveTo(size * 0.40, size * 0.24)
        line.lineTo(size * 0.64, size * 0.50)
        line.lineTo(size * 0.40, size * 0.76)
    painter.drawPath(line)
    painter.end()
    pixmap.save(path)


def _save_check(path, size, color):
    """保存对勾图标

    参数:
        path: 输出路径
        size: 边长
        color: 颜色
    """
    pixmap = _new_pixmap(size)
    painter = _painter(pixmap)
    painter.setPen(QPen(QColor(color), max(1.5, size * 0.16),
                        Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    line = QPainterPath()
    line.moveTo(size * 0.22, size * 0.52)
    line.lineTo(size * 0.42, size * 0.72)
    line.lineTo(size * 0.78, size * 0.28)
    painter.drawPath(line)
    painter.end()
    pixmap.save(path)


def _save_dash(path, size, color):
    """保存横线图标（复选框不确定态）

    参数:
        path: 输出路径
        size: 边长
        color: 颜色
    """
    pixmap = _new_pixmap(size)
    painter = _painter(pixmap)
    painter.setPen(QPen(QColor(color), max(1.5, size * 0.16),
                        Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(size * 0.25, size * 0.5), QPointF(size * 0.75, size * 0.5))
    painter.end()
    pixmap.save(path)


def _save_dot(path, size, color):
    """保存圆点图标（单选选中态）

    参数:
        path: 输出路径
        size: 边长
        color: 颜色
    """
    pixmap = _new_pixmap(size)
    painter = _painter(pixmap)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(QPointF(size / 2.0, size / 2.0), size * 0.24, size * 0.24)
    painter.end()
    pixmap.save(path)


def get_icon_paths():
    """生成 QSS 所需小图标并返回 名称→路径 映射

    首次调用时把图标绘制成 PNG 保存到缓存目录, 之后直接复用。
    QSS 的 image 只能引用文件, 因此不能用内存 QIcon。

    返回:
        dict: 名称 → 带引号的绝对路径（正斜杠, 便于 QSS 解析）
    """
    global _ICON_PATHS
    if _ICON_PATHS is not None:
        return _ICON_PATHS

    folder = _icon_dir()
    # 名称: (绘制函数, 像素尺寸, 颜色, 附加参数)
    specs = {
        'close': (_save_cross, 16, '#9CA3AF', None),
        'close-hover': (_save_cross, 16, '#DC2626', None),
        'chevron-down': (_save_chevron, 20, '#6B7280', 'down'),
        'chevron-up': (_save_chevron, 20, '#6B7280', 'up'),
        'chevron-right': (_save_chevron, 20, '#9CA3AF', 'right'),
        'chevron-left': (_save_chevron, 20, '#6B7280', 'left'),
        'chevron-right-dark': (_save_chevron, 20, '#6B7280', 'right'),
        'chevron-down-disabled': (_save_chevron, 20, '#C7CED9', 'down'),
        'chevron-up-disabled': (_save_chevron, 20, '#C7CED9', 'up'),
        'check-white': (_save_check, 24, '#FFFFFF', None),
        'dash-white': (_save_dash, 24, '#FFFFFF', None),
        'dot-white': (_save_dot, 24, '#FFFFFF', None),
    }

    paths = {}
    for name, (draw_func, size, color, extra) in specs.items():
        target = folder / f'{name}.png'
        try:
            if not target.exists():
                if extra is None:
                    draw_func(str(target), size, color)
                else:
                    draw_func(str(target), size, color, extra)
            if target.exists():
                paths[name] = f'"{str(target).replace(chr(92), "/")}"'
        except Exception:
            # 单个图标失败不影响其它样式
            continue

    _ICON_PATHS = paths
    return paths
