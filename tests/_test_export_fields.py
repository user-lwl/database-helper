# -*- coding: utf-8 -*-
"""导出字段勾选测试（不需要数据库连接）

覆盖:
    1. 导出引擎按勾选字段过滤列与行数据（Excel / DBF）
    2. 字段顺序、分批读取、空表、空选择、未知字段等边界
    3. 导出对话框的勾选交互（默认全选、取消勾选、全选/全不选、恢复默认）
    4. 未勾选的 DBF 字段不参与字段名校验

运行: python tests/_test_export_fields.py
作者: user-lwl
时间: 2026-11-29 18:20
"""

import os
import sys
import tempfile

# 离屏渲染: 对话框测试不需要真实桌面
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

import ui.dbf_export_dialog as export_dialog
from core.exporter import (FORMAT_DBF, FORMAT_XLSX, _select_columns,
                           export_table, suggest_dbf_fields)
from ui.dbf_export_dialog import TableExportDialog

FAILED = []
TOTAL = 0

# 测试用表结构: 三个字段, 覆盖数值/文本/可空
COLUMNS = [
    {'name': 'ID', 'type': 'NUMBER(10)', 'nullable': False},
    {'name': 'NAME', 'type': 'VARCHAR2(20)', 'nullable': True},
    {'name': 'AMT', 'type': 'NUMBER(10,2)', 'nullable': True},
]

# 测试数据: 含中文与空值
ROWS = [
    [1, '张三', 12.5],
    [2, '李四', 20.0],
    [3, '王五', 33.25],
    [4, None, None],
    [5, '赵六', 0.5],
]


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
    """假数据库客户端: 按批返回固定数据"""

    def __init__(self, columns, rows):
        self.columns = columns
        self.rows = rows

    def count_rows(self, schema, table):
        """返回总行数"""
        return len(self.rows)

    def get_columns(self, schema, table):
        """返回表结构"""
        return list(self.columns)

    def fetch_rows(self, schema, table, offset, limit):
        """按分页返回数据"""
        return {'rows': self.rows[offset:offset + limit], 'columns': self.columns}


def test_select_columns():
    """列过滤: 顺序按传入字段, 下标与过滤后的列一一对应"""
    print("\n[1] 列过滤与下标映射")
    selected, indices = _select_columns(COLUMNS, ['AMT', 'ID'])
    check("过滤后列按传入顺序", [c['name'] for c in selected] == ['AMT', 'ID'],
          str([c['name'] for c in selected]))
    check("下标指向原列", indices == [2, 0], str(indices))

    selected, indices = _select_columns(COLUMNS, None)
    check("None 表示全部字段", len(selected) == 3 and indices is None)

    selected, indices = _select_columns(COLUMNS, ['NOPE'])
    check("未知字段被忽略", selected == [] and indices == [])


def test_xlsx_selected(tmp_dir):
    """Excel: 只导出勾选字段, 表头与数据都要对齐"""
    print("\n[2] Excel 勾选字段导出")
    client = FakeClient(COLUMNS, ROWS)

    path = os.path.join(tmp_dir, 'part.xlsx')
    progress = []
    ok, msg = export_table(client, 'S', 'T', path, FORMAT_XLSX,
                           progress_cb=lambda cur, total, text: progress.append((cur, total)),
                           selected_columns=['ID', 'AMT'])
    check("勾选导出成功", ok, msg)

    from openpyxl import load_workbook
    sheet = load_workbook(path).active
    header = [cell.value for cell in sheet[1]]
    check("表头只含勾选字段", header == ['ID', 'AMT'], str(header))
    check("列数为 2", sheet.max_column == 2, str(sheet.max_column))
    data = [[cell.value for cell in row] for row in sheet.iter_rows(min_row=2)]
    check("数据行数正确", len(data) == 5, str(len(data)))
    check("数据按勾选字段取值", data[0] == [1, 12.5] and data[2] == [3, 33.25], str(data[:3]))
    check("空值仍导出为空", data[3] == [4, None], str(data[3]))
    check("进度回调有推进", bool(progress) and progress[-1][1] == 5, str(progress[-1:]))

    # 只勾选一个字段
    path = os.path.join(tmp_dir, 'one.xlsx')
    ok, msg = export_table(client, 'S', 'T', path, FORMAT_XLSX, selected_columns=['NAME'])
    sheet = load_workbook(path).active
    check("单字段导出成功", ok, msg)
    check("单字段表头", [c.value for c in sheet[1]] == ['NAME'], str([c.value for c in sheet[1]]))
    check("单字段数据不含其它列", sheet.max_column == 1, str(sheet.max_column))


def test_xlsx_all_and_empty(tmp_dir):
    """Excel: 不传勾选参数时保持原行为; 空表只写表头"""
    print("\n[3] Excel 全部字段与空表")
    client = FakeClient(COLUMNS, ROWS)
    path = os.path.join(tmp_dir, 'all.xlsx')
    ok, msg = export_table(client, 'S', 'T', path, FORMAT_XLSX)
    from openpyxl import load_workbook
    sheet = load_workbook(path).active
    check("未勾选参数导出全部字段", ok and sheet.max_column == 3, msg)
    check("全部字段表头", [c.value for c in sheet[1]] == ['ID', 'NAME', 'AMT'])

    empty = FakeClient(COLUMNS, [])
    path = os.path.join(tmp_dir, 'empty.xlsx')
    ok, msg = export_table(empty, 'S', 'T', path, FORMAT_XLSX, selected_columns=['ID', 'NAME'])
    sheet = load_workbook(path).active
    check("空表勾选导出成功", ok, msg)
    check("空表只写勾选字段表头", [c.value for c in sheet[1]] == ['ID', 'NAME'],
          str([c.value for c in sheet[1]]))
    check("空表没有数据行", sheet.max_row == 1, str(sheet.max_row))


def test_xlsx_batches(tmp_dir):
    """Excel: 分批读取时每批都要按勾选字段过滤"""
    print("\n[4] Excel 分批读取")
    client = FakeClient(COLUMNS, ROWS)
    path = os.path.join(tmp_dir, 'batch.xlsx')
    ok, msg = export_table(client, 'S', 'T', path, FORMAT_XLSX, batch_size=2,
                           selected_columns=['NAME', 'ID'])
    from openpyxl import load_workbook
    sheet = load_workbook(path).active
    header = [c.value for c in sheet[1]]
    data = [[cell.value for cell in row] for row in sheet.iter_rows(min_row=2)]
    check("分批导出成功", ok, msg)
    check("分批导出表头顺序正确", header == ['NAME', 'ID'], str(header))
    check("分批导出数据完整", len(data) == 5, str(len(data)))
    check("分批导出每批都按字段取值",
          data[0] == ['张三', 1] and data[4] == ['赵六', 5], str(data))


def test_dbf_selected(tmp_dir):
    """DBF: 勾选字段的字段定义与记录值都要对应"""
    print("\n[5] DBF 勾选字段导出")
    client = FakeClient(COLUMNS, ROWS)
    fields = [f for f in suggest_dbf_fields(COLUMNS) if f['source'] in ('NAME', 'AMT')]
    path = os.path.join(tmp_dir, 'part.dbf')
    ok, msg = export_table(client, 'S', 'T', path, FORMAT_DBF, dbf_fields=fields,
                           selected_columns=[f['source'] for f in fields])
    check("DBF 勾选导出成功", ok, msg)

    import dbf
    table = dbf.Table(path, codepage='cp936')
    table.open()
    try:
        names = list(table.field_names)
        records = [tuple(rec) for rec in table]
    finally:
        table.close()
    check("DBF 字段只含勾选字段", names == ['NAME', 'AMT'], str(names))
    check("DBF 记录数正确", len(records) == 5, str(len(records)))
    check("DBF 记录值未错位",
          records[0][0].strip() == '张三' and float(records[0][1]) == 12.5, str(records[0]))
    check("DBF 空值写入空串", records[3][0].strip() == '', str(records[3]))


def test_dbf_order_and_auto(tmp_dir):
    """DBF: 勾选顺序决定字段顺序; 不传字段配置时按过滤后的列自动推断"""
    print("\n[6] DBF 字段顺序与自动推断")
    client = FakeClient(COLUMNS, ROWS)

    # 手动按 AMT/ID 的顺序构造字段配置, 值必须跟着字段顺序走
    fields = [f for f in suggest_dbf_fields(COLUMNS) if f['source'] in ('AMT', 'ID')]
    fields.sort(key=lambda f: 0 if f['source'] == 'AMT' else 1)
    path = os.path.join(tmp_dir, 'order.dbf')
    ok, msg = export_table(client, 'S', 'T', path, FORMAT_DBF, dbf_fields=fields,
                           selected_columns=['AMT', 'ID'])
    import dbf
    table = dbf.Table(path, codepage='cp936')
    table.open()
    try:
        names = list(table.field_names)
        first = tuple(table[0])
    finally:
        table.close()
    check("DBF 按勾选顺序生成字段", names == ['AMT', 'ID'], str(names))
    check("DBF 字段顺序与值一致",
          float(first[0]) == 12.5 and int(first[1]) == 1, str(first))

    # 不传 dbf_fields: 用过滤后的列自动推断字段
    path = os.path.join(tmp_dir, 'auto.dbf')
    ok, msg = export_table(client, 'S', 'T', path, FORMAT_DBF,
                           selected_columns=['NAME', 'AMT'])
    table = dbf.Table(path, codepage='cp936')
    table.open()
    try:
        names = list(table.field_names)
        count = len(table)
    finally:
        table.close()
    check("DBF 自动推断只含勾选字段", names == ['NAME', 'AMT'], str(names))
    check("DBF 自动推断记录数正确", count == 5, str(count))


def test_errors(tmp_dir):
    """空选择与未知字段: 给出明确错误, 不生成文件"""
    print("\n[7] 空选择与未知字段")
    client = FakeClient(COLUMNS, ROWS)
    path = os.path.join(tmp_dir, 'none.xlsx')
    ok, msg = export_table(client, 'S', 'T', path, FORMAT_XLSX, selected_columns=[])
    check("空选择报错", not ok and '没有选择' in msg, msg)
    check("空选择不生成文件", not os.path.exists(path))

    path = os.path.join(tmp_dir, 'unknown.xlsx')
    ok, msg = export_table(client, 'S', 'T', path, FORMAT_XLSX,
                           selected_columns=['NOT_EXIST'])
    check("未知字段报错", not ok and '没有选择' in msg, msg)

    # 没有字段的表仍然按原逻辑报错
    ok, msg = export_table(FakeClient([], []), 'S', 'T', path, FORMAT_XLSX)
    check("无字段表报错", not ok and '没有可导出' in msg, msg)


def test_dialog_xlsx():
    """Excel 导出对话框: 勾选交互与确定校验"""
    print("\n[8] Excel 对话框勾选")
    app = QApplication.instance() or QApplication(sys.argv)
    warnings = []
    original_warning = export_dialog.warning
    export_dialog.warning = lambda parent, title, text: warnings.append((title, text))
    try:
        dialog = TableExportDialog(COLUMNS, 'T_DEPT', None, fmt=FORMAT_XLSX,
                                   default_dir=tempfile.gettempdir())
        dialog.show()
        QTest.qWait(150)

        check("Excel 对话框字段行数正确", dialog.field_table.rowCount() == 3,
              str(dialog.field_table.rowCount()))
        check("Excel 对话框默认全选",
              dialog.get_selected_columns() == ['ID', 'NAME', 'AMT'],
              str(dialog.get_selected_columns()))

        dialog.field_table.item(1, 0).setCheckState(Qt.Unchecked)
        check("取消勾选后字段被排除",
              dialog.get_selected_columns() == ['ID', 'AMT'],
              str(dialog.get_selected_columns()))

        dialog._set_all_checked(False)
        check("全不选后没有字段", dialog.get_selected_columns() == [])

        dialog._on_accept()
        check("全不选时拦截并提示",
              warnings and '没有选择' in warnings[-1][0], str(warnings[-1:]))
        check("全不选时不关闭对话框", dialog.result() != dialog.Accepted)

        dialog._set_all_checked(True)
        dialog._on_accept()
        check("全选后可以确定", dialog.result() == dialog.Accepted)

        path = dialog.get_output_path()
        check("输出路径仍按规则生成",
              path.endswith('.xlsx') and 'T_DEPT_' in os.path.basename(path), path)
        dialog.close()
    finally:
        export_dialog.warning = original_warning


def test_dialog_dbf():
    """DBF 导出对话框: 勾选交互、未勾选字段不参与校验、恢复默认"""
    print("\n[9] DBF 对话框勾选")
    app = QApplication.instance() or QApplication(sys.argv)
    warnings = []
    original_warning = export_dialog.warning
    export_dialog.warning = lambda parent, title, text: warnings.append((title, text))
    try:
        dialog = TableExportDialog(COLUMNS, 'T_DEPT', None, fmt=FORMAT_DBF,
                                   default_dir=tempfile.gettempdir())
        dialog.show()
        QTest.qWait(150)

        check("DBF 对话框列数含勾选列", dialog.field_table.columnCount() == 7,
              str(dialog.field_table.columnCount()))
        fields = dialog.get_fields()
        check("DBF 默认全部字段", [f['source'] for f in fields] == ['ID', 'NAME', 'AMT'],
              str([f['source'] for f in fields]))
        check("DBF 字段带源字段名", all(f.get('source') for f in fields))

        # 取消勾选的字段即使字段名非法也不应影响导出
        dialog.field_table.cellWidget(0, 3).setText('!!!')
        dialog.field_table.item(0, 0).setCheckState(Qt.Unchecked)
        fields = dialog.get_fields()
        check("未勾选字段不参与校验", fields is not None, str(warnings[-1:]))
        check("未勾选字段被排除",
              [f['source'] for f in fields] == ['NAME', 'AMT'],
              str([f['source'] for f in fields]))
        check("排除后字段名仍有效", all(f['name'] for f in fields))

        # 恢复默认: 字段全部勾选且字段名回到默认值
        dialog._restore_defaults()
        check("恢复默认后全部勾选",
              [f['source'] for f in dialog.get_fields()] == ['ID', 'NAME', 'AMT'])
        check("恢复默认后字段名复原",
              dialog.field_table.cellWidget(0, 3).text() == 'ID',
              dialog.field_table.cellWidget(0, 3).text())

        dialog._set_all_checked(False)
        check("DBF 全不选时 get_fields 报错", dialog.get_fields() is None)
        check("DBF 全不选有提示", '没有字段' in warnings[-1][0], str(warnings[-1:]))

        dialog._on_accept()
        check("DBF 全不选时不关闭对话框", dialog.result() != dialog.Accepted)
        dialog.close()
    finally:
        export_dialog.warning = original_warning


def test_dialog_header_checkbox():
    """字段表表头勾选框: 点击表头全选/全不选, 勾选变化同步为半选

    作者: user-lwl
    时间: 2026-12-12 10:10
    """
    print("\n[10] 表头勾选框")
    app = QApplication.instance() or QApplication(sys.argv)
    dialog = TableExportDialog(COLUMNS, 'T_DEPT', None, fmt=FORMAT_DBF,
                               default_dir=tempfile.gettempdir())
    try:
        dialog.show()
        QTest.qWait(150)
        header = dialog.field_table.horizontalHeader()
        check("表头为自定义勾选表头",
              isinstance(header, export_dialog._CheckHeader),
              type(header).__name__)
        check("表头初始为全选", header.check_state() == Qt.Checked)

        # 点击第一列表头: 全部取消勾选
        pos = QPoint(header.sectionPosition(0) + header.sectionSize(0) // 2,
                     header.height() // 2)
        QTest.mouseClick(header.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
        QTest.qWait(50)
        check("点击表头后全不选", dialog.get_selected_columns() == [],
              str(dialog.get_selected_columns()))
        check("点击表头后表头未勾选", header.check_state() == Qt.Unchecked)

        # 再次点击: 恢复全选
        QTest.mouseClick(header.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
        QTest.qWait(50)
        check("再次点击表头后全选",
              dialog.get_selected_columns() == ['ID', 'NAME', 'AMT'],
              str(dialog.get_selected_columns()))
        check("再次点击表头后表头勾选", header.check_state() == Qt.Checked)

        # 单独取消一行: 表头显示半选
        dialog.field_table.item(0, 0).setCheckState(Qt.Unchecked)
        check("取消一行后表头半选", header.check_state() == Qt.PartiallyChecked)

        # 直接点击表头勾选框控件: 半选状态点击后应全选
        check("表头勾选框控件可见", dialog.header_check.isVisible())
        QTest.mouseClick(dialog.header_check, Qt.LeftButton)
        QTest.qWait(50)
        check("点击表头勾选框后全选",
              dialog.get_selected_columns() == ['ID', 'NAME', 'AMT'],
              str(dialog.get_selected_columns()))
        check("点击表头勾选框后控件勾选",
              dialog.header_check.checkState() == Qt.Checked)

        # 再点一次: 全不选, 控件与表头状态同步为未勾选
        QTest.mouseClick(dialog.header_check, Qt.LeftButton)
        QTest.qWait(50)
        check("再次点击后全不选", dialog.get_selected_columns() == [])
        check("再次点击后控件未勾选",
              dialog.header_check.checkState() == Qt.Unchecked)
        check("再次点击后表头未勾选", header.check_state() == Qt.Unchecked)
    finally:
        dialog.close()


def main():
    """运行全部用例"""
    # 保持 QApplication 引用: 对话框控件需要事件循环所在的应用实例
    _app = QApplication.instance() or QApplication(sys.argv)

    with tempfile.TemporaryDirectory() as tmp_dir:
        test_select_columns()
        test_xlsx_selected(tmp_dir)
        test_xlsx_all_and_empty(tmp_dir)
        test_xlsx_batches(tmp_dir)
        test_dbf_selected(tmp_dir)
        test_dbf_order_and_auto(tmp_dir)
        test_errors(tmp_dir)

    test_dialog_xlsx()
    test_dialog_dbf()
    test_dialog_header_checkbox()

    print("\n" + "=" * 50)
    print(f"共 {TOTAL} 项, 通过 {TOTAL - len(FAILED)} 项, 失败 {len(FAILED)} 项")
    if FAILED:
        print("失败用例: " + "，".join(FAILED))
        return 1
    print("全部通过")
    return 0


if __name__ == '__main__':
    sys.exit(main())
