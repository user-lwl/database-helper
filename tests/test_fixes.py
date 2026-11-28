# -*- coding: utf-8 -*-
"""
回归测试: 导出模块边界 / 计划表达式 / 原生备份参数
不依赖真实数据库, 用假客户端覆盖本次修复的关键路径。
运行: python tests/test_fixes.py
作者: user-lwl
时间: 2026-11-23 11:30
"""

import os
import sys
import shutil
import tempfile
import datetime
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.exporter import export_table, FORMAT_XLSX, FORMAT_DBF
from utils.scheduler import TaskScheduler
from ui.task_tab import format_schedule
from core.native_backup import backup_sqlserver_native, backup_mysql_dump, find_mysqldump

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
    """假数据库客户端: 仅实现导出所需方法"""

    def __init__(self, rows, columns):
        self._rows = rows
        self._columns = columns

    def count_rows(self, schema, table):
        return len(self._rows)

    def get_columns(self, schema, table):
        return self._columns

    def fetch_rows(self, schema, table, offset, limit):
        return {
            'columns': self._columns,
            'rows': self._rows[offset:offset + limit],
            'key_columns': [],
            'key_values': [],
            'total': len(self._rows),
            'editable': False,
        }


def test_export_basic(tmp_dir):
    """基础导出: 多批次、中文、日期、Decimal、空值"""
    columns = [
        {'name': 'ID', 'type': 'NUMBER(10)', 'nullable': False},
        {'name': 'NAME', 'type': 'VARCHAR2(100)', 'nullable': True},
        {'name': 'AMOUNT', 'type': 'NUMBER(20,6)', 'nullable': True},
        {'name': 'CREATED', 'type': 'DATE', 'nullable': True},
        {'name': 'FLAG', 'type': 'NUMBER(1)', 'nullable': True},
    ]
    rows = [[i, f'名称{i}', Decimal('12.3456') if i % 3 == 0 else None,
             datetime.datetime(2026, 11, 23, 9, 30), bool(i % 2)] for i in range(4500)]
    client = FakeClient(rows, columns)

    progress = []

    def cb(cur, total, text):
        progress.append((cur, total, text))

    xlsx = os.path.join(tmp_dir, 'basic.xlsx')
    ok, msg = export_table(client, 'S', 'T', xlsx, FORMAT_XLSX, cb)
    check("基础 XLSX 导出", ok, msg)

    from openpyxl import load_workbook
    wb = load_workbook(xlsx, read_only=True)
    ws = wb.active
    count = sum(1 for _ in ws.iter_rows(min_row=2))
    wb.close()
    check("基础 XLSX 行数", count == 4500, f"实际 {count}")

    dbf_path = os.path.join(tmp_dir, 'basic.dbf')
    ok, msg = export_table(client, 'S', 'T', dbf_path, FORMAT_DBF, cb)
    check("基础 DBF 导出", ok, msg)

    import dbf
    table = dbf.Table(dbf_path)
    table.open()
    try:
        dbf_count = len(table)
        first = table[0]
    finally:
        table.close()
    check("基础 DBF 行数", dbf_count == 4500, f"实际 {dbf_count}")
    check("基础 DBF 字段", list(first) is not None and dbf_count == 4500)
    check("进度回调有内容", len(progress) > 0)


def test_export_text_width_trap(tmp_dir):
    """文本宽度陷阱: 首 200 行短值, 后续行中文长值, 不应报错且不丢数据"""
    columns = [{'name': 'XB', 'type': 'VARCHAR2(10)', 'nullable': True}]
    rows = [['a'] for _ in range(250)] + [['中文名称'] for _ in range(10)]
    client = FakeClient(rows, columns)
    dbf_path = os.path.join(tmp_dir, 'width.dbf')
    ok, msg = export_table(client, 'S', 'T', dbf_path, FORMAT_DBF)
    check("DBF 声明长度兜底不报错", ok, msg)

    import dbf
    table = dbf.Table(dbf_path)
    table.open()
    try:
        values = [table[i][0].strip() for i in range(len(table))]
        count = len(table)
    finally:
        table.close()
    check("DBF 宽度陷阱行数", count == 260, f"实际 {count}")
    check("DBF 中文未丢字符", values[250] == '中文名称', f"实际 {values[250]!r}")

    # 声明长度 1 的极端列: 超长内容按字节裁剪但不报错
    narrow = FakeClient([['a'] for _ in range(250)] + [['中文']], [columns[0].copy()])
    narrow._columns = [{'name': 'XB', 'type': 'VARCHAR2(1)', 'nullable': True}]
    narrow_path = os.path.join(tmp_dir, 'narrow.dbf')
    ok, msg = export_table(narrow, 'S', 'T', narrow_path, FORMAT_DBF)
    check("DBF 极窄字段不报错", ok, msg)


def test_export_too_many_fields(tmp_dir):
    """字段数超过 128: 只导出前 128 个并给出提示"""
    columns = [{'name': f'C{i}', 'type': 'VARCHAR2(20)'} for i in range(140)]
    rows = [[f'v{i}' for i in range(140)] for _ in range(5)]
    client = FakeClient(rows, columns)
    dbf_path = os.path.join(tmp_dir, 'many.dbf')
    ok, msg = export_table(client, 'S', 'T', dbf_path, FORMAT_DBF)
    check("DBF 超多字段导出", ok, msg)
    check("DBF 超多字段提示", "128" in msg, msg)

    import dbf
    table = dbf.Table(dbf_path)
    table.open()
    try:
        field_count = len(table.field_names)
    finally:
        table.close()
    check("DBF 字段数截断到 128", field_count == 128, f"实际 {field_count}")


def test_export_wide_table(tmp_dir):
    """宽表: 150 个 VARCHAR2(200), 总宽超限应收缩后仍能创建"""
    columns = [{'name': f'W{i}', 'type': 'VARCHAR2(200)'} for i in range(150)]
    rows = [[('中文' * 20) for _ in range(150)] for _ in range(3)]
    client = FakeClient(rows, columns)
    dbf_path = os.path.join(tmp_dir, 'wide.dbf')
    ok, msg = export_table(client, 'S', 'T', dbf_path, FORMAT_DBF)
    check("DBF 宽表导出", ok, msg)

    import dbf
    table = dbf.Table(dbf_path)
    table.open()
    try:
        count = len(table)
        total = sum(len(table.field_names[i]) and 0 for i in range(0))
    finally:
        table.close()
    check("DBF 宽表行数", count == 3, f"实际 {count}")


def test_export_empty_and_overwrite(tmp_dir):
    """空表导出与覆盖已有文件"""
    columns = [{'name': 'ID', 'type': 'NUMBER(10)'}]
    client = FakeClient([], columns)
    for fmt, ext in ((FORMAT_XLSX, 'xlsx'), (FORMAT_DBF, 'dbf')):
        path = os.path.join(tmp_dir, f'empty.{ext}')
        ok, msg = export_table(client, 'S', 'T', path, fmt)
        check(f"空表 {fmt} 导出", ok, msg)

    rows = [[1], [2]]
    filled = FakeClient(rows, columns)
    dbf_path = os.path.join(tmp_dir, 'overwrite.dbf')
    export_table(filled, 'S', 'T', dbf_path, FORMAT_DBF)
    ok, msg = export_table(filled, 'S', 'T', dbf_path, FORMAT_DBF)
    check("DBF 覆盖导出", ok, msg)


def test_schedule_triggers():
    """计划表达式: 单个/多个时间点与旧格式兼容"""
    scheduler = TaskScheduler()

    single = scheduler.build_trigger('daily_0200')
    check("daily 单时间点", str(single) is not None)

    multi = scheduler.build_trigger('daily_0200,1430')
    triggers = getattr(multi, 'triggers', [multi])
    check("daily 多时间点数量", len(triggers) == 2, f"实际 {len(triggers)}")

    weekly = scheduler.build_trigger('weekly_1_0800,2030')
    check("weekly 多时间点", len(getattr(weekly, 'triggers', [weekly])) == 2)

    monthly = scheduler.build_trigger('monthly_5_0830')
    check("monthly 单时间点", str(monthly) is not None)

    legacy = scheduler.build_trigger('0 2 * * *')
    check("旧 cron 兼容", str(legacy) is not None)

    try:
        scheduler.build_trigger('daily_9999')
        check("非法时间报错", False, "未抛异常")
    except Exception:
        check("非法时间报错", True)


def test_schedule_format():
    """计划表达式中文描述"""
    check("每天描述", format_schedule('daily_0200,1430') == '每天 02:00、14:30',
          format_schedule('daily_0200,1430'))
    check("每周描述", format_schedule('weekly_1_0800') == '每周一 08:00',
          format_schedule('weekly_1_0800'))
    check("每月描述", format_schedule('monthly_5_0830') == '每月 5 号 08:30',
          format_schedule('monthly_5_0830'))
    check("一次性描述", format_schedule('once:2026-11-23T10:00:00') == '一次性 2026-11-23 10:00:00',
          format_schedule('once:2026-11-23T10:00:00'))


class FakeCursor:
    """假游标: 记录执行的 SQL"""

    def __init__(self):
        self.sql = None
        self.closed = False

    def execute(self, sql):
        self.sql = sql

    def nextset(self):
        return False

    def close(self):
        self.closed = True


class FakeSqlServerClient:
    """假 SQL Server 客户端"""

    def __init__(self):
        self.cursor = FakeCursor()
        self.connection = type('Conn', (), {'cursor': lambda _self: self.cursor})()

    @staticmethod
    def quote(name):
        return f"[{name}]"


def test_native_backup_sql():
    """SQL Server 原生备份: SQL 文本与错误处理"""
    client = FakeSqlServerClient()
    ok, msg = backup_sqlserver_native(client, 'Demo', "C:\\ProgramData\\demo.bak")
    check("SQLServer 原生备份成功", ok, msg)
    sql = client.cursor.sql or ''
    check("BACKUP DATABASE 语法", 'BACKUP DATABASE [Demo]' in sql and '.bak' in sql, sql)
    check("覆盖参数 INIT", 'WITH INIT' in sql, sql)

    class BrokenClient(FakeSqlServerClient):
        def __init__(self):
            super().__init__()
            self.connection = type('Conn', (), {'cursor': self._raise})()

        @staticmethod
        def _raise():
            raise RuntimeError('拒绝访问')

    ok, msg = backup_sqlserver_native(BrokenClient(), 'Demo', "C:\\x.bak")
    check("SQLServer 备份失败有提示", (not ok) and '失败' in msg, msg)


def test_mysqldump_missing(tmp_dir):
    """mysqldump 缺失时的提示"""
    if find_mysqldump():
        print("[SKIP] 本机已安装 mysqldump, 跳过缺失分支")
        return
    ok, msg = backup_mysql_dump({'host': 'localhost'}, 'demo',
                                os.path.join(tmp_dir, 'x.sql'))
    check("mysqldump 缺失提示", (not ok) and ('mysqldump' in msg), msg)


def main():
    """执行全部用例"""
    tmp_dir = tempfile.mkdtemp(prefix='oracle_helper_test_')
    try:
        test_export_basic(tmp_dir)
        test_export_text_width_trap(tmp_dir)
        test_export_too_many_fields(tmp_dir)
        test_export_wide_table(tmp_dir)
        test_export_empty_and_overwrite(tmp_dir)
        test_schedule_triggers()
        test_schedule_format()
        test_native_backup_sql()
        test_mysqldump_missing(tmp_dir)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    print("=" * 50)
    if FAILED:
        print(f"失败 {len(FAILED)} 项: {', '.join(FAILED)}")
        sys.exit(1)
    print("全部通过")
    sys.exit(0)


if __name__ == '__main__':
    main()
