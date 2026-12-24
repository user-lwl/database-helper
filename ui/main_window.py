# -*- coding: utf-8 -*-
"""
主窗口（经典数据库工具布局）
左侧连接树（连接→库/Schema→表）, 右侧多标签表数据工作区,
工具栏提供 新建连接 / 刷新 / 备份 / 还原 / 导出, 底部为消息面板。
作者: user-lwl
时间: 2026-11-22 20:45
"""

import os
import datetime
from pathlib import Path

from PyQt5.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
                             QHBoxLayout, QSplitter, QTabWidget, QTreeWidget,
                             QTreeWidgetItem, QPushButton, QLabel, QTextEdit, QMenu,
                             QAction, QMessageBox, QComboBox, QPlainTextEdit,
                             QFileDialog, QAbstractItemView, QStyle, QLineEdit,
                             QInputDialog)
from PyQt5.QtCore import Qt, QSize
from PyQt5.QtGui import QIcon, QColor, QBrush, QFont

from core.db_client import (create_client, DB_TYPE_LABELS, DB_ORACLE,
                            is_password_expired_error)
from core.task_runner import TaskRunner
from core.task_executor import execute_backup_task
from ui.connection_dialog import ConnectionDialog, PasswordExpiredDialog
from ui.backup_dialog import BackupDialog
from ui.restore_dialog import RestoreDialog
from ui.table_tab import TableTab
from ui.task_tab import TaskTab
from ui.icons import connection_icon, database_icon, table_icon, icon_size
from ui.widgets import Card, ComfortTabBar
from ui.msgbox import info, warning, error as show_error, success, confirm
from ui import msgbox
from utils.config_manager import ConfigManager
from utils.logger import Logger
from utils.scheduler import TaskScheduler
from config import ensure_directories, get_resource_file

# 树节点类型
NODE_CONN = "conn"
NODE_SCHEMA = "schema"
NODE_OWNER = "owner"
NODE_TABLE = "table"

# 单库最多展示的表数量（防止超大库卡顿）
MAX_TABLE_ITEMS = 10000


class MainWindow(QMainWindow):
    """主窗口

    以连接树为中心组织连接、库表浏览, 右侧标签页承载表数据查看与导出。
    """

    def __init__(self):
        super().__init__()
        self.config_manager = ConfigManager()
        self.runner = TaskRunner(self)
        # {conn_id: BaseClient}
        self.clients = {}
        # {conn_id: 连接信息}
        self.connections = {}
        # {(conn_id, schema, table): TableTab}
        self.open_tabs = {}
        # 工具页（按需创建）
        self.task_tab = None
        # 标志: 首次显示时按屏幕可用区域校正窗口尺寸, 只做一次
        self._screen_fitted = False
        # 查询标签页序号
        self._query_seq = 0

        self.logger = Logger()
        self.scheduler = TaskScheduler()
        # 定时任务的后台执行逻辑不依赖界面
        self.scheduler.set_callback(execute_backup_task)

        ensure_directories()
        self.init_ui()
        self.load_connections()

        # 启动调度器并恢复已保存的定时任务
        self.scheduler.start()
        restored = self.scheduler.load_tasks()
        if restored:
            self.log(f"已加载 {restored} 个启用的定时任务", "info")

    # ==================== 界面初始化 ====================
    def init_ui(self):
        """初始化主窗口界面"""
        self.setWindowTitle("Database Helper - 数据库工具")
        self.resize(1080, 700)
        self.setMinimumSize(900, 560)

        icon_path = get_resource_file("icon.png")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 6, 8, 6)
        root.setSpacing(6)

        root.addWidget(self.create_toolbar())

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        # 左侧: 连接树
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(4)

        tree_title = QLabel("连接")
        tree_title.setStyleSheet("font-weight: bold; padding-left: 2px;")
        left_layout.addWidget(tree_title)

        # 树内搜索: 按连接名/库名/表名过滤
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索连接 / 库 / 表...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self.filter_tree)
        left_layout.addWidget(self.search_edit)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(1)
        self.tree.setIconSize(icon_size())
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.show_tree_menu)
        # 关闭 Qt 默认的双击展开: 双击折叠节点时 Qt 只展开而不发 itemDoubleClicked,
        # 统一交给 on_tree_double_click 处理, 才能实现"双击打开/再次双击关闭"
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.itemDoubleClicked.connect(self.on_tree_double_click)
        self.tree.itemExpanded.connect(self.on_tree_expanded)
        self.tree.itemCollapsed.connect(self.on_tree_collapsed)
        left_layout.addWidget(self.tree, 1)

        splitter.addWidget(left)

        # 右侧: 多标签工作区
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(4)

        self.tabs = QTabWidget()
        # 使用加宽标签栏: 为加粗标签文字两侧留出缓冲, 避免首尾字符边缘被裁切
        self.tabs.setTabBar(ComfortTabBar())
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        # 关闭 documentMode, 否则内容区的 QSS 边框不生效
        self.tabs.setDocumentMode(False)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        right_layout.addWidget(self.tabs, 1)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        # 左栏略宽, 保证「未连接」等状态后缀与库名可完整显示
        splitter.setSizes([300, 780])

        root.addWidget(splitter, 1)

        # 底部消息面板
        root.addWidget(self.create_message_panel())

        # 状态栏
        self.status_bar = self.statusBar()
        self.status_bar.showMessage("就绪")

        self.show_welcome_tab()

    def showEvent(self, event):
        """首次显示时按屏幕可用区域校正窗口尺寸

        默认 1080x700 在可用高度不足的屏幕上(小分辨率或高缩放)会把
        底部状态栏挤出屏幕, 这里只收缩窗口尺寸, 不改变布局与任何功能;
        校正只做一次, 之后用户手动调整的尺寸不会被覆盖。

        作者: user-lwl
        时间: 2026-12-12 14:45
        """
        super().showEvent(event)
        if self._screen_fitted:
            return
        self._screen_fitted = True
        self._fit_window_to_screen()

    def _fit_window_to_screen(self):
        """把窗口尺寸收进当前屏幕的可用区域（只收缩, 不放大）

        按实际窗口边框换算可用尺寸: 客户区 + 标题栏/边框才是窗口总大小,
        只按客户区限制仍会有一部分被屏幕边缘裁掉。
        """
        screen = None
        try:
            screen = QApplication.screenAt(self.frameGeometry().center())
        except Exception:
            screen = None
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen is None:
            return

        available = screen.availableGeometry()
        frame = self.frameGeometry()
        extra_width = max(0, frame.width() - self.width())
        extra_height = max(0, frame.height() - self.height())
        # 部分平台在 showEvent 阶段还拿不到边框尺寸, 按常见标题栏预留
        if extra_width <= 0:
            extra_width = 16
        if extra_height <= 0:
            extra_height = 40

        max_width = max(self.minimumWidth(), available.width() - extra_width)
        max_height = max(self.minimumHeight(), available.height() - extra_height)
        width = min(self.width(), max_width)
        height = min(self.height(), max_height)
        if width != self.width() or height != self.height():
            self.resize(width, height)

        # 收缩后窗口若仍超出可用区域(例如原来被放到屏幕偏下), 挪回可见范围
        x = min(max(self.x(), available.left()),
                max(available.left(), available.right() - (width + extra_width) + 1))
        y = min(max(self.y(), available.top()),
                max(available.top(), available.bottom() - (height + extra_height) + 1))
        if x != self.x() or y != self.y():
            self.move(x, y)

    def create_toolbar(self):
        """创建工具栏（新建连接 / 刷新 / 备份 / 还原 / 导出）

        返回:
            QWidget: 工具栏容器
        """
        bar = QWidget()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(6)

        self.btn_new = QPushButton("新建连接")
        self.btn_new.setObjectName("primaryBtn")
        self.btn_new.clicked.connect(self.new_connection)
        layout.addWidget(self.btn_new)

        # 新建查询紧跟新建连接, 同为高频入口, 使用主色按钮
        self.btn_query = QPushButton("新建查询")
        self.btn_query.setObjectName("primaryBtn")
        self.btn_query.clicked.connect(self.new_query)
        layout.addWidget(self.btn_query)

        # 新建数据库/用户: 按连接类型自动分流（Oracle 建用户, 其它建库）
        self.btn_user = QPushButton("新建数据库/用户")
        self.btn_user.setObjectName("primaryBtn")
        self.btn_user.setToolTip(
            "MySQL / SQL Server 新建数据库；Oracle 的 Schema 与用户绑定, 新建用户即建库")
        self.btn_user.clicked.connect(lambda: self.new_database_or_user())
        layout.addWidget(self.btn_user)

        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.clicked.connect(self.refresh_tree)
        layout.addWidget(self.btn_refresh)

        sep = QLabel("|")
        sep.setStyleSheet("color: #d8dee9;")
        layout.addWidget(sep)

        self.btn_backup = QPushButton("备份")
        # 用 lambda 包一层: clicked 会带 checked 参数, 直接连方法会把 False 当成 conn_id
        self.btn_backup.clicked.connect(lambda: self.open_backup_dialog())
        layout.addWidget(self.btn_backup)

        self.btn_restore = QPushButton("还原")
        self.btn_restore.clicked.connect(lambda: self.open_restore_dialog())
        layout.addWidget(self.btn_restore)

        # SQL 文件从备份/还原中独立出来: 运行与转储各一个入口, 避免和 .dmp/.bak 混淆
        self.btn_run_sql = QPushButton("运行 SQL 文件")
        self.btn_run_sql.clicked.connect(
            lambda: self.open_restore_dialog(force_method='sql'))
        layout.addWidget(self.btn_run_sql)

        self.btn_dump_sql = QPushButton("转储 SQL 文件")
        self.btn_dump_sql.clicked.connect(
            lambda: self.open_backup_dialog(force_method='sql'))
        layout.addWidget(self.btn_dump_sql)

        self.btn_export = QPushButton("导出表")
        self.btn_export.clicked.connect(self.export_selected_table)
        layout.addWidget(self.btn_export)

        self.btn_import = QPushButton("导入表")
        self.btn_import.clicked.connect(self.import_dbf)
        layout.addWidget(self.btn_import)

        sep2 = QLabel("|")
        sep2.setStyleSheet("color: #d8dee9;")
        layout.addWidget(sep2)

        self.btn_task = QPushButton("定时任务")
        self.btn_task.clicked.connect(self.open_task_tab)
        layout.addWidget(self.btn_task)

        layout.addStretch()

        # 消息面板显示/隐藏（原菜单"视图"的去重替代）
        self.btn_message = QPushButton("隐藏消息")
        self.btn_message.setObjectName("flatBtn")
        self.btn_message.clicked.connect(self.toggle_message_panel)
        layout.addWidget(self.btn_message)

        self.btn_about = QPushButton("关于")
        self.btn_about.setObjectName("flatBtn")
        self.btn_about.clicked.connect(self.show_about)
        layout.addWidget(self.btn_about)

        return bar

    def create_message_panel(self):
        """创建底部消息面板

        返回:
            QWidget: 消息面板容器
        """
        self.message_panel = QWidget()
        layout = QVBoxLayout(self.message_panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        head = QWidget()
        head_layout = QHBoxLayout(head)
        head_layout.setContentsMargins(0, 0, 0, 0)
        head_layout.setSpacing(6)
        title = QLabel("消息")
        title.setStyleSheet("font-weight: bold; color: #4b5563;")
        head_layout.addWidget(title)
        head_layout.addStretch()
        clear_btn = QPushButton("清空")
        clear_btn.setObjectName("flatBtn")
        clear_btn.clicked.connect(lambda: self.message_text.clear())
        head_layout.addWidget(clear_btn)
        layout.addWidget(head)

        self.message_text = QPlainTextEdit()
        self.message_text.setReadOnly(True)
        self.message_text.setProperty("logArea", True)
        self.message_text.setFixedHeight(76)
        layout.addWidget(self.message_text)

        return self.message_panel

    def toggle_message_panel(self, checked=None):
        """显示/隐藏底部消息面板

        参数:
            checked: 触发按钮传入的参数（以面板实际可见性为准）
        """
        visible = not self.message_panel.isVisible()
        self.message_panel.setVisible(visible)
        self.btn_message.setText("隐藏消息" if visible else "显示消息")

    # ==================== 连接树 ====================
    def load_connections(self):
        """从配置加载连接列表到树中"""
        self.tree.clear()
        connections = self.config_manager.get_connections()

        if not connections:
            self.log("暂无保存的连接，点击左上角『新建连接』开始。", "info")

        for conn in connections:
            conn_id = conn['id']
            self.connections[conn_id] = conn
            connected = conn_id in self.clients
            item = QTreeWidgetItem([self.build_conn_label(conn, connected)])
            item.setData(0, Qt.UserRole, {'kind': NODE_CONN, 'conn_id': conn_id})
            # 连接节点用数据库品牌图标, 未连接时置灰
            item.setIcon(0, connection_icon(conn.get('db_type'), connected))
            item.setForeground(0, QBrush(QColor("#1f2937" if connected else "#6b7280")))
            tip = self.build_conn_tooltip(conn, connected)
            item.setToolTip(0, tip)

            if connected:
                # 已连接的连接直接重新加载库/Schema 列表
                self.tree.addTopLevelItem(item)
                self.load_schemas(conn_id, item)
            else:
                # 未连接: 隐藏展开箭头, 只有双击才会建立连接（避免单击展开就弹提示）
                item.setChildIndicatorPolicy(QTreeWidgetItem.DontShowIndicator)
                self.tree.addTopLevelItem(item)

    @staticmethod
    def build_conn_label(conn, connected):
        """生成连接节点显示文本（状态由图标与文字后缀表达, 不再用圆点）

        参数:
            conn: 连接信息
            connected: 是否已连接

        返回:
            str: 显示文本
        """
        db_type = conn.get('db_type') or DB_ORACLE
        label = DB_TYPE_LABELS.get(db_type, db_type)
        name = conn.get('name') or f"{conn.get('username', '')}@{conn.get('host', '')}"
        return f"{name}  [{label}]" if connected else f"{name}  [{label}]（未连接）"

    @staticmethod
    def build_conn_tooltip(conn, connected=True):
        """生成连接节点提示信息

        参数:
            conn: 连接信息
            connected: 当前是否已连接

        返回:
            str: 提示文本
        """
        db_type = conn.get('db_type') or DB_ORACLE
        host = conn.get('host', '')
        port = conn.get('port', '')
        user = conn.get('username', '') or "Windows 认证"
        target = conn.get('sid') or conn.get('database') or ""
        status = "已连接" if connected else "未连接（双击连接）"
        return (f"类型: {DB_TYPE_LABELS.get(db_type, db_type)}\n"
                f"地址: {host}:{port}\n"
                f"用户: {user}\n"
                f"库/SID: {target}\n"
                f"状态: {status}")

    def on_tree_expanded(self, item):
        """树节点展开: 懒加载子节点并把库图标点亮为绿色

        未连接的节点只静默收起并显示提示, 不弹窗:
        单击展开箭头不应弹出"未连接"对话框, 建立连接统一走双击。

        参数:
            item: 展开的节点
        """
        data = item.data(0, Qt.UserRole) or {}
        kind = data.get('kind')

        # 库节点一旦展开即视为"已打开"（表可能已加载过, 不再重复请求）
        if kind in (NODE_SCHEMA, NODE_OWNER) and data.get('conn_id') in self.clients:
            self.mark_schema_opened(item, True)

        # 占位子节点处理
        if item.childCount() == 1 and self.is_placeholder(item.child(0)):
            item.removeChild(item.child(0))
            if kind == NODE_CONN:
                conn_id = data['conn_id']
                if conn_id in self.clients:
                    self.load_schemas(conn_id, item)
                else:
                    self.set_placeholder(item, "（未连接, 双击连接）")
                    item.setExpanded(False)
            elif kind in (NODE_SCHEMA, NODE_OWNER):
                conn_id = data['conn_id']
                if conn_id not in self.clients:
                    # 连接已断开: 静默收起, 不打断用户操作
                    self.set_placeholder(item, "（未连接, 双击连接）")
                    item.setExpanded(False)
                    self.mark_schema_opened(item, False)
                    return
                self.load_tables(conn_id, data['schema'], item, data.get('owner'))

    def on_tree_collapsed(self, item):
        """树节点折叠: 库节点恢复为未打开（灰色）图标

        参数:
            item: 折叠的节点
        """
        data = item.data(0, Qt.UserRole) or {}
        if data.get('kind') in (NODE_SCHEMA, NODE_OWNER):
            self.mark_schema_opened(item, False)

    def mark_schema_opened(self, item, opened):
        """切换库节点的打开/关闭图标

        参数:
            item: 库节点或 SQL Server 的 dbo 节点
            opened: 是否已打开（展开并加载表）
        """
        data = item.data(0, Qt.UserRole) or {}
        if data.get('kind') == NODE_OWNER:
            parent = item.parent()
            if parent is None:
                return
            item = parent
            data = item.data(0, Qt.UserRole) or {}
        if data.get('kind') == NODE_SCHEMA:
            item.setIcon(0, database_icon(opened))

    @staticmethod
    def is_placeholder(item):
        """判断节点是否为占位提示节点

        参数:
            item: 树节点

        返回:
            bool: 占位节点返回 True
        """
        text = item.text(0)
        return text.startswith("加载中") or text.startswith("正在加载") \
            or text.startswith("（") or text.startswith("...")

    def set_placeholder(self, item, text="加载中...", color="#9ca3af"):
        """把节点内容替换为一条占位提示

        参数:
            item: 树节点
            text: 提示文本
            color: 文本颜色
        """
        item.takeChildren()
        child = QTreeWidgetItem([text])
        child.setForeground(0, QBrush(QColor(color)))
        child.setFlags(Qt.ItemIsEnabled)
        item.addChild(child)

    def on_tree_double_click(self, item, column):
        """树节点双击: 连接 / 打开-关闭库 / 打开表

        库节点按常见数据库工具的交互处理: 双击展开并加载表（图标转绿）,
        再次双击收起（图标转灰）。连接节点同样可双击展开/收起。

        参数:
            item: 节点
            column: 列号
        """
        data = item.data(0, Qt.UserRole) or {}
        kind = data.get('kind')

        if kind == NODE_CONN:
            conn_id = data['conn_id']
            if conn_id in self.clients:
                # 已连接: 展开/收起库列表
                item.setExpanded(not item.isExpanded())
            else:
                self.connect_connection(conn_id, item)
        elif kind in (NODE_SCHEMA, NODE_OWNER):
            conn_id = data.get('conn_id')
            if conn_id not in self.clients:
                # 连接已断开: 询问是否立即连接, 而不是让用户再双击一次
                if confirm(self, "未连接", "该连接尚未建立，是否立即连接？"):
                    self.connect_connection(conn_id, self.find_conn_item(conn_id))
                return
            # 已打开则收起（图标转灰）, 未打开则展开并加载表（图标转绿）
            item.setExpanded(not item.isExpanded())
        elif kind == NODE_TABLE:
            self.open_table(data['conn_id'], data['schema'], data['table'])

    def show_tree_menu(self, pos):
        """显示连接树右键菜单

        参数:
            pos: 鼠标位置
        """
        item = self.tree.itemAt(pos)
        if item is None:
            return

        data = item.data(0, Qt.UserRole) or {}
        kind = data.get('kind')
        menu = QMenu(self)

        if kind == NODE_CONN:
            conn_id = data['conn_id']
            connected = conn_id in self.clients
            if connected:
                menu.addAction("断开连接", lambda: self.disconnect_connection(conn_id))
                menu.addAction("刷新库列表", lambda: self.reload_schemas(conn_id, item))
                menu.addAction("新建数据库/用户...",
                               lambda: self.new_database_or_user(conn_id))
            else:
                menu.addAction("连接", lambda: self.connect_connection(conn_id, item))
            menu.addSeparator()
            menu.addAction("备份...", lambda: self.open_backup_dialog(conn_id=conn_id))
            menu.addAction("还原...", lambda: self.open_restore_dialog(conn_id=conn_id))
            menu.addSeparator()
            menu.addAction("编辑连接", lambda: self.edit_connection(conn_id))
            menu.addAction("删除连接", lambda: self.delete_connection(conn_id))

        elif kind in (NODE_SCHEMA, NODE_OWNER):
            conn_id = data['conn_id']
            schema = data['schema']
            menu.addAction("刷新表列表", lambda: self.load_tables(
                conn_id, schema, item, data.get('owner')))
            menu.addAction("新建表...", lambda: self.new_table(conn_id, schema))
            menu.addSeparator()
            menu.addAction("备份此库...", lambda: self.open_backup_dialog(conn_id=conn_id, schema=schema))
            menu.addAction("还原到此库...", lambda: self.open_restore_dialog(conn_id=conn_id, schema=schema))
            menu.addAction("运行 SQL 文件...", lambda: self.open_restore_dialog(
                conn_id=conn_id, schema=schema, force_method='sql'))
            menu.addAction("转储 SQL 文件...", lambda: self.open_backup_dialog(
                conn_id=conn_id, schema=schema, force_method='sql'))
            menu.addSeparator()
            # Oracle 的 Schema 即用户, 删除库等价于删除用户
            client = self.clients.get(conn_id)
            if client is not None and client.supports_create_user():
                menu.addAction("删除用户...", lambda: self.drop_user(conn_id, schema))
            else:
                menu.addAction("删除数据库...", lambda: self.drop_database(conn_id, schema))

        elif kind == NODE_TABLE:
            conn_id = data['conn_id']
            schema = data['schema']
            table = data['table']
            menu.addAction("打开表", lambda: self.open_table(conn_id, schema, table))
            menu.addAction("设计表...", lambda: self.design_table(conn_id, schema, table))
            menu.addAction("导出表...", lambda: self.export_table(conn_id, schema, table))
            menu.addSeparator()
            menu.addAction("备份此表...", lambda: self.open_backup_dialog(
                conn_id=conn_id, schema=schema, table=table))
            menu.addAction("转储 SQL 文件...", lambda: self.open_backup_dialog(
                conn_id=conn_id, schema=schema, table=table, force_method='sql'))
            menu.addAction("删除表...", lambda: self.drop_table(conn_id, schema, table))

        if menu.actions():
            menu.exec_(self.tree.viewport().mapToGlobal(pos))

    # ==================== 连接管理 ====================
    def new_connection(self):
        """打开新建连接对话框

        保存后只把连接放进树里, 不自动建立连接: 自动连接会立刻占用一个
        数据库会话, 用户维护多个连接时不希望每个新建项都被打开,
        需要哪个双击哪个节点连接即可（未连接节点显示"（未连接）"）。
        """
        dialog = ConnectionDialog(self)
        if dialog.exec_() == dialog.Accepted:
            conn_info = dialog.get_connection_info()
            saved = self.config_manager.save_connection(conn_info)
            self.connections[saved['id']] = saved
            self.log(f"已保存连接: {saved.get('name')}", "success")
            self.load_connections()
            self.log("连接已保存（未连接状态）, 双击节点即可连接", "info")

    def edit_connection(self, conn_id):
        """编辑已有连接

        参数:
            conn_id: 连接 ID
        """
        conn = self.connections.get(conn_id)
        if not conn:
            return
        dialog = ConnectionDialog(self, conn)
        if dialog.exec_() == dialog.Accepted:
            info_new = dialog.get_connection_info()
            # 编辑时若连接标识变化, 需移除旧配置
            saved = self.config_manager.save_connection(info_new)
            if saved['id'] != conn_id:
                self.config_manager.delete_connection(conn_id)
                self.disconnect_connection(conn_id, silent=True)
            self.connections.pop(conn_id, None)
            self.connections[saved['id']] = saved
            self.log(f"已更新连接: {saved.get('name')}", "success")
            self.load_connections()

    def delete_connection(self, conn_id):
        """删除连接（带确认）

        参数:
            conn_id: 连接 ID
        """
        conn = self.connections.get(conn_id) or {}
        if not confirm(self, "删除连接", f"确定删除连接『{conn.get('name') or conn_id}』吗？"):
            return
        self.disconnect_connection(conn_id, silent=True)
        self.config_manager.delete_connection(conn_id)
        self.connections.pop(conn_id, None)
        self.load_connections()
        self.log("连接已删除", "info")

    def connect_connection(self, conn_id, item=None, on_connected=None):
        """连接指定数据库（后台线程）

        参数:
            conn_id: 连接 ID
            item: 对应的树节点（可选）
            on_connected: 连接成功后的回调（可选, 用于备份/还原等操作的续接）
        """
        conn = self.connections.get(conn_id)
        if not conn:
            return
        # 已连接则无需重复连接, 但要立即执行后续操作,
        # 否则调用方会一直等待一个不会到来的连接回调
        if conn_id in self.clients:
            if on_connected is not None:
                try:
                    on_connected()
                except Exception as e:
                    self.log(f"连接后续操作失败: {e}", "error")
            return

        self.set_conn_item_state(conn_id, "connecting")
        self.status_bar.showMessage(f"正在连接 {conn.get('host')}...")
        self.log(f"正在连接: {conn.get('name')} ({conn.get('host')})", "info")

        def _work(progress_cb, message_cb):
            client = create_client(conn)
            ok, msg = client.connect()
            if not ok:
                client.close()
                return None, msg
            return client, msg

        def _done(result, error):
            if error:
                self.set_conn_item_state(conn_id, "disconnected")
                self.log(f"连接失败: {error}", "error")
                show_error(self, "连接失败", error)
                return

            client, msg = result
            if client is None:
                # Oracle 登录密码过期（ORA-28001）: 允许直接设置新密码并重连,
                # 而不是只弹错误让用户无法登录
                if (is_password_expired_error(msg)
                        and (conn.get('db_type') or '').lower() == DB_ORACLE):
                    self._prompt_expired_password(conn_id, conn, item, on_connected)
                    return
                self.set_conn_item_state(conn_id, "disconnected")
                self.log(f"连接失败: {msg}", "error")
                show_error(self, "连接失败", msg)
                return

            self._finish_connect(conn_id, client, msg, item, on_connected)

        self.runner.run(_work, on_done=_done, name=f"connect-{conn_id}")

    def _finish_connect(self, conn_id, client, msg, item=None, on_connected=None):
        """连接成功后的统一收尾：登记客户端、更新树状态并加载库列表

        参数:
            conn_id: 连接 ID
            client: 已连接的客户端
            msg: 连接成功提示
            item: 树节点（可选）
            on_connected: 连接成功后的回调（可选）

        作者: user-lwl
        时间: 2026-12-24 10:55
        """
        self.clients[conn_id] = client
        self.set_conn_item_state(conn_id, "connected")
        self.status_bar.showMessage("已连接")
        self.log(msg, "success")
        # 加载库列表
        tree_item = item or self.find_conn_item(conn_id)
        if tree_item is not None:
            self.load_schemas(conn_id, tree_item)
        # 连接成功后继续之前的操作（例如备份对话框）
        if on_connected is not None:
            try:
                on_connected()
            except Exception as e:
                self.log(f"连接后续操作失败: {e}", "error")

    def _prompt_expired_password(self, conn_id, conn, item=None, on_connected=None):
        """登录密码已过期时引导修改密码并重新连接

        弹出修改密码对话框, 用户确认后携带 newpassword 重新建立连接,
        成功后把新密码写回内存连接与配置文件, 保证后续查询/备份/还原可用。

        参数:
            conn_id: 连接 ID
            conn: 连接配置（密码为已过期的旧密码）
            item: 树节点（可选）
            on_connected: 连接成功后的回调（可选）

        作者: user-lwl
        时间: 2026-12-24 10:55
        """
        dialog = PasswordExpiredDialog(self, conn.get('username', ''),
                                       conn.get('host', ''))
        if dialog.exec_() != dialog.Accepted:
            self.set_conn_item_state(conn_id, "disconnected")
            self.status_bar.showMessage("未连接")
            self.log(f"已取消连接：登录密码已过期（{conn.get('username')}@{conn.get('host')}）",
                     "info")
            return

        new_password = dialog.new_password
        self.status_bar.showMessage("正在修改密码并连接...")
        self.log(f"登录密码已过期，正在修改 {conn.get('username')} 的密码并重新连接...",
                 "info")
        retry_conn = dict(conn)

        def _work(progress_cb, message_cb):
            client = create_client(retry_conn)
            ok, msg = client.connect(new_password=new_password)
            if not ok:
                client.close()
                return None, msg
            return client, msg

        def _done(result, error):
            if error:
                self.set_conn_item_state(conn_id, "disconnected")
                self.log(f"修改密码后连接失败: {error}", "error")
                show_error(self, "连接失败", error)
                return

            client, msg = result
            if client is None:
                # 仍提示密码过期时允许再次修改密码重试
                if (is_password_expired_error(msg)
                        and (conn.get('db_type') or '').lower() == DB_ORACLE):
                    self._prompt_expired_password(conn_id, conn, item, on_connected)
                    return
                self.set_conn_item_state(conn_id, "disconnected")
                self.log(f"修改密码后连接失败: {msg}", "error")
                show_error(self, "修改密码失败", msg)
                return

            # 连接成功: 新密码写回内存连接与配置文件（加密存储）
            updated = dict(self.connections.get(conn_id) or conn)
            updated['password'] = new_password
            try:
                saved = self.config_manager.save_connection(updated)
                self.connections[conn_id] = saved
            except Exception as e:
                self.connections[conn_id] = updated
                self.log(f"保存新密码失败: {e}", "error")
            client.conn_info = dict(self.connections.get(conn_id) or updated)
            self.log("登录密码已修改并保存", "success")
            self._finish_connect(conn_id, client, msg, item, on_connected)

        self.runner.run(_work, on_done=_done, name=f"connect-password-{conn_id}")

    def disconnect_connection(self, conn_id, silent=False):
        """断开连接并清理标签页

        参数:
            conn_id: 连接 ID
            silent: 是否静默（不记录成功日志）
        """
        client = self.clients.pop(conn_id, None)
        if client:
            try:
                client.close()
            except Exception:
                pass

        # 关闭该连接的所有表标签页
        for key in list(self.open_tabs.keys()):
            if key[0] == conn_id:
                tab = self.open_tabs.pop(key)
                index = self.tabs.indexOf(tab)
                if index >= 0:
                    self.tabs.removeTab(index)

        # 清空该连接下的库/表节点, 并隐藏展开箭头, 避免断开后仍能展开出旧数据
        item = self.find_conn_item(conn_id)
        if item is not None:
            item.takeChildren()
            item.setExpanded(False)
            item.setChildIndicatorPolicy(QTreeWidgetItem.DontShowIndicator)

        self.set_conn_item_state(conn_id, "disconnected")
        if not silent:
            self.log("已断开连接", "info")
            self.status_bar.showMessage("已断开连接")

    def set_conn_item_state(self, conn_id, state):
        """更新连接节点显示状态

        参数:
            conn_id: 连接 ID
            state: connecting / connected / disconnected
        """
        item = self.find_conn_item(conn_id)
        conn = self.connections.get(conn_id)
        if item is None or conn is None:
            return

        db_type = conn.get('db_type')
        if state == "connecting":
            text = self.build_conn_label(conn, True) + "  连接中..."
            item.setForeground(0, QBrush(QColor("#d97706")))
            item.setIcon(0, connection_icon(db_type, False))
            item.setChildIndicatorPolicy(QTreeWidgetItem.DontShowIndicator)
        elif state == "connected":
            text = self.build_conn_label(conn, True)
            item.setForeground(0, QBrush(QColor("#1f2937")))
            item.setIcon(0, connection_icon(db_type, True))
            item.setChildIndicatorPolicy(QTreeWidgetItem.DontShowIndicatorWhenChildless)
        else:
            text = self.build_conn_label(conn, False)
            item.setForeground(0, QBrush(QColor("#6b7280")))
            item.setIcon(0, connection_icon(db_type, False))
            item.setChildIndicatorPolicy(QTreeWidgetItem.DontShowIndicator)

        item.setText(0, text)

    def find_conn_item(self, conn_id):
        """按连接 ID 查找树节点

        参数:
            conn_id: 连接 ID

        返回:
            QTreeWidgetItem: 节点（未找到返回 None）
        """
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            data = item.data(0, Qt.UserRole) or {}
            if data.get('conn_id') == conn_id:
                return item
        return None

    # ==================== 库表加载 ====================
    def load_schemas(self, conn_id, conn_item):
        """加载库/Schema 列表（后台）

        参数:
            conn_id: 连接 ID
            conn_item: 连接树节点
        """
        client = self.clients.get(conn_id)
        if client is None:
            return

        # 加载期间先给出提示, 避免节点看起来是空的
        loading_item = self.find_conn_item(conn_id)
        if loading_item is not None:
            self.set_placeholder(loading_item, "正在加载库列表...", "#d97706")

        def _work(progress_cb, message_cb):
            return client.list_schemas()

        def _done(result, error):
            if error:
                self.log(f"读取库列表失败: {error}", "error")
                return

            # 树可能已被刷新, 重新定位节点, 避免操作已销毁的 C++ 对象
            target = self.find_conn_item(conn_id)
            if target is None:
                return

            target.takeChildren()
            if not result:
                self.set_placeholder(target, "（无库/Schema）")
                return

            for schema in result:
                # 库节点使用数据库（圆柱）图标: 未展开为灰色, 展开后变绿色
                schema_item = QTreeWidgetItem([self.build_schema_label(schema, True)])
                schema_item.setIcon(0, database_icon(False))
                schema_item.setData(0, Qt.UserRole,
                                    {'kind': NODE_SCHEMA, 'conn_id': conn_id, 'schema': schema})
                # 各类型数据库统一为「库 → 表」两级, 双击库即展开表列表
                schema_item.setToolTip(0, f"{schema}（双击展开/收起表列表）")
                schema_item.addChild(QTreeWidgetItem(["加载中..."]))
                target.addChild(schema_item)
            target.setExpanded(True)
            self.log(f"已加载 {len(result)} 个库/Schema", "success")
            self.status_bar.showMessage(f"已连接，共 {len(result)} 个库/Schema")

        self.runner.run(_work, on_done=_done, name=f"schemas-{conn_id}")

    def reload_schemas(self, conn_id, conn_item):
        """刷新库列表

        参数:
            conn_id: 连接 ID
            conn_item: 连接节点
        """
        self.load_schemas(conn_id, conn_item)

    def load_tables(self, conn_id, schema, schema_item, owner=None):
        """加载表列表（后台）

        参数:
            conn_id: 连接 ID
            schema: 库名/Schema 名
            schema_item: 目标树节点（库节点或 SQL Server 的 dbo 节点）
            owner: 所有者（SQL Server 为 dbo）, 其它库为 None
        """
        client = self.clients.get(conn_id)
        if client is None:
            return

        if schema_item is not None:
            self.set_placeholder(schema_item, "正在加载表...", "#d97706")

        def _work(progress_cb, message_cb):
            return client.list_tables(schema)

        def _done(result, error):
            if error:
                self.log(f"读取表列表失败: {error}", "error")
                target = self.find_node(conn_id, schema, owner)
                if target is not None:
                    self.set_placeholder(target, "（读取失败）", "#dc2626")
                return

            # 树可能已被刷新, 重新定位节点, 避免操作已销毁的 C++ 对象
            target = self.find_node(conn_id, schema, owner)
            if target is None:
                return

            if not result:
                self.set_placeholder(target, "（无表）")
                self.log(f"{schema}: 没有表", "info")
                return

            target.takeChildren()
            total = len(result)
            for table in result[:MAX_TABLE_ITEMS]:
                table_item = QTreeWidgetItem([table])
                table_item.setIcon(0, table_icon())
                table_item.setData(0, Qt.UserRole, {
                    'kind': NODE_TABLE, 'conn_id': conn_id,
                    'schema': schema, 'table': table})
                table_item.setToolTip(0, f"{schema}.{table}")
                target.addChild(table_item)

            if total > MAX_TABLE_ITEMS:
                more = QTreeWidgetItem([f"... 另有 {total - MAX_TABLE_ITEMS} 张表未显示"])
                more.setForeground(0, QBrush(QColor("#9ca3af")))
                target.addChild(more)

            target.setExpanded(True)
            # 刷新表列表时节点本来就是展开的, 这里同步一下库的打开图标
            self.mark_schema_opened(target, True)
            self.log(f"{schema}: 已加载 {total} 张表", "success")

        self.runner.run(_work, on_done=_done, name=f"tables-{schema}")

    def find_node(self, conn_id, schema, owner=None):
        """按连接/库/所有者查找树节点

        参数:
            conn_id: 连接 ID
            schema: 库名/Schema 名
            owner: 所有者节点名（SQL Server 的 dbo）, None 表示库节点本身

        返回:
            QTreeWidgetItem: 节点（未找到返回 None）
        """
        conn_item = self.find_conn_item(conn_id)
        if conn_item is None:
            return None

        for i in range(conn_item.childCount()):
            child = conn_item.child(i)
            data = child.data(0, Qt.UserRole) or {}
            if data.get('kind') != NODE_SCHEMA or data.get('schema') != schema:
                continue
            if owner is None:
                return child
            for j in range(child.childCount()):
                owner_item = child.child(j)
                owner_data = owner_item.data(0, Qt.UserRole) or {}
                if owner_data.get('kind') == NODE_OWNER and owner_data.get('owner') == owner:
                    return owner_item
        return None

    def find_schema_item(self, conn_id, schema):
        """按连接 ID 与库名查找 Schema 节点

        参数:
            conn_id: 连接 ID
            schema: 库名/Schema 名

        返回:
            QTreeWidgetItem: 节点（未找到返回 None）
        """
        return self.find_node(conn_id, schema)

    @staticmethod
    def build_schema_label(schema, connected):
        """生成库节点显示文本（状态由数据库图标表达, 不再用圆点）

        参数:
            schema: 库名/Schema 名
            connected: 连接是否可用

        返回:
            str: 显示文本
        """
        return str(schema)

    def reload_tables(self, conn_id, schema, schema_item, owner=None):
        """刷新表列表

        参数:
            conn_id: 连接 ID
            schema: 库名/Schema 名
            schema_item: 目标节点
            owner: 所有者（SQL Server 的 dbo）
        """
        self.load_tables(conn_id, schema, schema_item, owner)

    # ==================== 库 / 表 新建与删除 ====================
    def new_database_or_user(self, conn_id=None):
        """按数据库类型新建数据库或用户

        MySQL / SQL Server 新建数据库（MySQL 可选字符集与排序规则）;
        Oracle 的 Schema 与用户绑定, 改为新建用户。

        参数:
            conn_id: 连接 ID, 为空时取左树当前选中

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        if conn_id is None:
            conn_id, _schema = self.resolve_conn_and_schema()
        if not conn_id:
            warning(self, "未选择连接", "请先在左侧选择一个已连接的数据库连接。")
            return

        client = self.require_client(conn_id)
        if client is None:
            return

        if client.supports_database_ddl():
            self.new_database(conn_id)
        elif client.supports_create_user():
            self.new_user(conn_id)
        else:
            warning(self, "不支持新建",
                    "当前数据库不支持在界面中新建数据库或用户，"
                    "请使用 SQL 窗口创建。")

    def new_database(self, conn_id):
        """在已连接的数据库上新建数据库（MySQL / SQL Server）

        参数:
            conn_id: 连接 ID

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        client = self.require_client(conn_id)
        if client is None:
            return
        if not client.supports_database_ddl():
            # Oracle 的 Schema 与用户绑定, 兜底转到新建用户
            self.new_user(conn_id)
            return

        from ui.create_database_dialog import CreateDatabaseDialog
        dialog = CreateDatabaseDialog(client, self.connections.get(conn_id), self)
        if dialog.exec_() != dialog.Accepted:
            return

        self.log(f"已创建数据库: {dialog.created_database}", "success")
        self.load_schemas(conn_id, self.find_conn_item(conn_id))

    def new_user(self, conn_id=None):
        """新建数据库用户（仅 Oracle）

        Oracle 的 Schema 与用户绑定, 新建的用户可直接作为 Schema 浏览;
        MySQL / SQL Server 的用户权限模型不同, 只给出提示, 不提供图形化入口。

        参数:
            conn_id: 连接 ID, 为空时取左树当前选中

        作者: user-lwl
        时间: 2026-11-24 18:45
        """
        if conn_id is None:
            conn_id, _schema = self.resolve_conn_and_schema()
        if not conn_id:
            warning(self, "未选择连接", "请先在左侧选择一个已连接的 Oracle 连接。")
            return

        client = self.require_client(conn_id)
        if client is None:
            return

        if not client.supports_create_user():
            warning(self, "不支持新建用户",
                    "当前数据库不支持在界面中新建用户。\n"
                    "该功能仅用于 Oracle（Schema 与数据库用户绑定）；\n"
                    "MySQL / SQL Server 请使用各自的用户管理工具或 SQL 语句创建。")
            return

        from ui.create_user_dialog import CreateUserDialog
        dialog = CreateUserDialog(client, self.connections.get(conn_id), self)
        if dialog.exec_() != dialog.Accepted:
            return

        self.log(f"已创建用户: {dialog.created_user}", "success")
        self.load_schemas(conn_id, self.find_conn_item(conn_id))

    def drop_user(self, conn_id, schema):
        """删除 Oracle 用户（连同该用户下的所有对象）

        删除前要求手工输入用户名确认, 避免误点导致数据整体丢失。

        参数:
            conn_id: 连接 ID
            schema: 用户名（即 Schema）

        作者: user-lwl
        时间: 2026-11-24 23:10
        """
        client = self.require_client(conn_id)
        if client is None:
            return
        if not client.supports_create_user():
            warning(self, "不支持删除用户", "该功能仅用于 Oracle。")
            return

        text, ok = QInputDialog.getText(
            self, "删除用户",
            f"将执行: DROP USER \"{schema}\" CASCADE\n"
            f"该用户下的所有表、视图与数据都会一并删除，且无法恢复。\n\n"
            f"请输入用户名 {schema} 以确认：")
        if not ok:
            return
        if (text or '').strip().upper() != str(schema).upper():
            warning(self, "已取消", "输入的用户名与要删除的用户不一致，操作已取消。")
            return

        ok, message = client.drop_user(schema, cascade=True)
        if not ok:
            show_error(self, "删除用户失败", message)
            return

        self.log(f"已删除用户: {schema}", "success")
        success(self, "删除成功", f"用户 {schema} 及其对象已删除。")
        self.load_schemas(conn_id, self.find_conn_item(conn_id))

    def drop_database(self, conn_id, schema):
        """删除数据库（危险操作, 需二次确认）

        参数:
            conn_id: 连接 ID
            schema: 库名

        作者: user-lwl
        时间: 2026-11-23 18:45
        """
        client = self.require_client(conn_id)
        if client is None:
            return
        if not client.supports_database_ddl():
            warning(self, "不支持删除数据库",
                    "当前数据库不支持在界面中删除数据库。\n"
                    "Oracle 请使用 SQL 窗口执行 DROP USER ... CASCADE。")
            return

        if not confirm(self, "删除数据库",
                       f"确定删除数据库『{schema}』吗？\n"
                       f"该库中的所有表和数据都会被删除, 且无法恢复。"):
            return

        ok, message = client.drop_database(schema)
        if not ok:
            show_error(self, "删除数据库失败", message)
            return

        # 关闭属于该库的表标签, 避免残留页面继续访问已删除的对象
        for key in list(self.open_tabs.keys()):
            if key[0] == conn_id and key[1] == schema:
                tab = self.open_tabs.pop(key)
                index = self.tabs.indexOf(tab)
                if index >= 0:
                    self.tabs.removeTab(index)
                    tab.deleteLater()

        self.log(f"已删除数据库: {schema}", "success")
        self.load_schemas(conn_id, self.find_conn_item(conn_id))

    def new_table(self, conn_id, schema):
        """在指定库中新建表

        参数:
            conn_id: 连接 ID
            schema: 库名/Schema

        作者: user-lwl
        时间: 2026-11-23 18:45
        """
        client = self.require_client(conn_id)
        if client is None:
            return

        from ui.table_structure_dialog import TableStructureDialog
        dialog = TableStructureDialog(client, schema, None, self)
        if dialog.exec_() != dialog.Accepted:
            return

        self.log(f"已创建表: {schema}.{dialog.table}", "success")
        item = self.find_schema_item(conn_id, schema)
        if item is not None:
            self.load_tables(conn_id, schema, item)

    def drop_table(self, conn_id, schema, table):
        """删除表（带确认）

        参数:
            conn_id: 连接 ID
            schema: 库名/Schema
            table: 表名

        作者: user-lwl
        时间: 2026-11-23 18:45
        """
        client = self.require_client(conn_id)
        if client is None:
            return

        if not confirm(self, "删除表",
                       f"确定删除表『{schema}.{table}』吗？\n表结构和全部数据都会被删除, 且无法恢复。"):
            return

        ok, message = client.drop_table(schema, table)
        if not ok:
            show_error(self, "删除表失败", message)
            return

        # 关掉已打开的数据页
        key = (conn_id, schema, table)
        tab = self.open_tabs.pop(key, None)
        if tab is not None:
            index = self.tabs.indexOf(tab)
            if index >= 0:
                self.tabs.removeTab(index)
                tab.deleteLater()

        self.log(f"已删除表: {schema}.{table}", "success")
        item = self.find_schema_item(conn_id, schema)
        if item is not None:
            self.load_tables(conn_id, schema, item)

    def refresh_tree(self):
        """刷新树：重新加载连接列表"""
        self.load_connections()
        self.log("连接树已刷新", "info")

    def filter_tree(self, text):
        """按关键字过滤连接树

        只匹配已经加载到树中的节点; 命中的父节点会自动展开。

        参数:
            text: 搜索关键字（空串表示显示全部）
        """
        keyword = (text or "").strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            self._filter_item(self.tree.topLevelItem(i), keyword)

    def _filter_item(self, item, keyword):
        """递归过滤单个节点

        参数:
            item: 树节点
            keyword: 小写关键字

        返回:
            bool: 该节点或其子节点是否命中
        """
        matched = (not keyword) or keyword in item.text(0).lower()

        child_matched = False
        for i in range(item.childCount()):
            if self._filter_item(item.child(i), keyword):
                child_matched = True

        visible = matched or child_matched
        item.setHidden(not visible)

        if keyword and child_matched:
            item.setExpanded(True)

        return visible

    # ==================== 表标签页 ====================
    def open_table(self, conn_id, schema, table):
        """打开表数据标签页

        参数:
            conn_id: 连接 ID
            schema: 库名/Schema
            table: 表名
        """
        key = (conn_id, schema, table)
        if key in self.open_tabs:
            self.tabs.setCurrentWidget(self.open_tabs[key])
            return

        client = self.clients.get(conn_id)
        if client is None:
            warning(self, "未连接", "该连接尚未建立，请先双击连接。")
            return

        try:
            tab = TableTab(client, schema, table, self.config_manager, self,
                           conn_info=self.connections.get(conn_id))
        except Exception as e:
            show_error(self, "打开失败", f"无法打开表 {schema}.{table}: {e}")
            return

        self.open_tabs[key] = tab
        index = self.tabs.addTab(tab, f"{table}")
        self.tabs.setTabToolTip(index, f"{schema}.{table}")
        self.tabs.setCurrentIndex(index)
        self.log(f"打开表: {schema}.{table}", "info")

    def design_table(self, conn_id, schema, table):
        """打开设计表对话框, 修改表结构

        参数:
            conn_id: 连接 ID
            schema: 库名/Schema
            table: 表名
        """
        client = self.clients.get(conn_id)
        if client is None:
            warning(self, "未连接", "该连接尚未建立，请先双击连接。")
            return

        from ui.table_structure_dialog import TableStructureDialog
        dialog = TableStructureDialog(client, schema, table, self)
        if dialog.exec_() != dialog.Accepted:
            return

        # 结构变化后刷新已打开的数据页与左侧表列表
        tab = self.open_tabs.get((conn_id, schema, table))
        if tab is not None:
            tab.reload()
        item = self.find_schema_item(conn_id, schema)
        if item is not None:
            self.load_tables(conn_id, schema, item)
        self.log(f"已修改表结构: {schema}.{table}", "success")

    def close_tab(self, index):
        """关闭标签页

        参数:
            index: 标签索引
        """
        widget = self.tabs.widget(index)
        if widget is None:
            return

        # 查询标签: 有未提交事务时先让用户选择提交/回滚/取消
        if hasattr(widget, 'close_check') and not widget.close_check():
            return
        if hasattr(widget, 'cleanup'):
            widget.cleanup()

        for key, tab in list(self.open_tabs.items()):
            if tab is widget:
                self.open_tabs.pop(key, None)
                break

        self.tabs.removeTab(index)
        widget.deleteLater()

        # 工具页被关闭后清除引用, 便于下次重新创建
        if widget is self.task_tab:
            self.task_tab = None

        # 关闭最后一个标签页后回到欢迎页（欢迎页本身关闭时不重复添加）
        if self.tabs.count() == 0 and widget is not getattr(self, '_welcome_tab', None):
            self.show_welcome_tab()

    def show_welcome_tab(self):
        """显示欢迎页（无标签页时）

        内容用卡片承载并居中, 与标签内容区边框留出间距,
        避免边框与标签栏拼接处互相覆盖导致的视觉割裂。
        卡片内只保留标题、支持范围与作者信息, 不放操作流程与功能入口。

        作者: user-lwl
        时间: 2026-11-26 21:50
        """
        welcome = QWidget()
        outer = QVBoxLayout(welcome)
        outer.setContentsMargins(16, 16, 16, 16)
        outer.setAlignment(Qt.AlignCenter)

        card = Card()
        card.setMaximumWidth(560)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(32, 28, 32, 28)
        card_layout.setSpacing(10)

        title = QLabel("Database Helper")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 22px; font-weight: bold; color: #1f2937;")
        card_layout.addWidget(title)

        subtitle = QLabel("数据库查看 · 备份还原 · 表数据导出")
        subtitle.setAlignment(Qt.AlignCenter)
        subtitle.setStyleSheet("color: #6b7280; font-size: 12px;")
        card_layout.addWidget(subtitle)

        tip = QLabel("支持 Oracle / MySQL / SQL Server")
        tip.setAlignment(Qt.AlignCenter)
        tip.setStyleSheet("color: #9ca3af; font-size: 11px;")
        card_layout.addWidget(tip)

        # 作者信息: 与「关于」对话框保持一致, 分多行避免撑宽卡片
        author = QLabel("作者: user-lwl\n主页: https://www.user-lwl.cn/\n"
                        "GitHub: https://github.com/user-lwl")
        author.setAlignment(Qt.AlignCenter)
        author.setStyleSheet("color: #9ca3af; font-size: 11px; padding-top: 6px;")
        card_layout.addWidget(author)

        outer.addWidget(card)

        self.tabs.addTab(welcome, "欢迎")
        self._welcome_tab = welcome

    # ==================== 备份/还原/导出 ====================
    def selected_context(self):
        """解析当前树选中项作为操作上下文

        返回:
            dict: {'kind','conn_id','schema','table'}（未选中返回 None）
        """
        try:
            item = self.tree.currentItem()
            if item is None:
                return None
            return item.data(0, Qt.UserRole)
        except RuntimeError:
            # 树刷新后旧节点可能已被销毁
            return None

    def resolve_conn_and_schema(self, conn_id=None, schema=None):
        """确定操作使用的连接与库

        参数:
            conn_id: 指定连接 ID
            schema: 指定库名

        返回:
            tuple: (conn_id, schema)（无法确定时返回 (None, None)）
        """
        ctx = self.selected_context() or {}

        if conn_id is None:
            conn_id = ctx.get('conn_id')
        if schema is None:
            schema = ctx.get('schema')

        if conn_id is None:
            # 退而使用第一个已连接的连接
            if self.clients:
                conn_id = next(iter(self.clients.keys()))
            else:
                return None, None

        return conn_id, schema

    def find_connected_conn(self, conn_id, schema=None):
        """查找真正可用的已连接连接

        树中保存的节点可能属于已断开的连接（例如连接被重建或用户切换过）,
        若直接提示"未连接", 用户会以为程序出错。这里在明确有其它已连接
        连接时回退, 保证"点了备份就能用"。

        参数:
            conn_id: 节点所属连接 ID
            schema: 目标库名（用于匹配同名库的连接）

        返回:
            str: 可用的连接 ID; 无法回退时返回原值

        作者: user-lwl
        时间: 2026-11-23 18:50
        """
        if conn_id in self.clients:
            return conn_id
        if not self.clients:
            return conn_id

        # 1) 指定了库时, 只认同名库的连接, 避免把 SQL Server 的备份误交给 MySQL 连接
        target = str(schema or '').strip().lower()
        if target:
            for cid in self.clients:
                conn = self.connections.get(cid) or {}
                names = {
                    str(conn.get('database') or '').strip().lower(),
                    str(conn.get('sid') or '').strip().lower(),
                    str(conn.get('service_name') or '').strip().lower(),
                }
                if target in names:
                    return cid
            return conn_id

        # 2) 未指定库, 且界面上只有一个已连接连接时直接用
        if len(self.clients) == 1:
            return next(iter(self.clients))

        return conn_id

    def require_client(self, conn_id):
        """确保连接已建立

        参数:
            conn_id: 连接 ID

        返回:
            BaseClient: 客户端（未连接时提示并返回 None）
        """
        client = self.clients.get(conn_id)
        if client is None:
            warning(self, "未连接", "该连接尚未建立，请先在左侧双击连接。")
            return None
        return client

    def open_backup_dialog(self, conn_id=None, schema=None, table=None, force_method=None):
        """打开备份对话框

        判定顺序: 右键传入 → 树当前选中 → 第一个已连接客户端,
        连接已断开时询问是否立即连接并自动续接, 避免误报"未选择库"。

        参数:
            conn_id: 连接 ID
            schema: 库名
            table: 表名
            force_method: 指定备份方式（'sql' 表示「转储 SQL 文件」入口）
        """
        # 防御: 若被信号以 checked=False 之类调用, 布尔值不能当作连接 ID
        if not isinstance(conn_id, str):
            conn_id = None
        if not isinstance(schema, str):
            schema = None
        if not isinstance(table, str):
            table = None

        ctx = self.selected_context() or {}
        if conn_id is None:
            conn_id = ctx.get('conn_id')
        if schema is None:
            schema = ctx.get('schema')
        if table is None and ctx.get('kind') == NODE_TABLE:
            table = ctx.get('table')

        # 未选中任何节点时, 回退到第一个已连接的连接
        if conn_id is None and self.clients:
            conn_id = next(iter(self.clients))

        if conn_id is None:
            warning(self, "未选择连接", "请先在左侧选择一个数据库连接。")
            return

        # 选中的节点属于已断开的连接时, 优先回退到真正连着的连接
        conn_id = self.find_connected_conn(conn_id, schema)

        if conn_id not in self.clients:
            # 用户点备份即表示要备份, 这里直接自动连接后续接, 不再弹确认框打断
            self.log("连接尚未建立, 正在自动连接...", "info")
            self.status_bar.showMessage("正在连接, 稍后打开备份窗口...")

            def _after_connect():
                self.open_backup_dialog(conn_id=conn_id, schema=schema, table=table,
                                        force_method=force_method)

            self.connect_connection(conn_id, self.find_conn_item(conn_id),
                                    on_connected=_after_connect)
            return

        client = self.clients.get(conn_id)
        if client is None:
            return

        dialog = BackupDialog(self.connections.get(conn_id), client, schema, table, self,
                              own_connection=True, force_method=force_method)
        dialog.exec_()

    def open_restore_dialog(self, conn_id=None, schema=None, force_method=None):
        """打开还原对话框

        参数:
            conn_id: 连接 ID（默认取当前选中, 其次取第一个已连接）
            schema: 库名
            force_method: 指定还原方式（'sql' 表示「运行 SQL 文件」入口）
        """
        # 防御: 同上, 避免布尔值被当成连接 ID 后静默退出
        if not isinstance(conn_id, str):
            conn_id = None
        if not isinstance(schema, str):
            schema = None

        ctx = self.selected_context() or {}
        if conn_id is None:
            conn_id = ctx.get('conn_id')
        # 未显式指定库时, 取树中当前选中的库/表所属库,
        # 打开还原窗口后自动填入目标库/目标用户
        if schema is None:
            schema = ctx.get('schema')

        if conn_id is None and self.clients:
            conn_id = next(iter(self.clients))

        if conn_id is None:
            warning(self, "未选择连接", "请先在左侧选择一个数据库连接。")
            return

        # 与备份一致: 选中的节点属于已断开的连接时回退到真正连着的连接
        conn_id = self.find_connected_conn(conn_id, schema)

        if conn_id not in self.clients:
            # 与备份一致: 自动连接后直接续接, 避免多一次确认打断
            self.log("连接尚未建立, 正在自动连接...", "info")
            self.status_bar.showMessage("正在连接, 稍后打开还原窗口...")

            def _after_connect():
                self.open_restore_dialog(conn_id=conn_id, schema=schema,
                                         force_method=force_method)

            self.connect_connection(conn_id, self.find_conn_item(conn_id),
                                    on_connected=_after_connect)
            return

        client = self.clients.get(conn_id)
        if client is None:
            return

        dialog = RestoreDialog(self.connections.get(conn_id), client, schema, self,
                               own_connection=True, force_method=force_method)
        dialog.exec_()

        # .bak 还原会强制断开目标库上的其它连接, 结束后重新连一次
        if getattr(dialog, 'native_restored', ''):
            self.log(f"已用 .bak 覆盖数据库: {dialog.native_restored}, 正在重新连接...", "info")
            self.disconnect_connection(conn_id, silent=True)
            self.connect_connection(conn_id, self.find_conn_item(conn_id))

        # 还原过程中可能新建了数据库, 刷新库列表让新库立即可用
        if dialog.created_databases:
            self.load_schemas(conn_id, self.find_conn_item(conn_id))
            self.log(f"还原时新建: {', '.join(dialog.created_databases)}", "success")

    def export_selected_table(self):
        """导出当前选中的表"""
        ctx = self.selected_context() or {}
        if ctx.get('kind') != NODE_TABLE:
            warning(self, "请选择表", "请在左侧树中选中要导出的表。")
            return
        self.export_table(ctx['conn_id'], ctx['schema'], ctx['table'])

    def export_table(self, conn_id, schema, table):
        """导出指定表（打开表标签页后调用其导出功能）

        参数:
            conn_id: 连接 ID
            schema: 库名
            table: 表名
        """
        if conn_id not in self.clients:
            warning(self, "未连接", "该连接尚未建立，请先双击连接。")
            return

        self.open_table(conn_id, schema, table)
        tab = self.open_tabs.get((conn_id, schema, table))
        if tab is not None:
            tab.export_table()

    def import_dbf(self):
        """把 DBF 文件导入为当前库中的一张表

        目标库默认取左树中选中的库/Schema, 导入完成后刷新该库的表列表。
        """
        conn_id, schema = self.resolve_conn_and_schema()
        if conn_id is None:
            warning(self, "未选择连接", "请先在左侧选择一个数据库连接或库。")
            return
        if conn_id not in self.clients:
            warning(self, "未连接", "该连接尚未建立，请先双击连接。")
            return

        client = self.clients[conn_id]
        from ui.dbf_import_dialog import DbfImportDialog
        dialog = DbfImportDialog(client, schema, self)
        if dialog.exec_() != dialog.Accepted:
            return

        target_schema = dialog.schema_combo.currentText().strip() or schema
        item = self.find_schema_item(conn_id, target_schema)
        if item is not None:
            self.load_tables(conn_id, target_schema, item)
        self.log(f"已导入 DBF 到 {target_schema}", "success")

    def new_query(self):
        """打开新的 SQL 查询标签页

        查询标签页使用独立连接, 未提交事务不会影响表数据页的操作。
        """
        conn_id, schema = self.resolve_conn_and_schema()
        if conn_id is None:
            warning(self, "未选择连接", "请先在左侧选择一个数据库连接或库。")
            return
        if conn_id not in self.clients:
            warning(self, "未连接", "该连接尚未建立，请先双击连接。")
            return

        from ui.query_tab import QueryTab
        self._query_seq += 1
        conn = self.connections.get(conn_id) or {}
        title = str(conn.get('name') or conn_id)
        tab = QueryTab(conn_id, conn, schema, title, self)
        index = self.tabs.addTab(tab, f"查询{self._query_seq}")
        self.tabs.setTabToolTip(index, f"{title} / {schema}")
        self.tabs.setCurrentIndex(index)
        self.log(f"新建查询: {title} / {schema}", "info")

    # ==================== 工具页 ====================
    def open_task_tab(self):
        """打开定时任务页（已打开则切换过去）"""
        if self.task_tab is None:
            self.task_tab = TaskTab(self.scheduler, self.config_manager, self)
            self.tabs.addTab(self.task_tab, "定时任务")
            self.tabs.setTabToolTip(self.tabs.count() - 1, "按计划自动执行备份任务")
        self.tabs.setCurrentWidget(self.task_tab)

    @property
    def current_connection(self):
        """当前选中（或第一个已连接）的连接信息

        返回:
            dict: 连接信息（无可用连接返回 None）
        """
        ctx = self.selected_context() or {}
        conn_id = ctx.get('conn_id')
        if conn_id:
            return self.connections.get(conn_id)
        if self.clients:
            return self.connections.get(next(iter(self.clients)))
        return None

    # ==================== 消息与帮助 ====================
    def log(self, text, level="info"):
        """向底部消息面板追加消息

        参数:
            text: 消息文本
            level: info / success / error
        """
        if not text:
            return
        stamp = datetime.datetime.now().strftime('%H:%M:%S')
        prefix = {"success": "[成功]", "error": "[错误]"}.get(level, "[信息]")
        self.message_text.appendPlainText(f"{stamp} {prefix} {text}")

    def show_about(self):
        """显示关于对话框

        包含版本、功能简介、作者信息、开源许可与源码地址,
        主页、GitHub 与源码地址可直接点击打开。
        """
        text = (
            "<div style='line-height:160%'>"
            "<h3 style='margin:2px 0'>Database Helper</h3>"
            "<p style='color:#6b7280'>版本 2.2.0</p>"
            "<p>轻量级数据库工具：连接 Oracle / MySQL / SQL Server，"
            "浏览与编辑表数据，备份还原，导入导出 DBF / Excel。</p>"
            "<p style='color:#4b5563'>作者: user-lwl<br>"
            "主页: <a href='https://www.user-lwl.cn/'>https://www.user-lwl.cn/</a><br>"
            "GitHub: <a href='https://github.com/user-lwl'>https://github.com/user-lwl</a></p>"
            "<p style='color:#6b7280;font-size:12px'>开源许可: GNU GPL v3<br>"
            "源码: <a href='https://github.com/user-lwl/database-helper'>"
            "https://github.com/user-lwl/database-helper</a></p>"
            "<p style='color:#9ca3af;font-size:12px'>"
            "本软件与 Oracle / MySQL / SQL Server 官方无关，"
            "相关名称与标识归其各自权利人所有。</p>"
            "<p style='color:#9ca3af;font-size:12px'>"
            "Database Helper ©2026 by user-lwl</p>"
            "</div>"
        )
        msgbox.info(self, "关于", text, open_links=True)

    def closeEvent(self, event):
        """关闭窗口: 停止调度器并断开所有连接"""
        # 先关闭查询标签的独立连接（未提交事务由用户自行处理, 程序退出即丢失）
        for index in range(self.tabs.count()):
            widget = self.tabs.widget(index)
            if hasattr(widget, 'close_check') and not widget.close_check():
                event.ignore()
                return
            if hasattr(widget, 'cleanup'):
                widget.cleanup()

        try:
            self.scheduler.shutdown()
        except Exception:
            pass

        for conn_id in list(self.clients.keys()):
            self.disconnect_connection(conn_id, silent=True)
        event.accept()
