# -*- coding: utf-8 -*-
"""DBF 导入编码识别测试（离线运行, 不连数据库）

覆盖:
    1. 无语言驱动标识(0x00)的 GBK / UTF-8 / ASCII 文件能被正确识别
    2. 文件头声明了代码页时优先信任文件头（西文 cp1252 不被误判成 GBK）
    3. Big5 无法自动区分时, 手动切换编码可以正确读取
    4. 中文列名依赖编码解析, 识别后再读结构不再报 ascii 解码错误
    5. 导入时按所选编码解码, 编码选错时给出明确提示而不是崩溃
    6. 导入对话框: 选文件后自动填入编码, 手动切换失败时回退
    7. 字段名以文件头原始描述为准, dbf 库给出位置序号时不会变成 1、2、3
    8. DBF 导出支持选择编码, 导出后按同一编码可正确读回
    9. 数据字典查不到列时用游标描述兜底, 表头不会退化成 1、2、3、4、5

运行: python tests/_test_dbf_import_encoding.py
作者: user-lwl
时间: 2026-12-12 16:05
"""

import os
import sys
import tempfile

# 离屏渲染: 对话框测试不需要真实桌面
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from core.dbf_import import (count_dbf_records, dbf_sample_decodable,
                             detect_dbf_encoding, import_dbf, iter_dbf_batches,
                             read_dbf_fields, read_dbf_preview)
from core.exporter import FORMAT_DBF, FORMAT_XLSX, export_table
FAILED = []
TOTAL = 0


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


def make_dbf(path, rows, codepage='cp936', specs='NAME C(40); AMT N(10,2)'):
    """创建一个测试用 DBF 文件

    参数:
        path: 文件路径
        rows: 记录列表
        codepage: 写入时使用的代码页
        specs: 字段定义

    返回:
        str: 文件路径
    """
    import dbf

    table = dbf.Table(path, specs, codepage=codepage)
    table.open(dbf.READ_WRITE)
    for row in rows:
        table.append(row)
    table.close()
    return path


def set_ldid(path, ldid=0x00):
    """改写文件头的语言驱动标识, 模拟第三方工具导出的无标记 DBF

    参数:
        path: 文件路径
        ldid: 标识字节, 0x00 表示未声明代码页
    """
    with open(path, 'rb') as f:
        data = bytearray(f.read())
    data[29] = ldid
    with open(path, 'wb') as f:
        f.write(data)


class FakeImportClient:
    """假数据库客户端: 只记录建表与写入的数据"""

    db_type = 'oracle'

    def __init__(self):
        self.created = None
        self.rows = []

    def create_table(self, schema, table, fields):
        """记录建表参数"""
        self.created = (schema, table, fields)
        return True, "ok"

    def insert_rows(self, schema, table, fields, rows):
        """记录写入的行"""
        self.rows.extend(rows)
        return True, "ok"

    def list_schemas(self):
        """返回库列表"""
        return ['SCOTT']

    def list_tables(self, schema):
        """目标库中没有同名表"""
        return []


FIELDS = [
    {'name': 'NAME', 'type': 'C', 'length': 40, 'decimal': 0},
    {'name': 'AMT', 'type': 'N', 'length': 10, 'decimal': 2},
]


def test_detect(tmp_dir):
    """编码识别: GBK / UTF-8 / ASCII / 文件头声明 / 西文"""
    print("\n[1] 编码识别")
    rows = [('测试中文数据', 1.5), ('第二个中文', 2.5)]

    gbk = make_dbf(os.path.join(tmp_dir, 'gbk.dbf'), rows, 'cp936')
    set_ldid(gbk)
    check("无标记 GBK 识别为 cp936", detect_dbf_encoding(gbk) == 'cp936',
          detect_dbf_encoding(gbk))

    utf8 = make_dbf(os.path.join(tmp_dir, 'utf8.dbf'), rows, 'utf8')
    set_ldid(utf8)
    check("无标记 UTF-8 识别为 utf8", detect_dbf_encoding(utf8) == 'utf8',
          detect_dbf_encoding(utf8))

    plain = make_dbf(os.path.join(tmp_dir, 'ascii.dbf'), [('HELLO', 1.0)], 'cp936')
    set_ldid(plain)
    check("纯 ASCII 识别为 ascii", detect_dbf_encoding(plain) == 'ascii',
          detect_dbf_encoding(plain))

    declared = make_dbf(os.path.join(tmp_dir, 'declared.dbf'), rows, 'cp936')
    check("文件头声明 cp936 时优先信任文件头",
          detect_dbf_encoding(declared) == 'cp936', detect_dbf_encoding(declared))

    # 西文 cp1252: 不能被误判成 GBK
    west = make_dbf(os.path.join(tmp_dir, 'west.dbf'), [('café résumé', 3.0)], 'cp1252')
    check("西文文件识别为 cp1252", detect_dbf_encoding(west) == 'cp1252',
          detect_dbf_encoding(west))
    check("西文文件按识别结果读取正确",
          read_dbf_preview(west, codepage='cp1252')[0][0].strip() == 'café résumé')


def test_read(tmp_dir):
    """按识别结果读取字段、预览与数据"""
    print("\n[2] 按编码读取")
    path = make_dbf(os.path.join(tmp_dir, 'read.dbf'),
                    [('张三', 1.5), ('李四', 2.5)], 'cp936')
    set_ldid(path)

    codepage = detect_dbf_encoding(path)
    fields = read_dbf_fields(path, codepage=codepage)
    check("读取字段结构", [f['name'] for f in fields] == ['NAME', 'AMT'],
          str([f['name'] for f in fields]))
    check("统计行数", count_dbf_records(path, codepage) == 2,
          str(count_dbf_records(path, codepage)))
    check("预览内容正确",
          read_dbf_preview(path, codepage=codepage)[0][0].strip() == '张三')

    rows = []
    for batch in iter_dbf_batches(path, batch_size=1, codepage=codepage):
        rows.extend(batch)
    check("分批读取内容正确", [row[0].strip() for row in rows] == ['张三', '李四'],
          str([row[0] for row in rows]))

    check("GBK 文件可按 cp936 解码", dbf_sample_decodable(path, 'cp936'))
    check("GBK 文件不能按 ascii 解码", not dbf_sample_decodable(path, 'ascii'))


def test_chinese_field_names(tmp_dir):
    """中文列名: 必须按识别出的编码读取结构"""
    print("\n[3] 中文列名")
    path = make_dbf(os.path.join(tmp_dir, 'cn_field.dbf'), [('张三', 1.5)], 'cp936',
                    specs='姓名 C(20); 金额 N(10,2)')
    set_ldid(path)

    failed = False
    try:
        read_dbf_fields(path)
    except Exception:
        failed = True
    check("不指定编码时中文列名读取失败", failed)

    codepage = detect_dbf_encoding(path)
    fields = read_dbf_fields(path, codepage=codepage)
    check("按识别编码读出中文列名", [f['name'] for f in fields] == ['姓名', '金额'],
          str([f['name'] for f in fields]))


def test_big5_manual(tmp_dir):
    """Big5 无法自动区分时, 手动切换编码可以正确读取"""
    print("\n[4] Big5 手动切换")
    path = make_dbf(os.path.join(tmp_dir, 'big5.dbf'), [('測試中文', 1.0)], 'cp950')
    set_ldid(path)

    # 无标记时按 GBK 优先, 结果不可靠, 这正是需要手动切换的场景
    detected = detect_dbf_encoding(path)
    check("Big5 无标记时默认按 GBK 识别", detected == 'cp936', detected)
    check("按 Big5 读取内容正确",
          read_dbf_preview(path, codepage='cp950')[0][0].strip() == '測試中文')

    declared = make_dbf(os.path.join(tmp_dir, 'big5_declared.dbf'),
                        [('測試中文', 1.0)], 'cp950')
    check("文件头声明 Big5 时识别为 cp950",
          detect_dbf_encoding(declared) == 'cp950', detect_dbf_encoding(declared))


def test_import(tmp_dir):
    """导入: 按所选编码解码, 编码错误时给出明确提示"""
    print("\n[5] 导入数据")
    path = make_dbf(os.path.join(tmp_dir, 'import.dbf'), [('王五', 9.9)], 'cp936')
    set_ldid(path)

    client = FakeImportClient()
    ok, message = import_dbf(client, 'S', 'T', FIELDS, path, codepage='cp936')
    check("按 GBK 导入成功", ok, message)
    check("导入中文内容正确", client.rows and client.rows[0][0].strip() == '王五',
          str(client.rows))
    check("数值字段正确", client.rows and float(client.rows[0][1]) == 9.9,
          str(client.rows))

    client2 = FakeImportClient()
    ok2, message2 = import_dbf(client2, 'S', 'T', FIELDS, path, codepage='ascii')
    check("编码选错时导入失败", not ok2, message2)
    check("编码选错时提示更换编码", '编码' in message2, message2)
    check("编码选错时没有写入数据", client2.rows == [], str(client2.rows))


def test_dialog(tmp_dir):
    """导入对话框: 自动填入编码, 切换失败回退, 导入使用当前编码"""
    print("\n[6] 导入对话框")
    app = QApplication.instance() or QApplication(sys.argv)
    path = make_dbf(os.path.join(tmp_dir, 'dialog.dbf'), [('赵六', 1.0)], 'cp936')
    set_ldid(path)

    import ui.dbf_import_dialog as did

    class FakeFileDialog:
        """固定返回测试文件的选择框"""

        @staticmethod
        def getOpenFileName(*args, **kwargs):
            return path, ''

    warnings = []
    captured = {}
    original_file_dialog = did.QFileDialog
    original_warning = did.warning
    original_success = did.success
    original_import = did.import_dbf
    did.QFileDialog = FakeFileDialog
    did.warning = lambda parent, title, text: warnings.append((title, text))
    did.success = lambda *a, **k: None
    did.import_dbf = lambda *a, **k: (captured.update(args=a, kwargs=k) or (True, "已导入 1 行"))
    try:
        dialog = did.DbfImportDialog(FakeImportClient(), 'SCOTT')
        dialog.choose_file()
        QTest.qWait(100)

        check("选文件后自动填入识别编码",
              dialog.encoding_combo.currentData() == 'cp936',
              str(dialog.encoding_combo.currentData()))
        check("选文件后提示已自动识别",
              '已自动识别' in dialog.encoding_hint.text(), dialog.encoding_hint.text())
        check("字段表按编码解析", dialog.field_table.rowCount() == 2,
              str(dialog.field_table.rowCount()))
        check("文件路径已回填", dialog.file_edit.text() == path)

        # 手动切到 ASCII: 中文无法解码, 应提示并回退
        dialog.encoding_combo.setCurrentIndex(
            dialog.encoding_combo.findData('ascii'))
        QTest.qWait(100)
        check("切换编码失败时提示", warnings and '编码' in warnings[-1][0],
              str(warnings[-1:]))
        check("切换编码失败时回退",
              dialog.encoding_combo.currentData() == 'cp936',
              str(dialog.encoding_combo.currentData()))
        check("回退后字段表仍完整", dialog.field_table.rowCount() == 2,
              str(dialog.field_table.rowCount()))
        check("回退后提示已回退",
              '已回退' in dialog.encoding_hint.text(), dialog.encoding_hint.text())

        # 直接按无法解码的编码读取: 状态提示应说明无法解码
        dialog._set_encoding('ascii')
        dialog._load_fields(path)
        check("无法解码时状态提示明确",
              '无法解码' in dialog.encoding_hint.text(), dialog.encoding_hint.text())
        dialog._set_encoding('cp936')
        dialog._fill_fields(dialog._load_fields(path))

        # 导入应带上当前编码
        dialog.table_edit.setText('T1')
        dialog.start_import()
        for _ in range(100):
            QTest.qWait(50)
            if captured:
                break
        check("导入使用当前编码",
              captured.get('kwargs', {}).get('codepage') == 'cp936',
              str(captured.get('kwargs')))
        dialog.close()
    finally:
        did.QFileDialog = original_file_dialog
        did.warning = original_warning
        did.success = original_success
        did.import_dbf = original_import


def test_field_names(tmp_dir):
    """字段名以文件头原始描述为准, 不会退化成 1、2、3"""
    print("\n[7] 字段名兜底")
    path = make_dbf(os.path.join(tmp_dir, 'names.dbf'), [('张三', 1.0)], 'cp936')
    check("正常文件按文件头读出字段名",
          [f['name'] for f in read_dbf_fields(path, codepage='cp936')] == ['NAME', 'AMT'],
          str([f['name'] for f in read_dbf_fields(path, codepage='cp936')]))

    import core.dbf_import as di

    class FakeTable:
        """模拟 dbf 库把字段名解析成位置序号"""

        field_names = ['1', '2']

        def structure(self):
            """返回字段定义串"""
            return ['1 C(40)', '2 N(10,2)']

        def close(self):
            """关闭表"""
            return None

    original_open = di._open_dbf
    di._open_dbf = lambda p, cp=None: FakeTable()
    try:
        fields = read_dbf_fields(path, codepage='cp936')
        check("dbf 库给出位置序号时改用文件头真实字段名",
              [f['name'] for f in fields] == ['NAME', 'AMT'],
              str([f['name'] for f in fields]))
    finally:
        di._open_dbf = original_open

    class EmptyNameTable(FakeTable):
        """模拟 dbf 库给出空字段名"""

        field_names = ['', '2']

    di._open_dbf = lambda p, cp=None: EmptyNameTable()
    try:
        fields = read_dbf_fields(path, codepage='cp936')
        check("空字段名用文件头真实字段名补齐",
              [f['name'] for f in fields] == ['NAME', 'AMT'],
              str([f['name'] for f in fields]))
    finally:
        di._open_dbf = original_open

    class DupTable(FakeTable):
        """模拟 dbf 库给出重复字段名"""

        field_names = ['NAME', 'NAME']

    di._open_dbf = lambda p, cp=None: DupTable()
    try:
        names = [f['name'] for f in read_dbf_fields(path, codepage='cp936')]
        check("重复字段名自动去重", len(set(names)) == len(names), str(names))
    finally:
        di._open_dbf = original_open


class FakeExportClient:
    """假导出客户端: 返回固定两行数据"""

    def count_rows(self, schema, table):
        """总行数"""
        return 2

    def get_columns(self, schema, table):
        """列定义"""
        return [{'name': 'ID', 'type': 'NUMBER(10)'},
                {'name': 'NAME', 'type': 'VARCHAR2(50)'}]

    def fetch_rows(self, schema, table, offset, limit):
        """分页数据"""
        rows = [(1, '测试中文'), (2, 'abc')] if offset == 0 else []
        return {'columns': self.get_columns(schema, table), 'rows': rows,
                'key_columns': [], 'key_values': [], 'total': 2, 'editable': False}


def read_dbf_file(path, codepage):
    """按指定编码读回 DBF 的字段名与数据

    参数:
        path: DBF 文件路径
        codepage: dbf 代码页名

    返回:
        tuple: (字段名列表, 行列表)
    """
    import dbf

    table = dbf.Table(path, codepage=codepage)
    table.open()
    try:
        names = list(table.field_names)
        rows = [list(record) for record in table]
    finally:
        table.close()
    return names, rows


def test_export_encoding(tmp_dir):
    """DBF 导出: 可选编码, 导出后按同一编码可正确读回"""
    print("\n[8] 导出编码")
    client = FakeExportClient()

    for codepage in ('cp936', 'utf8'):
        path = os.path.join(tmp_dir, f'export_{codepage}.dbf')
        ok, message = export_table(client, 'S', 'T', path, FORMAT_DBF,
                                   dbf_codepage=codepage)
        check(f"按 {codepage} 导出成功", ok, message)
        names, rows = read_dbf_file(path, codepage)
        check(f"按 {codepage} 导出字段名正确", names == ['ID', 'NAME'], str(names))
        check(f"按 {codepage} 导出的中文可读回",
              bool(rows) and rows[0][1].strip() == '测试中文', str(rows))

    default_path = os.path.join(tmp_dir, 'export_default.dbf')
    ok, message = export_table(client, 'S', 'T', default_path, FORMAT_DBF)
    check("未指定编码时默认按 GBK 导出", ok, message)
    names, rows = read_dbf_file(default_path, 'cp936')
    check("默认编码下中文可读回",
          bool(rows) and rows[0][1].strip() == '测试中文', str(rows))


def test_export_dialog():
    """导出对话框: DBF 有编码下拉框, Excel 没有"""
    print("\n[9] 导出对话框编码选择")
    _app = QApplication.instance() or QApplication(sys.argv)
    import ui.dbf_export_dialog as ded

    columns = FakeExportClient().get_columns('S', 'T')
    dialog = ded.TableExportDialog(columns, 'T', None, fmt=FORMAT_DBF)
    check("DBF 导出对话框有编码下拉框",
          hasattr(dialog, 'encoding_combo') and dialog.encoding_combo.count() == 5,
          str(dialog.encoding_combo.count() if hasattr(dialog, 'encoding_combo') else '无'))
    check("默认编码为 cp936", dialog.current_codepage() == 'cp936',
          str(dialog.current_codepage()))
    dialog.encoding_combo.setCurrentIndex(dialog.encoding_combo.findData('utf8'))
    check("切换后取到所选编码", dialog.current_codepage() == 'utf8',
          str(dialog.current_codepage()))
    dialog.close()

    xlsx = ded.TableExportDialog(columns, 'T', None, fmt=FORMAT_XLSX)
    check("Excel 导出不显示编码下拉框", not hasattr(xlsx, 'encoding_combo'))
    xlsx.close()


def test_columns_fallback():
    """列名兜底: 数据字典查不到时用游标描述, 表头不会变成数字"""
    print("\n[10] 列名兜底")
    from core.db_client import BaseClient

    class FakeClient(BaseClient):
        """模拟数据字典查不到列的表"""

        def __init__(self):
            self.connection = None

        def get_columns(self, schema, table):
            """数据字典查询返回空"""
            return []

        def describe_columns(self, schema, table):
            """游标描述能拿到真实列名"""
            return [{'name': 'DCDM', 'type': '', 'nullable': True},
                    {'name': 'DCMC', 'type': '', 'nullable': True}]

    columns = FakeClient()._columns_with_fallback('S', 'T')
    check("数据字典为空时用游标描述兜底",
          [c['name'] for c in columns] == ['DCDM', 'DCMC'], str(columns))

    class EmptyClient(FakeClient):
        """兜底也拿不到列"""

        def describe_columns(self, schema, table):
            """返回空列表"""
            return []

    check("兜底也拿不到列时返回空列表",
          EmptyClient()._columns_with_fallback('S', 'T') == [])


def main():
    """运行全部用例"""
    _app = QApplication.instance() or QApplication(sys.argv)

    with tempfile.TemporaryDirectory() as tmp_dir:
        test_detect(tmp_dir)
        test_read(tmp_dir)
        test_chinese_field_names(tmp_dir)
        test_big5_manual(tmp_dir)
        test_import(tmp_dir)
        test_dialog(tmp_dir)
        test_field_names(tmp_dir)
        test_export_encoding(tmp_dir)
        test_export_dialog()
        test_columns_fallback()

    print("\n" + "=" * 50)
    print(f"共 {TOTAL} 项, 通过 {TOTAL - len(FAILED)} 项, 失败 {len(FAILED)} 项")
    if FAILED:
        print("失败用例: " + "，".join(FAILED))
        return 1
    print("全部通过")
    return 0


if __name__ == '__main__':
    sys.exit(main())
