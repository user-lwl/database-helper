# -*- coding: utf-8 -*-
"""
界面回归测试（离屏模式, 不启动真实窗口）
覆盖: 欢迎页卡片、日志入口移除、断开后树节点不可用、SQL Server 的 dbo 层级、
      备份方式的数据库类型区分、右键备份指定表的预选、导出进度条存在性、
      定时任务备份方式与备份对话框一致（Oracle 仅 dump / SQL Server 仅 native）。
运行: python tests/ui_regression.py
作者: user-lwl
时间: 2026-11-23 12:10
"""

import os
import sys
from datetime import datetime, timedelta

# 离屏渲染, 便于在无桌面环境/自动测试中创建控件
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtWidgets import QApplication, QPushButton
from PyQt5.QtCore import Qt, QTime, QPoint, QRect
from PyQt5.QtTest import QTest

import ui.main_window as mw
from config import PROJECT_ROOT
from ui.backup_dialog import BackupDialog
from ui.table_tab import TableTab
from ui.task_dialog import TaskDialog

FAILED = []


def check(name, condition, detail=""):
    """记录断言结果

    参数:
        name: 用例名
        condition: 断言是否成立
        detail: 附加信息
    """
    if condition:
        print(f"[OK]   {name}")
    else:
        FAILED.append(name)
        print(f"[FAIL] {name} {detail}")


class FakeClient:
    """假数据库客户端: 提供库/表/分页数据"""

    def list_schemas(self):
        return ['dbA', 'dbB']

    def list_tables(self, schema):
        return [f't1_{schema}', f't2_{schema}']

    def get_columns(self, schema, table):
        return [{'name': 'ID', 'type': 'NUMBER(10)', 'nullable': False}]

    def count_rows(self, schema, table):
        return 1

    def fetch_rows(self, schema, table, offset, limit):
        return {
            'columns': [{'name': 'ID', 'type': 'NUMBER(10)', 'nullable': False}],
            'rows': [[1]],
            'key_columns': [],
            'key_values': [],
            'total': 1,
            'editable': False,
        }

    def connect(self):
        return True, "已连接"

    def close(self):
        pass

    def get_default_backup_dir(self):
        return 'D:\\Backup'


def wait(ms=900):
    """处理事件循环指定时长

    参数:
        ms: 毫秒
    """
    QTest.qWait(ms)


def test_main_window(window):
    """主窗口: 欢迎页、日志入口、断开状态、SQL Server dbo 层级"""
    tab_titles = [window.tabs.tabText(i) for i in range(window.tabs.count())]
    check("欢迎页存在", "欢迎" in tab_titles, f"{tab_titles}")

    welcome = getattr(window, '_welcome_tab', None)
    check("欢迎页使用卡片容器",
          welcome is not None and welcome.findChild(type(welcome)) is not None)

    buttons = [b.text() for b in window.findChildren(QPushButton)]
    check("工具栏无日志入口", "日志" not in buttons and "操作日志" not in buttons, f"{buttons}")

    # 标签关闭按钮: QSS 图标必须生成, 否则关闭叉不可见
    from PyQt5.QtWidgets import QTabBar
    from ui.icons import get_icon_paths
    icon_paths = get_icon_paths()
    check("QSS 关闭图标已生成", 'close' in icon_paths and 'close-hover' in icon_paths,
          f"{list(icon_paths)}")
    check("QSS 箭头图标已生成", 'chevron-down' in icon_paths and 'chevron-up' in icon_paths)
    check("QSS 勾选图标已生成",
          all(name in icon_paths for name in ('check-white', 'dash-white', 'dot-white')),
          f"{list(icon_paths)}")
    check("QSS 图标文件存在",
          all(os.path.exists(path.strip('"')) for path in icon_paths.values()),
          f"{icon_paths}")
    check("标签栏可关闭", window.tabs.tabsClosable())
    close_button = window.tabs.tabBar().tabButton(0, QTabBar.RightSide)
    check("欢迎标签有关闭按钮", close_button is not None)
    from ui import styles
    check("标签页左右内边距充足且与关闭叉号留间距",
          "padding: 6px 16px;" in styles.GLOBAL_QSS
          and "margin-left: 6px;" in styles.GLOBAL_QSS,
          "标签文字两侧留白不足，边缘容易被裁切")
    from ui.widgets import ComfortTabBar
    check("主界面标签栏使用加宽标签栏",
          isinstance(window.tabs.tabBar(), ComfortTabBar),
          f"{type(window.tabs.tabBar()).__name__}")
    plain_bar = QTabBar()
    plain_bar.addTab("EXP_YSZKL")
    comfort_bar = ComfortTabBar()
    comfort_bar.addTab("EXP_YSZKL")
    extra_width = (comfort_bar.tabSizeHint(0).width()
                   - plain_bar.tabSizeHint(0).width())
    check("标签宽度额外留出文字余量", extra_width == ComfortTabBar.H_EXTRA,
          f"extra={extra_width}")
    plain_bar.deleteLater()
    comfort_bar.deleteLater()

    # 未连接的连接节点: 用图标与文字后缀表达状态, 单击不应弹提示
    top = window.tree.topLevelItem(0)
    check("连接节点文本标记未连接", "未连接" in top.text(0), top.text(0))
    check("连接节点有类型图标", not top.icon(0).isNull())
    check("未连接节点无展开子项", top.childCount() == 0, f"{top.childCount()}")

    warned = []
    mw.warning = lambda *a, **k: warned.append(a)
    window.on_tree_expanded(top)
    wait(250)
    check("单击展开未连接节点不弹窗", not warned, f"{warned}")
    check("断开状态未建立连接", len(window.clients) == 0, f"{list(window.clients)}")
    mw.warning = lambda *a, **k: None

    # 注入假客户端, 模拟 SQL Server 连接成功后的树结构
    data = top.data(0, Qt.UserRole) or {}
    conn_id = data.get('conn_id')
    window.connections[conn_id]['db_type'] = 'sqlserver'
    window.clients[conn_id] = FakeClient()
    window.load_schemas(conn_id, top)
    window.set_conn_item_state(conn_id, "connected")
    wait(1200)

    db_item = top.child(0)
    check("库节点显示为库名", db_item.text(0) == 'dbA', db_item.text(0))
    check("库节点使用数据库图标", not db_item.icon(0).isNull())
    # 各类型库统一为「库 → 表」两级: 库节点下先放占位节点, 展开后再加载表
    check("库节点下为占位子节点",
          db_item.childCount() == 1 and db_item.child(0).text(0) == '加载中...',
          f"{[db_item.child(i).text(0) for i in range(db_item.childCount())]}")

    closed_key = db_item.icon(0).cacheKey()
    window.on_tree_expanded(db_item)
    wait(1200)
    table_names = [db_item.child(i).text(0) for i in range(db_item.childCount())]
    check("库下加载出表", 't1_dbA' in table_names, f"{table_names}")
    check("表节点使用表格图标",
          db_item.childCount() > 0 and not db_item.child(0).icon(0).isNull())
    check("展开后库图标切换为已打开", db_item.icon(0).cacheKey() != closed_key)
    window.on_tree_collapsed(db_item)
    check("折叠后库图标恢复为未打开", db_item.icon(0).cacheKey() == closed_key)

    # 双击库节点: 已展开则收起, 再双击重新展开（常见数据库工具交互）
    check("双击前库已展开", db_item.isExpanded())
    window.on_tree_double_click(db_item, 0)
    check("双击已展开库可收起", not db_item.isExpanded())
    window.on_tree_double_click(db_item, 0)
    check("再次双击重新展开", db_item.isExpanded())

    # 备份按钮: 选中库节点时不应误报未选择连接
    window.tree.setCurrentItem(db_item)
    opened = []
    original_dialog = mw.BackupDialog

    class DummyBackupDialog:
        """占位对话框: 仅记录构造参数"""

        def __init__(self, conn_info, client, schema, table, parent, **kwargs):
            # own_connection / force_method 等参数由主窗口传入, 这里只记录关键信息
            opened.append((conn_info, schema, table))

        def exec_(self):
            return 0

    mw.BackupDialog = DummyBackupDialog
    warn_backup = []
    mw.warning = lambda *a, **k: warn_backup.append(a)
    window.open_backup_dialog()
    check("选中库可打开备份对话框", not warn_backup and len(opened) == 1,
          f"warn={warn_backup}, opened={len(opened)}")
    check("备份对话框带入选中库", bool(opened) and opened[0][1] == 'dbA',
          f"{opened[0][1] if opened else None}")

    # 没有选中项时, 也应回退到已连接客户端而不是报错
    window.tree.setCurrentItem(None)
    opened.clear()
    window.open_backup_dialog()
    check("无选中项时回退已连接客户端", not warn_backup and len(opened) == 1,
          f"warn={warn_backup}, opened={len(opened)}")

    # 还原按钮同样应识别选中库
    opened_restore = []
    original_restore = mw.RestoreDialog

    class DummyRestoreDialog:
        """占位还原对话框"""

        def __init__(self, conn_info, client, schema=None, parent=None, **kwargs):
            # 主窗口关闭对话框后会读取该属性刷新树
            self.created_databases = []
            opened_restore.append(conn_info)

        def exec_(self):
            return 0

    mw.RestoreDialog = DummyRestoreDialog
    window.tree.setCurrentItem(db_item)
    warn_restore = []
    mw.warning = lambda *a, **k: warn_restore.append(a)
    window.open_restore_dialog()
    check("选中库可打开还原对话框", not warn_restore and len(opened_restore) == 1,
          f"warn={warn_restore}, opened={len(opened_restore)}")
    mw.RestoreDialog = original_restore

    mw.BackupDialog = original_dialog
    mw.warning = lambda *a, **k: None

    window.clients.pop(conn_id, None)
    window.disconnect_connection(conn_id, silent=True)
    check("断开后库节点被清理", top.childCount() == 0, f"{top.childCount()}")
    check("断开后文本标记未连接", "未连接" in top.text(0), top.text(0))


def test_main_window_fits_screen(window):
    """主窗口首次显示时尺寸不超出屏幕, 底部状态栏不被挤出

    小分辨率或高缩放下按默认 1080x700 打开会把状态栏挤到屏幕外,
    这里锁定"首次显示按屏幕可用区域收缩"的行为。

    作者: user-lwl
    时间: 2026-12-12 14:50
    """
    print("\n[主窗口适配]")
    window.show()
    wait(400)

    screen = window.screen() or QApplication.primaryScreen()
    available = screen.availableGeometry()
    frame = window.frameGeometry()
    check("主窗口高度不超出屏幕", frame.height() <= available.height(),
          f"窗口高 {frame.height()}, 屏幕可用高 {available.height()}")

    # 状态栏必须完整落在窗口内, 否则就是底部被裁掉
    bar = window.status_bar
    check("状态栏可见", bar.isVisible())
    bar_bottom = bar.mapTo(window, QPoint(0, bar.height())).y()
    check("状态栏底部不超出窗口", bar_bottom <= window.height(),
          f"状态栏底部 {bar_bottom}, 窗口高 {window.height()}")


def test_backup_dialog_types():
    """备份对话框: 按数据库类型提供备份方式, 右键指定表预选"""
    base = {'name': 'demo', 'host': 'localhost', 'username': 'u'}

    mysql_dialog = BackupDialog(dict(base, db_type='mysql'), FakeClient(),
                                schema='dbA', selected_table='t2_dbA')
    methods = [mysql_dialog.method_combo.itemData(i)
               for i in range(mysql_dialog.method_combo.count())]
    check("MySQL 无数据泵选项", 'dump' not in methods, f"{methods}")
    check("MySQL 有 mysqldump 选项", 'mysqldump' in methods, f"{methods}")
    check("右键指定表默认选中指定表", mysql_dialog.partial_radio.isChecked())
    mysql_dialog.reject()

    mssql_dialog = BackupDialog(dict(base, db_type='sqlserver'), FakeClient(), schema='dbA')
    methods = [mssql_dialog.method_combo.itemData(i)
               for i in range(mssql_dialog.method_combo.count())]
    check("SQL Server 有 .bak 选项", 'native' in methods, f"{methods}")
    check("SQL Server 无数据泵选项", 'dump' not in methods, f"{methods}")
    check("SQL Server 默认整库", mssql_dialog.full_radio.isChecked())

    # 切到 .bak 方式: 目录默认在程序目录, 文件名按 库名_时间戳.bak 规则生成
    native_index = mssql_dialog.method_combo.findData('native')
    mssql_dialog.method_combo.setCurrentIndex(native_index)
    wait(700)
    output_dir = mssql_dialog.output_row.directory()
    preview = mssql_dialog.output_row.preview_name()
    check("原生备份目录默认在程序目录",
          str(PROJECT_ROOT) in output_dir, output_dir)
    check("原生备份文件名按规则生成",
          preview.lower().endswith('.bak') and preview.startswith('dbA_'), preview)
    mssql_dialog.reject()

    oracle_dialog = BackupDialog(dict(base, db_type='oracle', sid='ORCL'), FakeClient(),
                                 schema='dbA')
    methods = [oracle_dialog.method_combo.itemData(i)
               for i in range(oracle_dialog.method_combo.count())]
    check("Oracle 有数据泵选项", 'dump' in methods, f"{methods}")
    oracle_dialog.reject()


class FakeScreen:
    """假屏幕: 只提供 availableGeometry, 用于模拟不同分辨率"""

    def __init__(self, width, height):
        self._rect = QRect(0, 0, width, height)

    def availableGeometry(self):
        """返回屏幕可用区域（不含任务栏）"""
        return self._rect


def test_dialog_screen_fit():
    """对话框小分辨率适配: 不超出屏幕, 底部按钮始终完整可见

    小屏幕(如 1366x768 / 800x600)下弹窗内容可能放不下,
    这里锁定"内容滚动 + 底部按钮固定"的行为, 避免按钮被挤出屏幕。

    作者: user-lwl
    时间: 2026-12-12 10:20
    """
    print("\n[屏幕适配]")
    dialog = BackupDialog({'name': 'demo', 'db_type': 'oracle', 'sid': 'ORCL',
                           'host': 'localhost', 'username': 'u'},
                          FakeClient(), schema='dbA')
    try:
        dialog.show()
        wait(300)

        # 模拟 800x600 的小屏幕
        dialog._fit_to_screen(FakeScreen(800, 600))
        wait(100)
        check("小屏下宽度不超出屏幕", dialog.width() <= int(800 * 0.96),
              str(dialog.width()))
        check("小屏下高度不超出屏幕", dialog.height() <= int(600 * 0.92),
              str(dialog.height()))
        check("小屏下内容可滚动",
              dialog._scroll.verticalScrollBar().maximum() > 0,
              str(dialog._scroll.verticalScrollBar().maximum()))

        # 底部按钮必须完整落在对话框内, 否则小屏上会被裁掉
        row = dialog._button_layout.itemAt(dialog._button_layout.count() - 1).widget()
        bottom = row.mapTo(dialog, QPoint(0, row.height())).y()
        check("小屏下底部按钮完整可见", bottom <= dialog.height(),
              f"按钮底部 {bottom}, 对话框高 {dialog.height()}")

        # 大屏下按内容自然高度显示, 不出现滚动条
        dialog._fit_to_screen(FakeScreen(1920, 1080))
        wait(100)
        check("大屏下不出现滚动条",
              dialog._scroll.verticalScrollBar().maximum() == 0,
              str(dialog._scroll.verticalScrollBar().maximum()))
    finally:
        dialog.reject()


def test_table_tab(window):
    """表标签页: 导出进度条存在且默认隐藏"""
    tab = TableTab(FakeClient(), 'dbA', 't1_dbA', window.config_manager, None,
                   conn_info={'db_type': 'mysql', 'host': 'localhost'})
    check("表页有导出进度条", hasattr(tab, 'export_progress'))
    check("导出进度条默认隐藏", not tab.export_progress.isVisible())
    tab.deleteLater()


def test_new_connection_offline(window):
    """新建连接保存后应保持未连接, 由用户双击需要的连接再建立会话

    自动连接会立刻占用一个数据库会话, 用户维护多个连接时不希望
    每个新建项都被打开, 因此这里锁定"保存后不连"的行为。

    作者: user-lwl
    时间: 2026-11-27 09:50
    """
    from PyQt5.QtWidgets import QDialog

    new_conn = {
        'id': 'offline-check', 'name': '新连接测试', 'db_type': 'oracle',
        'host': '127.0.0.1', 'port': 1521, 'sid': 'ORCL', 'username': 'scott',
    }

    class DummyConnectionDialog:
        """占位连接对话框: 直接返回 Accepted 和固定连接信息"""

        Accepted = QDialog.Accepted

        def __init__(self, parent=None, conn_info=None):
            self.conn_info = conn_info

        def exec_(self):
            return self.Accepted

        def get_connection_info(self):
            return dict(new_conn)

    original_dialog = mw.ConnectionDialog
    original_get = window.config_manager.get_connections
    original_save = window.config_manager.save_connection
    original_connect = window.connect_connection

    # 直接拦下连接动作: 只看有没有被调用, 不依赖真实数据库是否连得上
    connect_calls = []
    mw.ConnectionDialog = DummyConnectionDialog
    window.config_manager.get_connections = lambda: [dict(new_conn)]
    window.config_manager.save_connection = lambda info: dict(new_conn)
    window.connect_connection = lambda *args, **kwargs: connect_calls.append(args)

    try:
        window.new_connection()
        wait(300)

        check("新建连接不触发连接动作", not connect_calls, f"{connect_calls}")
        check("新建连接不自动建立会话",
              new_conn['id'] not in window.clients, f"{list(window.clients)}")

        item = window.find_conn_item(new_conn['id'])
        check("新建连接已加入树中", item is not None)
        check("新建连接显示未连接",
              item is not None and "未连接" in item.text(0),
              item.text(0) if item else None)
        check("新建连接节点无已加载子项",
              item is not None and item.childCount() == 0,
              f"{item.childCount() if item else None}")
    finally:
        mw.ConnectionDialog = original_dialog
        window.config_manager.get_connections = original_get
        window.config_manager.save_connection = original_save
        window.connect_connection = original_connect
        window.connections.pop(new_conn['id'], None)


def test_task_dialog():
    """定时任务对话框: 无 cron、库表选择、多时间点、数据回填"""
    print("      构造第一个任务对话框...", flush=True)
    dialog = TaskDialog({'id': 'c1', 'name': 'demo', 'db_type': 'mysql'}, None,
                        client=FakeClient())
    print("      构造完成, 等待库列表...", flush=True)
    dialog.show()
    wait(1200)
    try:
        check("任务对话框无 cron 输入", not hasattr(dialog, 'cron_edit'))
        check("计划类型仅可视化四种", dialog.schedule_type_combo.count() == 4,
              f"{dialog.schedule_type_combo.count()}")
        check("任务对话框加载库列表", dialog.schema_combo.currentText() == 'dbA',
              dialog.schema_combo.currentText())
        # 输出目录/文件名行的输入框左边缘必须与其它表单行一致
        base_x = dialog.name_edit.mapTo(dialog, QPoint(0, 0)).x()
        dir_x = dialog.output_row.directory_edit.mapTo(dialog, QPoint(0, 0)).x()
        check("输出目录输入框与其它行左对齐", dir_x == base_x, f"{dir_x} vs {base_x}")
        preview_x = dialog.output_row.preview_label.mapTo(dialog, QPoint(0, 0)).x()
        check("文件名预览与其它行左对齐", preview_x == base_x, f"{preview_x} vs {base_x}")

        dialog.schedule_type_combo.setCurrentIndex(1)
        dialog.time_list.clear()
        dialog.time_edit.setTime(QTime(2, 0))
        dialog.add_time_point()
        dialog.time_edit.setTime(QTime(14, 30))
        dialog.add_time_point()
        check("可添加多个时间点", dialog.get_times() == ['02:00', '14:30'],
              f"{dialog.get_times()}")
        check("生成每天多时间计划", dialog.generate_schedule() == 'daily_0200,1430',
              dialog.generate_schedule())

        dialog.partial_radio.setChecked(True)
        wait(800)
        if dialog.table_list.count():
            dialog.table_list.item(0).setCheckState(Qt.Checked)
        info = dialog.get_task_info()
        check("任务保存库名", info.get('schema') == 'dbA', f"{info.get('schema')}")
        check("任务保存勾选表", info.get('tables') == ['t1_dbA'], f"{info.get('tables')}")
        check("任务类型为选择性备份", info.get('type') == 'partial', f"{info.get('type')}")
    finally:
        dialog.reject()

    task = {
        'id': 't1', 'name': '夜间备份', 'schema': 'dbB', 'tables': ['t2_dbB'],
        'schedule': 'weekly_1_0800,2030', 'method': 'mysqldump',
        'backup_file': 'C:\\demo\\x.sql',
    }
    dialog2 = TaskDialog({'id': 'c1', 'db_type': 'mysql'}, None, task, client=FakeClient())
    wait(1200)
    try:
        check("回填每周时间点", dialog2.get_times() == ['08:00', '20:30'],
              f"{dialog2.get_times()}")
        check("回填计划表达式", dialog2.generate_schedule() == 'weekly_1_0800,2030',
              dialog2.generate_schedule())
        check("回填库名", dialog2.schema_combo.currentText() == 'dbB',
              dialog2.schema_combo.currentText())
        check("回填勾选表", dialog2.checked_tables() == ['t2_dbB'],
              f"{dialog2.checked_tables()}")
        check("回填备份方式", dialog2.method_combo.currentData() == 'mysqldump',
              f"{dialog2.method_combo.currentData()}")
        # 旧任务只存完整文件路径: 回填时取所在目录, 文件名在执行时重新生成
        check("旧任务路径回填为目录",
              dialog2.output_row.directory() == 'C:\\demo',
              dialog2.output_row.directory())
        info2 = dialog2.get_task_info()
        check("任务保存输出目录", info2.get('output_dir') == 'C:\\demo',
              f"{info2.get('output_dir')}")
        check("任务不再手填文件名", not hasattr(dialog2, 'output_edit'))
        check("任务示例路径按规则带时间戳",
              info2.get('backup_file', '').endswith('.sql') and
              'x.sql' != os.path.basename(info2.get('backup_file', '')),
              f"{info2.get('backup_file')}")
        # 用户改过目录后切换方式, 目录不能被默认值覆盖
        dialog2._on_output_edited()
        dialog2.on_method_changed()
        check("切换方式保留任务手选目录",
              dialog2.output_row.directory() == 'C:\\demo',
              dialog2.output_row.directory())
    finally:
        dialog2.reject()


def test_task_backup_methods():
    """定时任务: 备份方式与备份对话框保持一致（Oracle 优先 exp, 否则 expdp）

    作者: user-lwl
    时间: 2026-11-26 21:59
    """
    from core import oracle_tools
    from core.db_client import backup_method_suffix

    check("方式与文件后缀对应",
          (backup_method_suffix('dump') == '.dmp'
           and backup_method_suffix('exp') == '.dmp'
           and backup_method_suffix('native') == '.bak'
           and backup_method_suffix('mysqldump') == '.sql'))

    # Oracle: 有 exp 时优先 exp, 但 expdp 始终保留, 因此可切换
    exp_available = oracle_tools.tool_available('exp')[0]
    dialog = TaskDialog({'id': 'c1', 'name': 'oracle', 'db_type': 'oracle'},
                        None, client=FakeClient())
    try:
        methods = [dialog.method_combo.itemData(i)
                   for i in range(dialog.method_combo.count())]
        expected = ['exp', 'dump'] if exp_available else ['dump']
        check("定时任务 oracle 方式按 exp 能力生成", methods == expected, f"{methods}")
        check("定时任务 oracle 不提供 SQL 脚本方式", 'sql' not in methods, f"{methods}")
        check("定时任务 oracle 方式可切换", dialog.method_combo.isEnabled())
        check("定时任务 oracle 默认使用 exp",
              dialog.get_task_info().get('method') == expected[0],
              f"{dialog.get_task_info().get('method')}")
    finally:
        dialog.reject()

    for db_type, method in (('mysql', 'mysqldump'), ('sqlserver', 'native')):
        dialog = TaskDialog({'id': 'c1', 'name': db_type, 'db_type': db_type},
                            None, client=FakeClient())
        try:
            methods = [dialog.method_combo.itemData(i)
                       for i in range(dialog.method_combo.count())]
            check(f"定时任务 {db_type} 只有 {method} 方式",
                  methods == [method], f"{methods}")
            check(f"定时任务 {db_type} 不提供 SQL 脚本方式",
                  'sql' not in methods, f"{methods}")
            check(f"定时任务 {db_type} 方式不可切换",
                  not dialog.method_combo.isEnabled())
            check(f"定时任务 {db_type} 保存备份方式",
                  dialog.get_task_info().get('method') == method,
                  f"{dialog.get_task_info().get('method')}")
        finally:
            dialog.reject()


class FakeTaskScheduler:
    """只提供状态查询的假调度器（用于任务状态渲染测试）"""

    def __init__(self, statuses):
        self.statuses = statuses
        self.callback = None

    def set_callback(self, callback):
        self.callback = callback

    def get_task_status(self, task_id):
        default = {'id': task_id, 'status': 'inactive'}
        return dict(self.statuses.get(task_id, default))


class FakeTaskConfig:
    """只提供任务列表的假配置管理器"""

    def __init__(self, tasks):
        self.tasks = tasks

    def get_backup_tasks(self):
        return [dict(task) for task in self.tasks]


def test_task_status_labels():
    """定时任务状态: 执行完成显示已完成, 只有从未执行才算已过期

    一次性任务执行后 APScheduler 会移除 job, 旧实现只看"没有下次执行时间"
    就把状态标成"已过期", 与实际执行情况不符; 这里锁定新的状态判定。

    作者: user-lwl
    时间: 2026-11-27 12:00
    """
    from ui.task_tab import TaskTab

    past = (datetime.now() - timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M:%S')
    once = f'once:{past}'

    tasks = [
        {'id': 'done', 'name': '已跑完', 'schedule': once, 'enabled': True},
        {'id': 'never', 'name': '没跑过', 'schedule': once, 'enabled': True},
        {'id': 'failed', 'name': '跑失败', 'schedule': once, 'enabled': True},
        {'id': 'daily', 'name': '每天跑', 'schedule': 'daily_0200', 'enabled': True},
    ]
    statuses = {
        'done': {'id': 'done', 'status': 'inactive',
                 'last_run_time': '2026-11-27 10:00:00', 'last_status': 'success'},
        'never': {'id': 'never', 'status': 'inactive'},
        'failed': {'id': 'failed', 'status': 'inactive',
                   'last_run_time': '2026-11-27 10:05:00', 'last_status': 'failed',
                   'last_message': 'ORA-00942'},
        'daily': {'id': 'daily', 'status': 'active',
                  'next_run_time': '2026-11-28 02:00:00'},
    }

    tab = TaskTab(FakeTaskScheduler(statuses), FakeTaskConfig(tasks), None)
    try:
        texts = [tab.task_table.item(row, 3).text()
                 for row in range(tab.task_table.rowCount())]
        check("执行成功的一次性任务显示已完成", texts[0] == '已完成', f"{texts}")
        check("从未执行的一次性任务显示已过期", texts[1] == '已过期', f"{texts}")
        check("执行失败的一次性任务显示执行失败", texts[2] == '执行失败', f"{texts}")
        check("周期性任务显示运行中", texts[3] == '运行中', f"{texts}")

        # 正在执行优先于其它状态
        tab._running_ids.add('daily')
        tab.refresh_statuses()
        running_text = tab.task_table.item(3, 3).text()
        check("执行中的任务显示执行中", running_text == '执行中', running_text)
        tab._running_ids.discard('daily')

        # 自动刷新: 状态变化后不需要用户手动点刷新
        tab.scheduler.statuses['done']['last_run_time'] = '2026-11-27 12:00:00'
        tab.refresh_statuses()
        refreshed = tab.task_table.item(0, 5).text()
        check("刷新后上次执行时间更新", refreshed == '2026-11-27 12:00:00', refreshed)
        check("状态自动刷新定时器已启动", tab._status_timer.isActive())
    finally:
        tab._status_timer.stop()
        tab.deleteLater()


def main():
    """执行界面回归测试"""
    app = QApplication.instance() or QApplication(sys.argv)

    # 屏蔽弹窗, 避免自动测试被模态框阻塞
    mw.warning = lambda *a, **k: None
    mw.show_error = lambda *a, **k: None
    mw.success = lambda *a, **k: None
    mw.info = lambda *a, **k: None

    window = mw.MainWindow()
    # 自动化环境可能没有保存过连接: 注入一个假连接, 保证树结构与断开逻辑可验证
    if not window.connections:
        window.config_manager.get_connections = lambda: [{
            'id': 'reg-conn', 'name': 'reg@127.0.0.1 [Oracle]', 'db_type': 'oracle',
            'host': '127.0.0.1', 'port': 1521, 'sid': 'ORCL', 'username': 'scott',
        }]
        window.load_connections()
    try:
        test_main_window(window)
        test_main_window_fits_screen(window)
        test_backup_dialog_types()
        test_dialog_screen_fit()
        test_task_dialog()
        test_task_backup_methods()
        test_table_tab(window)
        test_task_status_labels()
        # 放在最后: 该用例会重建连接树, 会影响前面依赖树结构的断言
        test_new_connection_offline(window)
    finally:
        try:
            window.scheduler.shutdown()
        except Exception:
            pass
        window.close()
        app.processEvents()

    print("=" * 50)
    if FAILED:
        print(f"失败 {len(FAILED)} 项: {', '.join(FAILED)}")
        sys.exit(1)
    print("全部通过")
    sys.exit(0)


if __name__ == '__main__':
    main()
