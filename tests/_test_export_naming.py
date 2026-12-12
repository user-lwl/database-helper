# -*- coding: utf-8 -*-
"""导出文件名时间戳勾选测试（不需要数据库连接）

覆盖:
    1. 命名规则: 默认带时间戳, 取消后只保留基名与注释
    2. 输出位置控件: 勾选状态、预览提示、路径生成
    3. Oracle / MySQL / SQL Server 三种备份对话框的勾选行为
    4. 转储 SQL 入口的勾选行为
    5. 定时任务: 勾选状态保存、回填与执行时路径生成

运行: python tests/_test_export_naming.py
作者: user-lwl
时间: 2026-12-12 11:45
"""

import os
import re
import sys
import tempfile
from datetime import datetime

# 离屏渲染: 对话框测试不需要真实桌面
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from core.export_naming import build_export_name, build_export_path
from core.task_executor import resolve_output_path
from ui.backup_dialog import BackupDialog
from ui.export_path_row import ExportPathRow
from ui.task_dialog import TaskDialog

FAILED = []
TOTAL = 0
FIXED = datetime(2026, 12, 12, 9, 30, 0)
STAMP = '20261212093000'

# 时间戳形式: 14 位数字
_STAMP_RE = re.compile(r'\d{14}')


def check(name, condition, detail=""):
    """记录一条断言结果

    参数:
        name: 用例名
        condition: 断言是否成立
        detail: 失败时附加的信息
    """
    global TOTAL
    TOTAL += 1
    if condition:
        print(f"[OK]   {name}")
    else:
        FAILED.append(name)
        print(f"[FAIL] {name} {detail}")


class FakeClient:
    """假数据库客户端: 只提供对话框加载库表所需的最小接口"""

    def list_schemas(self):
        """返回库列表"""
        return ['DB1']

    def list_tables(self, schema):
        """返回表列表"""
        return ['T1']

    def get_columns(self, schema, table):
        """返回表结构"""
        return [{'name': 'ID', 'type': 'NUMBER(10)'}]

    def count_rows(self, schema, table):
        """返回行数"""
        return 0

    def fetch_rows(self, schema, table, offset, limit):
        """返回空数据页"""
        return {'rows': [], 'columns': []}

    def execute_sql(self, sql):
        """目录对象等查询统一返回失败, 由界面走兜底逻辑"""
        return False, 'fake'


def make_conn(db_type):
    """构造测试连接信息

    参数:
        db_type: oracle / mysql / sqlserver

    返回:
        dict: 连接信息
    """
    return {
        'id': f'c_{db_type}', 'name': f'demo_{db_type}', 'db_type': db_type,
        'host': '127.0.0.1', 'port': 1521, 'username': 'u', 'password': 'p',
    }


def test_naming_functions():
    """命名规则: 时间戳与注释的组合"""
    print("\n[1] 命名规则")

    name = build_export_name('appdb', '.dmp', now=FIXED)
    check("默认带时间戳", name == f'appdb_{STAMP}.dmp', name)

    name = build_export_name('appdb', '.dmp', '结束备份', now=FIXED)
    check("默认带时间戳与注释", name == f'appdb_{STAMP}_结束备份.dmp', name)

    name = build_export_name('appdb', '.dmp', now=FIXED, with_timestamp=False)
    check("取消时间戳后只有基名", name == 'appdb.dmp', name)

    name = build_export_name('appdb', '.dmp', '结束备份', now=FIXED, with_timestamp=False)
    check("取消时间戳后保留注释", name == 'appdb_结束备份.dmp', name)

    name = build_export_name('a/b', '.sql', 'x:y', now=FIXED, with_timestamp=False)
    check("取消时间戳仍清洗非法字符", name == 'a_b_x_y.sql', name)

    name = build_export_name('', '.dbf', now=FIXED, with_timestamp=False)
    check("空基名使用默认名", name == 'export.dbf', name)

    path = build_export_path(tempfile.gettempdir(), 'appdb', '.dmp',
                             with_timestamp=False, now=FIXED)
    check("路径拼接正确",
          path == os.path.join(tempfile.gettempdir(), 'appdb.dmp'), path)


def test_export_path_row():
    """输出位置控件: 默认勾选、取消勾选与预览提示"""
    print("\n[2] 输出位置控件")
    app = QApplication.instance() or QApplication(sys.argv)
    row = ExportPathRow(label_text="输出目录", suffix=".dmp", base="DB1")
    row.show()
    QTest.qWait(100)
    try:
        check("时间戳默认勾选", row.timestamp_enabled() is True)
        check("默认预览含时间戳", bool(_STAMP_RE.search(row.preview_name())),
              row.preview_name())
        check("默认预览提示按导出时刻生成",
              "时间戳按导出时刻生成" in row.preview_label.text(),
              row.preview_label.text())

        row.set_directory(tempfile.gettempdir())
        path = row.build_path()
        check("默认路径含时间戳", bool(_STAMP_RE.search(os.path.basename(path))), path)

        row.timestamp_check.setChecked(False)
        check("取消勾选后状态为 False", row.timestamp_enabled() is False)
        check("取消后预览不含时间戳", not _STAMP_RE.search(row.preview_name()),
              row.preview_name())
        check("取消后预览提示会覆盖",
              "同名文件会被覆盖" in row.preview_label.text(),
              row.preview_label.text())
        path = row.build_path()
        check("取消后路径不含时间戳", os.path.basename(path) == 'DB1.dmp', path)

        row.set_note('结束备份')
        check("取消时间戳后注释仍生效",
              os.path.basename(row.build_path()) == 'DB1_结束备份.dmp',
              row.build_path())

        row.set_timestamp(True)
        check("重新勾选后恢复时间戳",
              bool(_STAMP_RE.search(row.preview_name())), row.preview_name())

        row.set_suffix('.sql')
        check("切换扩展名后仍带时间戳",
              row.preview_name().endswith('.sql') and bool(_STAMP_RE.search(row.preview_name())),
              row.preview_name())

        row.set_directory('')
        check("未选目录时路径为空", row.build_path() == '')
    finally:
        row.close()


def test_backup_dialogs():
    """三种数据库的备份对话框: 默认带时间戳, 取消后按类型生成文件名"""
    print("\n[3] 三种库备份对话框")
    app = QApplication.instance() or QApplication(sys.argv)
    cases = [
        ('oracle', '.dmp'),
        ('mysql', '.sql'),
        ('sqlserver', '.bak'),
    ]
    for db_type, suffix in cases:
        dialog = BackupDialog(make_conn(db_type), FakeClient())
        dialog.show()
        QTest.qWait(400)
        try:
            check(f"{db_type} 备份对话框默认勾选时间戳",
                  dialog.output_row.timestamp_enabled() is True)
            check(f"{db_type} 备份扩展名为 {suffix}",
                  dialog.output_row.suffix == suffix, dialog.output_row.suffix)

            dialog.output_row.set_directory(tempfile.gettempdir())
            preview = dialog.output_row.preview_name()
            check(f"{db_type} 默认预览含时间戳", bool(_STAMP_RE.search(preview)), preview)

            dialog.output_row.timestamp_check.setChecked(False)
            preview = dialog.output_row.preview_name()
            check(f"{db_type} 取消后预览不含时间戳",
                  not _STAMP_RE.search(preview), preview)
            check(f"{db_type} 取消后文件名正确",
                  preview == f'DB1{suffix}', preview)

            path = dialog.output_row.build_path()
            check(f"{db_type} 取消后路径正确",
                  os.path.basename(path) == f'DB1{suffix}', path)
        finally:
            dialog.reject()

    # 转储 SQL 文件入口: 强制 .sql, 勾选逻辑一致
    dialog = BackupDialog(make_conn('mysql'), FakeClient(), force_method='sql')
    dialog.show()
    QTest.qWait(400)
    try:
        check("转储 SQL 标题正确", dialog.windowTitle() == "转储 SQL 文件",
              dialog.windowTitle())
        check("转储 SQL 默认勾选时间戳",
              dialog.output_row.timestamp_enabled() is True)
        dialog.output_row.set_directory(tempfile.gettempdir())
        dialog.output_row.timestamp_check.setChecked(False)
        check("转储 SQL 取消后文件名正确",
              dialog.output_row.preview_name() == 'DB1.sql',
              dialog.output_row.preview_name())
    finally:
        dialog.reject()


def test_task_dialog():
    """定时任务对话框: 勾选状态回填与保存"""
    print("\n[4] 定时任务勾选状态")
    app = QApplication.instance() or QApplication(sys.argv)

    task = {
        'id': 't1', 'name': '夜间备份', 'schema': 'DB1', 'tables': None,
        'schedule': 'daily_0200', 'method': 'mysqldump',
        'output_dir': tempfile.gettempdir(), 'file_note': '夜间',
        'with_timestamp': False,
    }
    dialog = TaskDialog(make_conn('mysql'), None, task, client=FakeClient())
    dialog.show()
    QTest.qWait(700)
    try:
        check("回填不勾选时间戳",
              dialog.output_row.timestamp_enabled() is False)
        check("回填注释", dialog.output_row.note() == '夜间',
              dialog.output_row.note())
        info = dialog.get_task_info()
        check("任务保存 with_timestamp=False", info.get('with_timestamp') is False,
              str(info.get('with_timestamp')))
        check("任务示例路径不含时间戳",
              not _STAMP_RE.search(os.path.basename(info.get('backup_file') or '')),
              str(info.get('backup_file')))
    finally:
        dialog.reject()

    # 新任务默认勾选
    dialog = TaskDialog(make_conn('mysql'), None, None, client=FakeClient())
    dialog.show()
    QTest.qWait(700)
    try:
        check("新任务默认勾选时间戳",
              dialog.output_row.timestamp_enabled() is True)
        check("新任务保存 with_timestamp=True",
              dialog.get_task_info().get('with_timestamp') is True)
    finally:
        dialog.reject()


def test_task_executor():
    """定时任务执行: 按任务配置生成带/不带时间戳的路径"""
    print("\n[5] 定时任务执行路径")
    conn_info = {'username': 'u', 'database': 'db'}
    base_task = {'schema': 'DB1', 'output_dir': tempfile.gettempdir()}

    path = resolve_output_path(dict(base_task, method='mysqldump'), conn_info)
    check("旧任务默认带时间戳", bool(_STAMP_RE.search(os.path.basename(path))), path)
    check("旧任务扩展名 .sql", path.endswith('.sql'), path)

    path = resolve_output_path(dict(base_task, method='exp', with_timestamp=False),
                               conn_info)
    check("取消时间戳后路径正确",
          os.path.basename(path) == 'DB1.dmp', path)

    path = resolve_output_path(dict(base_task, method='native', with_timestamp=False),
                               conn_info)
    check("SQL Server 取消时间戳后 .bak",
          os.path.basename(path) == 'DB1.bak', path)

    path = resolve_output_path(dict(base_task, method='mysqldump', with_timestamp=False,
                                    file_note='夜间'), conn_info)
    check("取消时间戳仍保留注释",
          os.path.basename(path) == 'DB1_夜间.sql', path)

    path = resolve_output_path(dict(base_task, method='mysqldump', file_note='夜间'),
                               conn_info)
    check("带时间戳时注释在时间戳之后",
          re.match(r'DB1_\d{14}_夜间\.sql$', os.path.basename(path)) is not None,
          path)

    path = resolve_output_path({'schema': 'DB1', 'method': 'mysqldump'}, conn_info)
    check("未配置目录时返回空", path == '', path)


def test_export_dialogs():
    """导出表对话框（Excel / DBF）: 同样支持取消时间戳"""
    print("\n[6] 导出表对话框")
    app = QApplication.instance() or QApplication(sys.argv)
    from core.exporter import FORMAT_DBF, FORMAT_XLSX
    from ui.dbf_export_dialog import TableExportDialog

    columns = [{'name': 'ID', 'type': 'NUMBER(10)'}]
    for fmt, suffix in ((FORMAT_XLSX, '.xlsx'), (FORMAT_DBF, '.dbf')):
        dialog = TableExportDialog(columns, 'T1', None, fmt=fmt,
                                   default_dir=tempfile.gettempdir())
        dialog.show()
        QTest.qWait(120)
        try:
            check(f"{fmt} 导出默认勾选时间戳",
                  dialog.output_row.timestamp_enabled() is True)
            dialog.output_row.timestamp_check.setChecked(False)
            name = dialog.output_row.preview_name()
            check(f"{fmt} 取消后文件名正确", name == f'T1{suffix}', name)
            check(f"{fmt} 取消后输出路径正确",
                  os.path.basename(dialog.get_output_path()) == f'T1{suffix}',
                  dialog.get_output_path())
        finally:
            dialog.close()


def main():
    """运行全部用例"""
    # 保持 QApplication 引用: 对话框控件需要事件循环所在的应用实例
    _app = QApplication.instance() or QApplication(sys.argv)

    test_naming_functions()
    test_export_path_row()
    test_backup_dialogs()
    test_task_dialog()
    test_task_executor()
    test_export_dialogs()

    print("\n" + "=" * 50)
    print(f"共 {TOTAL} 项, 通过 {TOTAL - len(FAILED)} 项, 失败 {len(FAILED)} 项")
    if FAILED:
        print("失败用例: " + "，".join(FAILED))
        return 1
    print("全部通过")
    return 0


if __name__ == '__main__':
    sys.exit(main())
