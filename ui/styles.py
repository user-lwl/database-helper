# -*- coding: utf-8 -*-
"""
全局样式表模块
提供现代卡片式 UI 的全局 QSS 样式（浅灰背景 + 白色圆角卡片 + 蓝色主色）
作者: user-lwl
时间: 2026-11-22 10:35
"""

# ============ 配色常量 ============
COLOR_BG = "#eef1f5"          # 窗口背景（浅灰蓝）
COLOR_CARD = "#ffffff"        # 卡片背景（纯白）
COLOR_PRIMARY = "#2563eb"     # 主色（蓝色）
COLOR_PRIMARY_HOVER = "#1d4ed8"   # 主色悬停
COLOR_PRIMARY_PRESSED = "#1e40af" # 主色按下
COLOR_TEXT = "#111827"        # 主文字色（深灰黑）
COLOR_TEXT_SUB = "#4b5563"    # 次要文字色
COLOR_TEXT_MUTE = "#9ca3af"   # 弱化文字色
COLOR_BORDER = "#d8dee9"      # 边框色
COLOR_DANGER = "#dc2626"      # 危险色（红）
COLOR_SUCCESS = "#16a34a"     # 成功色（绿）
COLOR_WARNING = "#d97706"     # 警告色（橙）
COLOR_INPUT_BG = "#f9fafb"    # 输入框浅色背景
COLOR_HOVER_ROW = "#eff6ff"   # 表格行悬停色

# 全局字体（Windows 中文环境优先微软雅黑 UI）
FONT_FAMILY = "'Microsoft YaHei UI', 'Microsoft YaHei', 'Segoe UI', sans-serif"

# 等宽字体（SQL 编辑器用）: 空格与字符等宽, 关键字/字段之间留白清晰, 便于对齐阅读
MONO_FONT_FAMILY = ("'Cascadia Mono', 'JetBrains Mono', 'Consolas', "
                    "'Source Code Pro', 'DejaVu Sans Mono', 'Courier New', monospace")

# 主按钮内联样式
# QMessageBox 等由 Qt 内部创建的按钮无法可靠地通过 #primaryBtn 选择器着色,
# 需要直接设置内联样式, 保证"Excel / DBF"按钮呈蓝色可点击状态
PRIMARY_BUTTON_QSS = f"""
QPushButton {{
    background-color: {COLOR_PRIMARY};
    color: #ffffff;
    border: none;
    border-radius: 6px;
    padding: 6px 18px;
    font-weight: bold;
    min-width: 96px;
}}
QPushButton:hover {{
    background-color: {COLOR_PRIMARY_HOVER};
}}
QPushButton:pressed {{
    background-color: {COLOR_PRIMARY_PRESSED};
}}
"""

# ============ 全局 QSS ============
GLOBAL_QSS = f"""
/* ================= 全局 ================= */
QWidget {{
    font-family: {FONT_FAMILY};
    font-size: 12px;
    color: {COLOR_TEXT};
}}
QMainWindow, QDialog {{
    background-color: {COLOR_BG};
}}
QToolTip {{
    background-color: {COLOR_TEXT};
    color: #ffffff;
    border: none;
    padding: 4px 8px;
    border-radius: 4px;
    font-size: 10px;
}}

/* ================= 卡片容器 ================= */
QFrame#card {{
    background-color: {COLOR_CARD};
    border-radius: 12px;
    border: 1px solid #e5e9f0;
}}
QLabel#cardTitle {{
    font-size: 12px;
    font-weight: bold;
    color: {COLOR_TEXT};
}}
QLabel#sectionHint {{
    color: {COLOR_TEXT_MUTE};
    font-size: 10px;
}}
QLabel#subTitle {{
    color: {COLOR_TEXT_MUTE};
    font-size: 10px;
}}
QLabel#versionLabel {{
    color: {COLOR_TEXT_MUTE};
    font-size: 10px;
}}

/* ================= 按钮 ================= */
/* 默认按钮（次要/中性） */
QPushButton {{
    background-color: #f1f3f7;
    color: {COLOR_TEXT_SUB};
    border: 1px solid #e2e6ee;
    border-radius: 6px;
    padding: 4px 14px;
    font-size: 12px;
    min-height: 18px;
}}
QPushButton:hover {{
    background-color: #e7eaf1;
    border-color: #cfd6e4;
}}
QPushButton:pressed {{
    background-color: #dde1ea;
}}
QPushButton:disabled {{
    background-color: #f3f4f6;
    color: #b0b6c0;
    border-color: #e5e7eb;
}}
/* 主按钮（蓝色实心） */
QPushButton#primaryBtn {{
    background-color: {COLOR_PRIMARY};
    color: #ffffff;
    border: none;
    border-radius: 6px;
    padding: 4px 14px;
    font-weight: bold;
}}
QPushButton#primaryBtn:hover {{
    background-color: {COLOR_PRIMARY_HOVER};
}}
QPushButton#primaryBtn:pressed {{
    background-color: {COLOR_PRIMARY_PRESSED};
}}
QPushButton#primaryBtn:disabled {{
    background-color: #a5c0f5;
    color: #eef2ff;
}}
/* 危险按钮（红色） */
QPushButton#dangerBtn {{
    background-color: {COLOR_DANGER};
    color: #ffffff;
    border: none;
    border-radius: 6px;
    padding: 4px 14px;
    font-weight: bold;
}}
QPushButton#dangerBtn:hover {{
    background-color: #b91c1c;
}}
QPushButton#dangerBtn:pressed {{
    background-color: #991b1b;
}}
QPushButton#dangerBtn:disabled {{
    background-color: #f3b4b4;
    color: #fee2e2;
}}
/* 事务按钮: 无未提交修改时置灰不可用, 有未提交修改时绿色/红色高亮,
   避免灰色变白色变化太小导致用户忽略提交/回滚 */
QPushButton#commitBtn {{
    background-color: {COLOR_SUCCESS};
    color: #ffffff;
    border: none;
    border-radius: 6px;
    padding: 4px 14px;
    font-weight: bold;
}}
QPushButton#commitBtn:hover {{
    background-color: #15803d;
}}
QPushButton#commitBtn:pressed {{
    background-color: #166534;
}}
QPushButton#commitBtn:disabled {{
    background-color: #f3f4f6;
    color: #b0b6c0;
    border: 1px solid #e5e7eb;
    font-weight: normal;
}}
QPushButton#rollbackBtn {{
    background-color: {COLOR_DANGER};
    color: #ffffff;
    border: none;
    border-radius: 6px;
    padding: 4px 14px;
    font-weight: bold;
}}
QPushButton#rollbackBtn:hover {{
    background-color: #b91c1c;
}}
QPushButton#rollbackBtn:pressed {{
    background-color: #991b1b;
}}
QPushButton#rollbackBtn:disabled {{
    background-color: #f3f4f6;
    color: #b0b6c0;
    border: 1px solid #e5e7eb;
    font-weight: normal;
}}
/* 扁平文字按钮 */
QPushButton#flatBtn {{
    background: transparent;
    border: none;
    color: {COLOR_PRIMARY};
    padding: 2px 6px;
}}
QPushButton#flatBtn:hover {{
    color: {COLOR_PRIMARY_HOVER};
    background-color: #eff6ff;
    border-radius: 6px;
}}

/* ================= 输入框 ================= */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QTimeEdit, QDateTimeEdit {{
    background-color: {COLOR_INPUT_BG};
    border: 1px solid {COLOR_BORDER};
    border-radius: 6px;
    padding: 2px 7px;
    min-height: 16px;
    selection-background-color: {COLOR_PRIMARY};
    selection-color: #ffffff;
}}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover,
QDateEdit:hover, QTimeEdit:hover, QDateTimeEdit:hover {{
    border-color: #b6c2d9;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QDateEdit:focus, QTimeEdit:focus, QDateTimeEdit:focus {{
    border-color: {COLOR_PRIMARY};
    background-color: #ffffff;
}}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled,
QDateEdit:disabled, QTimeEdit:disabled, QDateTimeEdit:disabled {{
    background-color: #f3f4f6;
    color: #b0b6c0;
    border-color: #e5e7eb;
}}
QLineEdit#searchInput {{
    border-radius: 12px;
    padding: 2px 10px;
}}

/* ================= 数值框上下调节按钮 ================= */
QSpinBox, QDoubleSpinBox {{
    padding-right: 20px;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 18px;
    margin: 1px 1px 0px 0px;
    border: none;
    border-left: 1px solid #e8ebf1;
    border-top-right-radius: 5px;
    background: transparent;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 18px;
    margin: 0px 1px 1px 0px;
    border: none;
    border-left: 1px solid #e8ebf1;
    border-bottom-right-radius: 5px;
    background: transparent;
}}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
    background-color: #e8eef9;
}}
QSpinBox::up-button:disabled, QDoubleSpinBox::up-button:disabled,
QSpinBox::down-button:disabled, QDoubleSpinBox::down-button:disabled {{
    background: transparent;
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url(@chevron-up@);
    width: 9px;
    height: 9px;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url(@chevron-down@);
    width: 9px;
    height: 9px;
}}
QSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:disabled {{
    image: url(@chevron-up-disabled@);
}}
QSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:disabled {{
    image: url(@chevron-down-disabled@);
}}

/* ================= 日期/时间框（保留日历下拉按钮） ================= */
QDateEdit, QTimeEdit, QDateTimeEdit {{
    padding-right: 20px;
}}
/* 上下调节按钮与日历按钮会重叠, 这里隐藏调节按钮, 统一用日历弹层选择 */
QDateEdit::up-button, QTimeEdit::up-button, QDateTimeEdit::up-button,
QDateEdit::down-button, QTimeEdit::down-button, QDateTimeEdit::down-button {{
    width: 0px;
    height: 0px;
    border: none;
    background: transparent;
}}
QDateEdit::drop-down, QTimeEdit::drop-down, QDateTimeEdit::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 20px;
    border: none;
    border-left: 1px solid #e8ebf1;
    background: transparent;
}}
QDateEdit::drop-down:hover, QTimeEdit::drop-down:hover, QDateTimeEdit::drop-down:hover {{
    background-color: #e8eef9;
    border-top-right-radius: 5px;
    border-bottom-right-radius: 5px;
}}
QDateEdit::down-arrow, QTimeEdit::down-arrow, QDateTimeEdit::down-arrow {{
    image: url(@chevron-down@);
    width: 10px;
    height: 10px;
}}

/* ================= 下拉框箭头 ================= */
/* 注意: Qt QSS 不支持用 border 拼三角形, 必须使用图片,
   图标由 ui/icons.py 在运行时生成（见 get_global_qss 替换） */
QComboBox {{
    padding-right: 22px;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 20px;
    border: none;
    border-left: 1px solid #e8ebf1;
    background: transparent;
}}
QComboBox::drop-down:hover {{
    background-color: #e8eef9;
    border-top-right-radius: 5px;
    border-bottom-right-radius: 5px;
}}
QComboBox::drop-down:disabled {{
    background: transparent;
}}
QComboBox::down-arrow {{
    image: url(@chevron-down@);
    width: 10px;
    height: 10px;
}}
QComboBox::down-arrow:on {{
    image: url(@chevron-up@);
}}
QComboBox::down-arrow:disabled {{
    image: url(@chevron-down-disabled@);
}}
QComboBox QAbstractItemView {{
    background-color: #ffffff;
    border: 1px solid {COLOR_BORDER};
    border-radius: 6px;
    padding: 3px;
    selection-background-color: {COLOR_PRIMARY};
    selection-color: #ffffff;
    outline: none;
}}
QComboBox QAbstractItemView::item {{
    min-height: 24px;
    border-radius: 5px;
    padding: 1px 6px;
}}

/* ================= 复选框 / 单选框 ================= */
QCheckBox, QRadioButton {{
    spacing: 5px;
    color: {COLOR_TEXT_SUB};
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 14px;
    height: 14px;
    border: 1px solid {COLOR_BORDER};
    background-color: #ffffff;
}}
QCheckBox::indicator {{
    border-radius: 4px;
}}
QRadioButton::indicator {{
    border-radius: 7px;
}}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{
    border-color: {COLOR_PRIMARY};
}}
QCheckBox::indicator:checked {{
    background-color: {COLOR_PRIMARY};
    border-color: {COLOR_PRIMARY};
    image: url(@check-white@);
}}
QCheckBox::indicator:checked:hover {{
    background-color: {COLOR_PRIMARY_HOVER};
    border-color: {COLOR_PRIMARY_HOVER};
}}
QCheckBox::indicator:indeterminate {{
    background-color: {COLOR_PRIMARY};
    border-color: {COLOR_PRIMARY};
    image: url(@dash-white@);
}}
QRadioButton::indicator:checked {{
    background-color: {COLOR_PRIMARY};
    border-color: {COLOR_PRIMARY};
    image: url(@dot-white@);
}}
QRadioButton::indicator:checked:hover {{
    background-color: {COLOR_PRIMARY_HOVER};
    border-color: {COLOR_PRIMARY_HOVER};
}}
QCheckBox:disabled, QRadioButton:disabled {{
    color: #b0b6c0;
}}
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{
    background-color: #f3f4f6;
    border-color: #e5e7eb;
}}
/* 禁用但已勾选: 仍要能看出勾选状态 */
QCheckBox::indicator:checked:disabled {{
    background-color: #c2cee3;
    border-color: #c2cee3;
    image: url(@check-white@);
}}
QCheckBox::indicator:indeterminate:disabled {{
    background-color: #c2cee3;
    border-color: #c2cee3;
    image: url(@dash-white@);
}}
QRadioButton::indicator:checked:disabled {{
    background-color: #c2cee3;
    border-color: #c2cee3;
    image: url(@dot-white@);
}}

/* ================= 标签页 ================= */
/* 标签页: 采用"下划线"式选中态, 避免选中块与内容区边框互相覆盖 */
QTabWidget::pane {{
    border: 1px solid #cfd8e6;
    border-radius: 8px;
    background-color: #ffffff;
    top: -1px;
}}
QTabBar {{
    background: transparent;
    qproperty-drawBase: 0;
}}
QTabBar::tab {{
    background: transparent;
    color: {COLOR_TEXT_MUTE};
    /* 左右留足内边距: 标签还要给关闭叉号留空间, 避免加粗文字边缘被裁切 */
    padding: 6px 16px;
    margin-right: 2px;
    margin-bottom: 2px;
    border: none;
    border-bottom: 2px solid transparent;
    border-radius: 6px 6px 0px 0px;
    font-size: 12px;
    font-weight: bold;
}}
QTabBar::tab:hover {{
    color: {COLOR_TEXT_SUB};
    background-color: #eef2f8;
}}
QTabBar::tab:selected {{
    color: {COLOR_PRIMARY};
    background-color: #ffffff;
    border-bottom: 2px solid {COLOR_PRIMARY};
    margin-bottom: 0px;
}}
/* 标签关闭按钮: 用小叉号图标替换默认的粗黑叉 */
QTabBar::close-button {{
    image: url(@close@);
    subcontrol-position: right;
    width: 8px;
    height: 8px;
    margin-left: 6px;
}}
QTabBar::close-button:hover {{
    image: url(@close-hover@);
}}

/* ================= 表格 ================= */
QTableWidget, QTableView {{
    background-color: #ffffff;
    alternate-background-color: #fafbfc;
    border: 1px solid #e5e9f0;
    border-radius: 8px;
    gridline-color: #f0f2f6;
    selection-background-color: {COLOR_PRIMARY};
    selection-color: #ffffff;
    outline: none;
    font-size: 12px;
}}
QTreeWidget, QTreeView {{
    font-size: 12px;
    outline: none;
}}
QTableWidget::item, QTableView::item {{
    padding: 2px 6px;
    border-bottom: 1px solid #f0f2f6;
}}
QTableWidget::item:hover, QTableView::item:hover {{
    background-color: {COLOR_HOVER_ROW};
    color: {COLOR_TEXT};
}}
/* 选中/当前单元格必须显式给出"蓝底白字":
   仅靠 selection-color 时, 一旦 item 自带 padding/border 等 QSS 属性,
   Qt 不再用调色板绘制选中背景, 文字却是白色 -> 白底白字,
   表现为"改完这一格数据就消失了" */
QTableWidget::item:selected, QTableView::item:selected,
QTableWidget::item:selected:!active, QTableView::item:selected:!active {{
    background-color: {COLOR_PRIMARY};
    color: #ffffff;
}}
QHeaderView {{
    background-color: #ffffff;
    border: none;
}}
QHeaderView::section {{
    background-color: #f4f6fa;
    color: {COLOR_TEXT_SUB};
    font-weight: bold;
    font-size: 12px;
    padding: 5px 6px;
    border: none;
    border-bottom: 1px solid #e5e9f0;
}}
QTableCornerButton::section {{
    background-color: #f4f6fa;
    border: none;
}}

/* ================= 列表 ================= */
QListWidget {{
    background-color: #ffffff;
    border: 1px solid #e5e9f0;
    border-radius: 6px;
    padding: 3px;
    outline: none;
}}
QListWidget::item {{
    color: {COLOR_TEXT_SUB};
    padding: 3px 8px;
    border-radius: 5px;
    margin: 1px 1px;
}}
QListWidget::item:hover {{
    background-color: {COLOR_HOVER_ROW};
    color: {COLOR_TEXT};
}}
QListWidget::item:selected {{
    background-color: {COLOR_PRIMARY};
    color: #ffffff;
}}

/* ================= 进度条 ================= */
QProgressBar {{
    background-color: #e8ebf1;
    border: none;
    border-radius: 3px;
    min-height: 6px;
    max-height: 6px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background-color: {COLOR_PRIMARY};
    border-radius: 3px;
}}

/* ================= 文本域（日志区） ================= */
QTextEdit, QPlainTextEdit {{
    background-color: #fafbfd;
    border: 1px solid #e5e9f0;
    border-radius: 6px;
    padding: 3px;
    selection-background-color: {COLOR_PRIMARY};
    selection-color: #ffffff;
}}
QTextEdit[logArea="true"], QPlainTextEdit[logArea="true"] {{
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 12px;
    color: {COLOR_TEXT_SUB};
}}
/* SQL 编辑器: 全局字体是比例字体, 会把空格挤窄导致语句挤在一起,
   这里改用等宽字体并加大字号与内边距, 语句层次更清楚 */
QPlainTextEdit#sqlEditor {{
    font-family: {MONO_FONT_FAMILY};
    font-size: 14px;
    color: {COLOR_TEXT};
    background-color: #ffffff;
    border: 1px solid {COLOR_BORDER};
    border-radius: 6px;
    padding: 8px;
}}

/* ================= 分组框（兼容旧布局） ================= */
QGroupBox {{
    background-color: {COLOR_CARD};
    border: 1px solid #e5e9f0;
    border-radius: 10px;
    margin-top: 12px;
    padding-top: 8px;
    font-weight: bold;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 14px;
    top: 0px;
    padding: 0 4px;
    color: {COLOR_TEXT};
}}

/* ================= 菜单栏 / 菜单 ================= */
QMenuBar {{
    background-color: {COLOR_CARD};
    border-bottom: 1px solid #e5e9f0;
    padding: 2px 8px;
}}
QMenuBar::item {{
    color: {COLOR_TEXT_SUB};
    padding: 4px 10px;
    border-radius: 5px;
    background: transparent;
}}
QMenuBar::item:selected {{
    background-color: #eff6ff;
    color: {COLOR_PRIMARY};
}}
QMenu {{
    background-color: #ffffff;
    border: 1px solid {COLOR_BORDER};
    border-radius: 6px;
    padding: 5px;
}}
QMenu::item {{
    color: {COLOR_TEXT_SUB};
    padding: 5px 22px 5px 26px;
    border-radius: 5px;
}}
QMenu::item:selected {{
    background-color: {COLOR_PRIMARY};
    color: #ffffff;
}}
QMenu::item:disabled {{
    color: #b0b6c0;
}}
QMenu::separator {{
    height: 1px;
    background-color: #eef0f4;
    margin: 4px 8px;
}}
/* 隐藏原生勾选块: 它只加在可勾选项前面, 会让该项文字比其它项多缩进一段。
   勾选态改由命令文字前的"✓"表示（见 MainWindow.toggle_message_panel） */
QMenu::indicator {{
    width: 0px;
    height: 0px;
}}
QMenu::right-arrow {{
    image: url(@chevron-right@);
    width: 8px;
    height: 8px;
    margin-right: 6px;
}}

/* ================= 状态栏 ================= */
QStatusBar {{
    background-color: {COLOR_BG};
    color: {COLOR_TEXT_MUTE};
    border-top: none;
    font-size: 10px;
}}
QStatusBar::item {{
    border: none;
}}

/* ================= 滚动条 ================= */
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #c9cfdb;
    border-radius: 4px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{
    background: #a8b1c2;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #c9cfdb;
    border-radius: 4px;
    min-width: 30px;
}}
QScrollBar::handle:horizontal:hover {{
    background: #a8b1c2;
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0px;
    height: 0px;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
}}

/* ================= 分隔线 ================= */
QFrame#line {{
    background-color: #eef0f4;
    border: none;
    max-height: 1px;
}}

/* ================= 日历弹出 ================= */
/* 导航条保持白底 + 细分隔线, 不再整块蓝色（原来月份/年份按钮像大色块, 很突兀） */
QCalendarWidget QWidget {{
    alternate-background-color: {COLOR_HOVER_ROW};
    background-color: {COLOR_CARD};
}}
QCalendarWidget #qt_calendar_navigationbar {{
    background-color: {COLOR_CARD};
    border-bottom: 1px solid {COLOR_BORDER};
    min-height: 28px;
}}
QCalendarWidget QToolButton {{
    background-color: transparent;
    color: {COLOR_TEXT};
    border: none;
    border-radius: 4px;
    padding: 3px 8px;
    margin: 2px 1px;
    font-weight: normal;
    font-size: 12px;
}}
QCalendarWidget QToolButton:hover {{
    background-color: #e8eef9;
    color: {COLOR_PRIMARY};
}}
QCalendarWidget QToolButton:pressed {{
    background-color: #dbe7fb;
}}
QCalendarWidget QToolButton::menu-indicator {{
    image: none;
    width: 0px;
}}
/* 上月/下月按钮改用自绘小箭头, 替代 Qt 默认的大号彩色圆形图标 */
QCalendarWidget QToolButton#qt_calendar_prevmonth {{
    qproperty-icon: url(@chevron-left@);
    qproperty-iconSize: 12px 12px;
    padding: 2px 6px;
}}
QCalendarWidget QToolButton#qt_calendar_nextmonth {{
    qproperty-icon: url(@chevron-right-dark@);
    qproperty-iconSize: 12px 12px;
    padding: 2px 6px;
}}
/* 月份/年份下拉内的数字框 */
QCalendarWidget QSpinBox {{
    background-color: {COLOR_CARD};
    color: {COLOR_TEXT};
    border: 1px solid {COLOR_BORDER};
    border-radius: 4px;
    padding: 1px 4px;
    min-height: 16px;
    font-size: 12px;
}}
QCalendarWidget QMenu {{
    background-color: {COLOR_CARD};
    border: 1px solid {COLOR_BORDER};
    color: {COLOR_TEXT};
}}
QCalendarWidget QAbstractItemView:enabled {{
    font-size: 12px;
    color: {COLOR_TEXT};
    background-color: {COLOR_CARD};
    selection-background-color: {COLOR_PRIMARY};
    selection-color: #ffffff;
    outline: none;
}}
QCalendarWidget QAbstractItemView:disabled {{
    color: #c3c8d0;
}}
"""


# 全局像素缩放系数: 值越小界面元素越小(0.85即在基准样式上整体缩小15%)
# 若在高分屏上仍觉得元素偏大, 调小此值即可全局生效, 无需逐项修改
UI_SCALE = 0.85


# 样式结果缓存: 图标路径与缩放只需计算一次
_QSS_CACHE = {}


def get_global_qss():
    """获取全局样式表字符串

    处理两件事:
        1. 把 QSS 中 url(@图标名@) 占位符替换为运行时生成的图标绝对路径;
        2. 按 UI_SCALE 等比缩放所有像素尺寸。

    返回:
        str: 全局 QSS 样式文本
    """
    if UI_SCALE in _QSS_CACHE:
        return _QSS_CACHE[UI_SCALE]

    import re

    qss = GLOBAL_QSS
    icon_paths = {}

    # 注入图标路径（下拉箭头、上下调节箭头、勾选对勾等）
    try:
        from ui.icons import get_icon_paths
        icon_paths = get_icon_paths()
        for name, path in icon_paths.items():
            qss = qss.replace(f"@{name}@", path)
    except Exception:
        # 图标生成失败时下面的兜底会清理占位符, 不影响其它样式
        pass

    # 未能生成的图标统一置为 none, 避免 QSS 解析报错
    qss = re.sub(r"url\(@[\w\-]+@\)", "none", qss)

    if UI_SCALE != 1.0:
        def _scale(match):
            # 所有 px 尺寸按系数缩放; 1px 边框等细线保持最小值 1px
            return f"{max(1, round(int(match.group(1)) * UI_SCALE))}px"

        qss = re.sub(r'(\d+)px', _scale, qss)

    # 仅在图标已成功注入时缓存, 避免在 QApplication 创建之前调用导致缓存了无图标样式
    if icon_paths:
        _QSS_CACHE[UI_SCALE] = qss
    return qss
