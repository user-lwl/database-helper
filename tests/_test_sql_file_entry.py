# -*- coding: utf-8 -*-
"""运行/转储 SQL 文件入口回归测试

覆盖:
    1. 运行 SQL 文件对话框: 隐藏还原方式/还原模式/表筛选, 按钮与标签文案
    2. 运行 SQL 文件执行参数: mode=overwrite, tables=None, 目标库透传
    3. 备份对话框: 按数据库类型锁定 dmp/sql/bak 三种格式
    4. 左侧树右键: 库层可运行/转储 SQL, 表层可转储 SQL, 连接层不变

作者: user-lwl
时间: 2026-11-24 16:40
"""

import os
import sys
import tempfile
from datetime import datetime
from unittest.mock import patch

# 无界面环境跑 GUI: 必须在导入 PyQt5 之前设置
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtCore import Qt, QPoint
from PyQt5.QtWidgets import QApplication, QMenu, QTreeWidget, QWidget
from PyQt5.QtTest import QTest

import ui.restore_dialog as rd
import ui.backup_dialog as bd
from core.db_client import DB_MYSQL, DB_ORACLE, DB_SQLSERVER

app = QApplication.instance() or QApplication(sys.argv)

RESULTS = []


def check(name, cond, detail=''):
    """记录单条断言结果

    参数:
        name: 断言名称
        cond: 断言结果
        detail: 失败时的补充信息
    """
    ok = bool(cond)
    RESULTS.append((name, ok))
    print(('  [OK]   ' if ok else '  [FAIL] ') + name + ('' if ok or not detail else f' -> {detail}'))


class FakeClient:
    """最小可用的数据库客户端替身"""

    def __init__(self, db_type):
        self.db_type = db_type
        self.conn_info = {}

    def connect(self):
        return True, ''

    def close(self):
        pass

    def supports_database_ddl(self):
        return True

    def list_schemas(self):
        return ['demo_db', 'other_db']

    def list_directories(self):
        return [{'name': 'DATA_PUMP_DIR', 'path': 'D:/oracle/dpdump'}]

    def list_tables(self, schema):
        return ['t1', 't2']


def make_conn(db_type):
    """构造连接信息

    参数:
        db_type: 数据库类型标识

    返回:
        dict: 连接信息
    """
    return {
        'id': 'test-conn',
        'name': 'local@test',
        'db_type': db_type,
        'host': '127.0.0.1',
        'port': 3306,
        'username': 'tester',
        'password': 'secret',
        'database': 'demo_db',
    }


def settle(ms=400):
    """等待后台任务与事件循环收敛

    参数:
        ms: 等待毫秒数
    """
    QTest.qWait(ms)


# ==================== 1. 运行 SQL 文件对话框 ====================
def test_run_sql_dialog():
    """运行 SQL 文件: 只保留选库 + 选文件 + 执行"""
    print('\n[1] 运行 SQL 文件对话框')
    dlg = rd.RestoreDialog(make_conn(DB_MYSQL), FakeClient(DB_MYSQL), force_method='sql')
    dlg.show()
    settle()

    check('标题为「运行 SQL 文件」', '运行 SQL 文件' in dlg.windowTitle(), dlg.windowTitle())
    check('隐藏还原方式行', not dlg.method_row.isVisible())
    check('隐藏还原模式行', not dlg.mode_row.isVisible())
    check('隐藏表筛选行', not dlg.table_row.isVisible())
    check('目标库标签为「目标库」', dlg.target_label.text() == '目标库', dlg.target_label.text())
    check('文件标签为「SQL 文件」', dlg.file_label.text() == 'SQL 文件', dlg.file_label.text())
    check('主按钮为「开始执行」', dlg.start_btn.text() == '开始执行', dlg.start_btn.text())
    check('库列表已加载', dlg.target_combo.count() >= 2, str(dlg.target_combo.count()))
    dlg.close()
    return dlg


# ==================== 2. 运行 SQL 文件的执行参数 ====================
def test_run_sql_execution():
    """执行时不允许带表筛选, 模式固定 overwrite（按脚本原样执行）"""
    print('\n[2] 运行 SQL 文件执行参数')
    captured = {}

    def fake_restore(client, path, progress_cb=None, should_cancel=None,
                     target_schema=None, mode='overwrite', tables=None):
        captured.update(path=path, target_schema=target_schema, mode=mode, tables=tables)
        return True, f'执行完成: 3 条语句'

    script = os.path.join(tempfile.gettempdir(), '_test_run_sql.sql')
    with open(script, 'w', encoding='utf-8') as f:
        f.write("CREATE TABLE t1 (id INT);\nINSERT INTO t1 VALUES (1);\n")

    with patch.object(rd, 'restore_from_script', fake_restore), \
            patch.object(rd, 'confirm', lambda *a, **k: True), \
            patch.object(rd, 'success', lambda *a, **k: None), \
            patch.object(rd, 'show_error', lambda *a, **k: None):
        dlg = rd.RestoreDialog(make_conn(DB_MYSQL), FakeClient(DB_MYSQL), force_method='sql')
        dlg.show()
        settle()
        dlg.target_combo.setCurrentText('demo_db')
        dlg.file_edit.setText(script)
        dlg.start_restore()
        settle(600)

        check('执行被触发', captured.get('path') == script, str(captured))
        check('目标库透传正确', captured.get('target_schema') == 'demo_db', str(captured))
        check('模式固定 overwrite', captured.get('mode') == 'overwrite', str(captured))
        check('不传表筛选', captured.get('tables') is None, str(captured))
        check('执行后主按钮恢复可用', dlg.start_btn.isEnabled())
        # 单纯运行脚本不涉及"覆盖/追加", 日志里不应出现还原模式
        log_text = dlg.log_text.toPlainText()
        check('运行 SQL 日志不含还原模式', '还原模式' not in log_text, log_text[:200])
        check('运行 SQL 日志标注执行脚本', '执行脚本' in log_text, log_text[:200])
        dlg.close()

    try:
        os.remove(script)
    except OSError:
        pass


# ==================== 3. 还原/备份格式锁定 ====================
def test_restore_formats():
    """还原: Oracle=dmp, MySQL=sql, SQL Server=bak"""
    print('\n[3] 还原格式锁定')
    cases = [
        (DB_ORACLE, 'dump', 'dump_row'),
        (DB_MYSQL, 'sql', None),
        (DB_SQLSERVER, 'native', None),
    ]
    for db_type, expect, visible_attr in cases:
        dlg = rd.RestoreDialog(make_conn(db_type), FakeClient(db_type))
        dlg.show()
        settle(250)
        check(f'{db_type} 选项数=1', dlg.method_combo.count() == 1, str(dlg.method_combo.count()))
        check(f'{db_type} 方式={expect}', dlg.method_combo.currentData() == expect,
              str(dlg.method_combo.currentData()))
        check(f'{db_type} 下拉置灰', not dlg.method_combo.isEnabled())
        if visible_attr:
            check(f'{db_type} 数据泵参数行可见', getattr(dlg, visible_attr).isVisible())
        if db_type == DB_SQLSERVER:
            check('SQL Server 隐藏脚本模式行', not dlg.mode_row.isVisible())
        dlg.close()


def test_backup_formats():
    """备份: Oracle 限定 dmp 系（exp/expdp）, MySQL=sql, SQL Server=bak

    Oracle 有经典 exp 时会有 exp/expdp 两个选项（都是 .dmp）, 因此这里校验
    "方式集合落在允许范围内", 而不是写死唯一选项。

    作者: user-lwl
    时间: 2026-11-27 12:10
    """
    print('\n[4] 备份格式锁定')
    cases = [
        (DB_ORACLE, ('exp', 'dump'), '.dmp'),
        (DB_MYSQL, ('mysqldump',), '.sql'),
        (DB_SQLSERVER, ('native',), '.bak'),
    ]
    for db_type, allowed, ext in cases:
        dlg = bd.BackupDialog(make_conn(db_type), FakeClient(db_type))
        dlg.show()
        settle(300)
        methods = [dlg.method_combo.itemData(i)
                   for i in range(dlg.method_combo.count())]
        check(f'{db_type} 方式限定在 {allowed}',
              bool(methods) and set(methods) <= set(allowed), str(methods))
        check(f'{db_type} 默认扩展名 {ext}',
              dlg.output_row.preview_name().endswith(ext),
              dlg.output_row.preview_name())
        if db_type == DB_ORACLE:
            # 目录对象固定使用 DATA_PUMP_DIR, 界面上不再出现该选项
            check('Oracle 不再暴露目录对象选项', not hasattr(dlg, 'directory_row'))
        dlg.close()


def test_dump_sql_dialog():
    """转储 SQL 文件: 标题与 .sql 输出"""
    print('\n[5] 转储 SQL 文件对话框')
    dlg = bd.BackupDialog(make_conn(DB_ORACLE), FakeClient(DB_ORACLE), force_method='sql')
    dlg.show()
    settle(300)
    check('标题为「转储 SQL 文件」', '转储 SQL 文件' in dlg.windowTitle(), dlg.windowTitle())
    check('方式锁定 sql', dlg.method_combo.currentData() == 'sql',
          str(dlg.method_combo.currentData()))
    check('输出为 .sql', dlg.output_row.preview_name().endswith('.sql'),
          dlg.output_row.preview_name())
    check('转储 SQL 不显示目录对象选项', not hasattr(dlg, 'directory_row'))
    # 转储不是备份, 主按钮文案必须区分, 否则用户会以为在备份数据库
    check('主按钮为「开始转储」',
          dlg.start_button_text == '开始转储' and '开始转储' in dlg.buttons,
          str(list(dlg.buttons)))
    dlg.close()


# ==================== 3.5 导出命名规则 ====================
def test_export_naming():
    """导出命名: 基名_时间戳[_注释].扩展名, 界面只选目录不填文件名"""
    print('\n[5.5] 导出文件命名规则')
    from core.export_naming import build_export_name, build_export_path
    from ui.dbf_export_dialog import TableExportDialog

    fixed = datetime(2026, 11, 27, 17, 13, 0)
    name = build_export_name('appdb', '.dmp', now=fixed)
    check('无注释: 库名_时间戳.扩展名', name == 'appdb_20261127171300.dmp', name)
    name = build_export_name('appdb', '.dmp', '结束备份', now=fixed)
    check('有注释: 库名_时间戳_注释.扩展名',
          name == 'appdb_20261127171300_结束备份.dmp', name)
    name = build_export_name('t1', 'xlsx', now=fixed)
    check('扩展名自动补点', name == 't1_20261127171300.xlsx', name)
    name = build_export_name('a/b', '.sql', 'x:y', now=fixed)
    check('非法字符替换为下划线', '/' not in name and ':' not in name, name)
    path = build_export_path(tempfile.gettempdir(), 'appdb', '.dmp', now=fixed)
    check('完整路径含所选目录',
          os.path.dirname(path) == tempfile.gettempdir(), path)

    # 备份对话框: 只填目录, 文件名按规则生成
    dlg = bd.BackupDialog(make_conn(DB_ORACLE), FakeClient(DB_ORACLE))
    dlg.show()
    settle(300)
    check('备份对话框不再手填文件名', not hasattr(dlg, 'output_edit'))
    check('备份对话框提供目录配置行', hasattr(dlg, 'output_row'))
    # 目录/文件名行需与其它表单行（库/Schema）左边缘对齐
    base_x = dlg.schema_combo.mapTo(dlg, QPoint(0, 0)).x()
    dir_x = dlg.output_row.directory_edit.mapTo(dlg, QPoint(0, 0)).x()
    prev_x = dlg.output_row.preview_label.mapTo(dlg, QPoint(0, 0)).x()
    check('备份输出目录与其它行左对齐', dir_x == base_x, f"{dir_x} vs {base_x}")
    check('备份文件名预览与其它行左对齐', prev_x == base_x, f"{prev_x} vs {base_x}")
    dlg.output_row.set_directory(tempfile.gettempdir())
    check('导出路径落在所选目录',
          os.path.dirname(dlg.output_row.build_path()) == tempfile.gettempdir(),
          dlg.output_row.build_path())
    dlg.output_row.set_note('结束备份')
    check('勾选注释后文件名带注释',
          '结束备份' in dlg.output_row.preview_name(), dlg.output_row.preview_name())
    dlg.output_row.note_check.setChecked(False)
    check('取消勾选后文件名不带注释',
          '结束备份' not in dlg.output_row.preview_name(), dlg.output_row.preview_name())

    # 浏览选目录要算作用户已选, 之后切换备份方式不能把目录覆盖回默认值
    picked = os.path.join(tempfile.gettempdir(), 'oh_pick_test')
    with patch('ui.export_path_row.QFileDialog.getExistingDirectory',
               lambda *a, **k: picked):
        dlg.output_row.browse_local()
    check('浏览目录后算作用户已选', dlg._output_edited is True)
    dlg.on_method_changed()
    check('切换方式保留用户选的目录',
          dlg.output_row.directory() == picked, dlg.output_row.directory())
    dlg.close()

    # 导出表: 选完格式后同一个对话框里配置目录与字段, 直接可得到输出路径
    export_dlg = TableExportDialog(
        [{'name': 'ID', 'type': 'NUMBER'}], 'T_DEPT',
        fmt='dbf', default_dir=tempfile.gettempdir())
    check('导出表对话框含目录配置', hasattr(export_dlg, 'output_row'))
    check('导出表对话框含字段配置', hasattr(export_dlg, 'field_table'))
    export_path = export_dlg.get_output_path()
    check('导出表输出为 .dbf 且带时间戳',
          export_path.endswith('.dbf') and 'T_DEPT_' in export_path, export_path)
    export_dlg.close()


# ==================== 3.6 弹窗定位 ====================
def test_dialog_centering():
    """弹窗定位: 父控件是内容子控件时也必须居中, 不能贴屏幕左上角"""
    print('\n[5.6] 弹窗居中定位')
    from ui.dialog_base import StyledDialog

    host = QWidget()
    host.setGeometry(50, 40, 700, 500)
    host.show()
    parent = QWidget(host)
    parent.setGeometry(20, 30, 660, 440)

    # 父控件是子控件（如表格标签页）: 应按屏幕坐标居中
    dlg = StyledDialog(parent, "定位测试", width=300)
    dlg.resize(320, 180)
    dlg.show()
    settle(200)
    center = parent.mapToGlobal(parent.rect().center())
    dx = abs(dlg.x() + dlg.width() // 2 - center.x())
    dy = abs(dlg.y() + dlg.height() // 2 - center.y())
    check('对话框居中于子控件父对象', dx <= 2 and dy <= 2,
          f'dx={dx}, dy={dy}, pos=({dlg.x()},{dlg.y()})')
    dlg.close()

    # 父控件是顶层窗口: 同样居中
    dlg2 = StyledDialog(host, "顶层父窗口测试", width=300)
    dlg2.resize(320, 180)
    dlg2.show()
    settle(200)
    host_center = host.frameGeometry().center()
    dx = abs(dlg2.x() + dlg2.width() // 2 - host_center.x())
    dy = abs(dlg2.y() + dlg2.height() // 2 - host_center.y())
    check('对话框居中于顶层父窗口', dx <= 2 and dy <= 2,
          f'dx={dx}, dy={dy}, pos=({dlg2.x()},{dlg2.y()})')
    dlg2.close()
    host.close()


# ==================== 4. 左侧树右键菜单 ====================
class FakeItem:
    """模拟 QTreeWidgetItem, 只提供 data 接口"""

    def __init__(self, data):
        self._data = data

    def data(self, column, role=Qt.UserRole):
        return self._data


def test_tree_menu():
    """库层右键含运行/转储, 表层右键含转储, 连接层不含"""
    print('\n[6] 左侧树右键菜单')
    try:
        from ui.main_window import MainWindow, NODE_CONN, NODE_SCHEMA, NODE_TABLE
        mw = MainWindow()
    except Exception as e:
        check('主窗口可构造', False, repr(e))
        return

    menus = []

    def fake_exec(self, *args, **kwargs):
        menus.append([a.text() for a in self.actions() if not a.isSeparator()])

    def run_menu(data):
        menus.clear()
        with patch.object(QTreeWidget, 'itemAt', lambda self, pos: FakeItem(data)), \
                patch.object(QMenu, 'exec_', fake_exec):
            mw.show_tree_menu(QPoint(1, 1))
        return menus[-1] if menus else []

    try:
        schema_actions = run_menu({'kind': NODE_SCHEMA, 'conn_id': 'c1',
                                   'schema': 'demo_db'})
        check('库层有「运行 SQL 文件...」', '运行 SQL 文件...' in schema_actions,
              str(schema_actions))
        check('库层有「转储 SQL 文件...」', '转储 SQL 文件...' in schema_actions,
              str(schema_actions))
        check('库层保留备份/还原', '备份此库...' in schema_actions and
              '还原到此库...' in schema_actions, str(schema_actions))

        table_actions = run_menu({'kind': NODE_TABLE, 'conn_id': 'c1',
                                  'schema': 'demo_db', 'table': 't1'})
        check('表层有「转储 SQL 文件...」', '转储 SQL 文件...' in table_actions,
              str(table_actions))
        check('表层无「运行 SQL 文件...」', '运行 SQL 文件...' not in table_actions,
              str(table_actions))

        conn_actions = run_menu({'kind': NODE_CONN, 'conn_id': 'c1'})
        check('连接层不含 SQL 文件入口',
              '运行 SQL 文件...' not in conn_actions and
              '转储 SQL 文件...' not in conn_actions, str(conn_actions))
    finally:
        mw.close()


def test_run_sql_oracle():
    """Oracle 连接下运行 SQL 文件: 仍然只走 SQL 脚本, 不出现数据泵参数"""
    print('\n[7] Oracle 连接下的运行 SQL 文件')
    dlg = rd.RestoreDialog(make_conn(DB_ORACLE), FakeClient(DB_ORACLE), force_method='sql')
    dlg.show()
    settle(300)
    check('Oracle 下方式仍为 sql', dlg.method_combo.currentData() == 'sql',
          str(dlg.method_combo.currentData()))
    check('Oracle 下隐藏数据泵参数行', not dlg.dump_row.isVisible())
    check('Oracle 下隐藏方式行', not dlg.method_row.isVisible())
    check('Oracle 下隐藏表筛选行', not dlg.table_row.isVisible())
    dlg.close()


def test_dump_sql_execution():
    """转储 SQL 文件: 整库导出, 输出 .sql, 库名透传"""
    print('\n[8] 转储 SQL 文件执行参数')
    captured = {}

    def fake_backup(client, schema, tables=None, output_path=None,
                    progress_cb=None, should_cancel=None):
        captured.update(schema=schema, tables=tables, output=output_path)
        # 模拟 12 张表: 每张表先回报表名, 再回报一次行数进度
        for idx in range(1, 13):
            if progress_cb:
                progress_cb(idx, 12, f"备份表 T_{idx:02d}")
                progress_cb(idx, 12, f"备份表 T_{idx:02d} (5000 行)")
        return True, '导出完成: 12 张表', output_path

    with patch.object(bd, 'backup_database', fake_backup), \
            patch.object(bd, 'success', lambda *a, **k: None), \
            patch.object(bd, 'show_error', lambda *a, **k: None):
        dlg = bd.BackupDialog(make_conn(DB_ORACLE), FakeClient(DB_ORACLE), force_method='sql')
        # 避免测试污染用户的备份目录配置
        dlg.config_manager.save_backup_output_dir = lambda *a, **k: None
        dlg.show()
        settle(350)
        dlg.schema_combo.setCurrentText('demo_db')
        settle(200)
        dlg.start_backup()
        settle(600)

        check('转储被触发', bool(captured), str(captured))
        check('库名透传正确', captured.get('schema') == 'demo_db', str(captured))
        check('整库导出不传表清单', captured.get('tables') is None, str(captured))
        check('输出为 .sql', str(captured.get('output', '')).endswith('.sql'), str(captured))

        # 日志必须逐表记录, 不能按 10 张表抽样
        log_text = dlg.log_text.toPlainText()
        missing = [f'T_{idx:02d}' for idx in range(1, 13)
                   if f'备份表 T_{idx:02d}' not in log_text]
        check('每张表的日志都在', not missing, f'缺少: {missing}; {log_text[-300:]}')
        check('表日志条数等于表数', log_text.count('备份表 T_') == 12,
              f"条数 {log_text.count('备份表 T_')}")
        check('表内行数进度不刷日志', '(5000 行)' not in log_text, log_text[-300:])
        dlg.close()


class ExecCursor:
    """记录执行语句的游标替身"""

    def __init__(self, sink):
        self._sink = sink

    def execute(self, stmt):
        self._sink.append(str(stmt).strip())

    def close(self):
        pass


class ExecConnection:
    """连接替身: 只需要 cursor/commit/rollback"""

    def __init__(self, sink):
        self._sink = sink

    def cursor(self):
        return ExecCursor(self._sink)

    def commit(self):
        pass

    def rollback(self):
        pass


class ExecClient:
    """执行脚本用的客户端替身"""

    db_type = DB_MYSQL

    def __init__(self):
        self.executed = []
        self.connection = ExecConnection(self.executed)


def test_script_execution_raw():
    """运行 SQL 文件按脚本原样执行: DROP 语句不能被跳过"""
    print('\n[9] 脚本原样执行')
    from core.sql_backup import restore_from_script

    path = os.path.join(tempfile.gettempdir(), '_test_raw_exec.sql')
    with open(path, 'w', encoding='utf-8') as f:
        f.write("DROP TABLE IF EXISTS t1;\n"
                "CREATE TABLE t1 (id INT);\n"
                "INSERT INTO t1 VALUES (1);\n")

    client = ExecClient()
    ok, msg = restore_from_script(client, path, mode='overwrite')
    check('脚本执行成功', ok, msg)
    check('三条语句全部执行', len(client.executed) == 3, str(client.executed))
    check('DROP 未被跳过',
          any(s.upper().startswith('DROP') for s in client.executed), str(client.executed))
    check('未产生跳过计数', '跳过' not in msg, msg)

    try:
        os.remove(path)
    except OSError:
        pass


def main():
    """执行全部用例

    返回:
        int: 进程退出码（0 表示全部通过）
    """
    print('=' * 60)
    print('运行 / 转储 SQL 文件入口回归测试')
    print('=' * 60)

    test_run_sql_dialog()
    test_run_sql_execution()
    test_restore_formats()
    test_backup_formats()
    test_dump_sql_dialog()
    test_export_naming()
    test_dialog_centering()
    test_tree_menu()
    test_run_sql_oracle()
    test_dump_sql_execution()
    test_script_execution_raw()

    failed = [n for n, ok in RESULTS if not ok]
    print('\n' + '=' * 60)
    print(f'共 {len(RESULTS)} 项, 通过 {len(RESULTS) - len(failed)} 项, 失败 {len(failed)} 项')
    if failed:
        for name in failed:
            print('  失败: ' + name)
        print('结果: 存在失败')
        return 1
    print('结果: 全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
