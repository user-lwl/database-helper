# -*- coding: utf-8 -*-
"""
全流程端到端测试

覆盖真实数据库上的完整链路:
    0. 应用主窗口启动 / 关闭
    1. 连接、查询与元数据读取
    2. 表数据浏览（表页）
    3. 转储 SQL 文件（整库, 逐表日志与脚本内容）
    4. 导出表 XLSX / DBF 与 DBF 导入
    5. 经典 exp 备份
    6. imp 还原到目标用户
    7. 运行 SQL 文件还原
    8. 定时任务配置与执行
    9. 清理临时用户与文件

连接信息优先取 dist/config.json（exe 运行目录）, 其次取项目根目录 config.json;
密码使用同目录 .key 解密。没有可用连接时输出提示并跳过真实库部分。

作者: user-lwl
时间: 2026-11-27 21:10
"""

import base64
import glob
import json
import os
import re
import sys
import tempfile
import traceback
from datetime import datetime
from unittest.mock import patch

# 无界面环境跑 GUI: 必须在导入 PyQt5 之前设置
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

import ui.backup_dialog as bd
from core.db_client import create_client
from core.dbf_import import import_dbf, read_dbf_fields
from core.export_naming import build_export_path
from core.exporter import (FORMAT_DBF, FORMAT_XLSX, export_table,
                           suggest_dbf_fields)
from core.oracle_dump import OracleDumpRunner
from core.sql_backup import backup_database, restore_from_script
from core.task_executor import execute_backup_task
from ui.table_tab import TableTab
from ui.task_dialog import TaskDialog

app = QApplication.instance() or QApplication(sys.argv)

RESULTS = []

# 测试用户密码: 仅用于临时用户, 用完即删
TEST_PASSWORD = 'Test_Pwd#2026'


def check(name, cond, detail=''):
    """记录单条断言结果

    参数:
        name: 断言名称
        cond: 断言结果
        detail: 失败时的补充信息
    """
    ok = bool(cond)
    RESULTS.append((name, ok))
    print(('  [OK]   ' if ok else '  [FAIL] ') + name +
          ('' if ok or not detail else f' -> {detail}'))


def section(title):
    """打印分节标题

    参数:
        title: 分节名称
    """
    print(f'\n----- {title} -----')


def wait_until(func, timeout=30000, step=100):
    """在超时前反复处理事件直到条件成立

    参数:
        func: 无参判断函数
        timeout: 超时毫秒数
        step: 每轮等待毫秒数

    返回:
        bool: 是否在超时前满足条件
    """
    waited = 0
    while waited < timeout:
        QApplication.processEvents()
        try:
            if func():
                return True
        except Exception:
            pass
        QTest.qWait(step)
        waited += step
    return False


def quiet_dialogs():
    """屏蔽执行结束后的模态提示框

    离屏环境弹出 success/warning 消息框会触发 Qt 异常, 自动化测试只校验日志与结果。
    """
    return patch.multiple(
        bd,
        success=lambda *a, **k: None,
        warning=lambda *a, **k: None,
        show_error=lambda *a, **k: None,
    )


def load_connection():
    """读取并解密测试连接

    返回:
        dict: 连接信息; 不可用时返回 None
    """
    candidates = [
        os.path.join(ROOT, 'dist', 'config.json'),
        os.path.join(ROOT, 'config.json'),
    ]
    for cfg_path in candidates:
        if not os.path.exists(cfg_path):
            continue
        try:
            with open(cfg_path, encoding='utf-8') as f:
                config = json.load(f)
        except Exception:
            continue
        connections = config.get('connections') or []
        if not connections:
            continue
        conn = dict(connections[0])
        if conn.get('password'):
            try:
                from cryptography.fernet import Fernet
                key_path = os.path.join(os.path.dirname(cfg_path), '.key')
                with open(key_path, 'rb') as f:
                    key = f.read()
                conn['password'] = Fernet(key).decrypt(
                    base64.b64decode(conn['password'])).decode()
            except Exception:
                continue
        conn.setdefault('db_type', 'oracle')
        return conn
    return None


def pick_schema(client):
    """选择测试用的 Schema: 优先 AAA, 否则取表最多的普通用户

    参数:
        client: 已连接的客户端

    返回:
        str: Schema 名; 找不到返回空串
    """
    preferred = os.environ.get('OH_TEST_SCHEMA', 'AAA')
    schemas = client.list_schemas()
    if preferred in schemas:
        return preferred

    best, best_count = '', 0
    for name in schemas:
        try:
            count = len(client.list_tables(name))
        except Exception:
            continue
        if count > best_count:
            best, best_count = name, count
    return best


def test_app_startup():
    """应用主窗口能够启动并正常关闭"""
    section('0. 主窗口启动')
    from ui.main_window import MainWindow

    window = MainWindow()
    try:
        window.show()
        visible = wait_until(lambda: window.isVisible(), 5000)
        check('主窗口可启动', visible)
        check('主窗口有连接树', hasattr(window, 'tree'))
        check('任务调度器随主窗口启动', window.scheduler.is_running())
    finally:
        window.close()
        QTest.qWait(200)
    check('关闭主窗口后调度器停止', not window.scheduler.is_running())


def test_connection(client, conn):
    """连接与元数据读取

    参数:
        client: 已连接的客户端
        conn: 连接信息

    返回:
        tuple: (schema, 表列表)
    """
    section('1. 连接、查询与元数据')
    check('1.1 连接目标数据库', client.is_connected(),
          f"{conn.get('host')}:{conn.get('port')}/"
          f"{conn.get('sid') or conn.get('database')}")

    ok, result = client.execute_sql('SELECT 1 FROM DUAL')
    check('1.2 执行查询', ok and result.get('rows') == [[1]], str(result)[:120])

    schemas = client.list_schemas()
    check('1.3 读取 Schema 列表', len(schemas) > 0, f'{len(schemas)} 个')

    schema = pick_schema(client)
    tables = client.list_tables(schema) if schema else []
    check('1.4 读取表列表', schema != '' and len(tables) > 0,
          f'{schema}: {len(tables)} 张表')

    if tables:
        columns = client.get_columns(schema, tables[0])
        check('1.5 读取字段结构', len(columns) > 0,
              f'{tables[0]}: {len(columns)} 个字段')
    return schema, tables


def test_table_browsing(client, schema, table, expected_rows):
    """表页加载真实数据并正确分页

    参数:
        client: 客户端
        schema: 库名
        table: 表名
        expected_rows: 期望总行数
    """
    section('2. 表数据浏览')
    from utils.config_manager import ConfigManager

    tab = TableTab(client, schema, table, ConfigManager())
    tab.show()
    try:
        loaded = wait_until(
            lambda: tab.total_rows == expected_rows and
            (expected_rows == 0 or tab.model.rowCount() > 0), 15000)
        check('2.1 表页加载数据', loaded,
              f'总行数 {tab.total_rows}, 已显示 {tab.model.rowCount()}')
        check('2.2 总行数与数据库一致', tab.total_rows == expected_rows,
              f'{tab.total_rows} vs {expected_rows}')

        page = client.fetch_rows(schema, table, 0, 5)
        check('2.3 分页接口返回正确', page['total'] == expected_rows and
              len(page['rows']) <= 5,
              f"total={page['total']}, rows={len(page['rows'])}")
    finally:
        tab.close()


def test_sql_dump(client, conn, schema, tables, row_counts, tmp):
    """转储整库 SQL: 逐表日志、文件内容与命名规则

    参数:
        client: 客户端
        conn: 连接信息
        schema: 库名
        tables: 表列表
        row_counts: {表名: 行数}
        tmp: 输出目录
    """
    section('3. 转储 SQL 文件')
    # 完成后的模态提示框在离屏环境会触发 Qt 异常, 测试只校验日志与文件
    patches = quiet_dialogs()
    patches.start()
    dialog = bd.BackupDialog(conn, client, force_method='sql')
    # 避免测试污染用户配置
    dialog.config_manager.save_backup_output_dir = lambda *a, **k: None
    dialog.show()
    try:
        loaded = wait_until(
            lambda: schema in [dialog.schema_combo.itemText(i)
                               for i in range(dialog.schema_combo.count())], 15000)
        check('3.1 库列表加载完成', loaded,
              f'{dialog.schema_combo.count()} 项')

        dialog.schema_combo.setCurrentText(schema)
        dialog.output_row.set_directory(tmp)
        dialog.start_backup()
        finished = wait_until(lambda: not dialog._running, 300000)
        check('3.2 转储执行完成', finished)

        log_text = dialog.log_text.toPlainText()
        table_logs = log_text.count('备份表 ')
        check('3.3 日志逐表记录', table_logs == len(tables),
              f'{table_logs} 条 / {len(tables)} 张表')
        missing = [name for name in tables if name not in log_text]
        check('3.4 日志包含全部表名', not missing, f'缺少 {missing[:5]}')
        check('3.5 日志有完成提示', '备份完成' in log_text, log_text[-120:])
    finally:
        dialog.close()
        patches.stop()

    files = glob.glob(os.path.join(tmp, f'{schema}_*.sql'))
    check('3.6 生成脚本文件', len(files) == 1, str(files))
    if not files:
        return None

    path = files[0]
    name = os.path.basename(path)
    pattern = rf'^{re.escape(schema)}_\d{{14}}\.sql$'
    check('3.7 文件名符合命名规则', re.match(pattern, name) is not None, name)
    check('3.8 脚本文件非空', os.path.getsize(path) > 0,
          f'{os.path.getsize(path)} 字节')

    with open(path, encoding='utf-8') as f:
        script = f.read()
    create_count = script.count('CREATE TABLE')
    check('3.9 每张表都有建表语句', create_count == len(tables),
          f'{create_count} vs {len(tables)}')
    insert_count = script.count('INSERT INTO ')
    expected_inserts = sum(row_counts.values())
    check('3.10 数据行全部写入脚本', insert_count == expected_inserts,
          f'{insert_count} vs {expected_inserts}')
    return path


def test_exports(client, schema, data_table, rows, empty_table, tmp, import_schema):
    """导出 XLSX / DBF 并回导 DBF

    参数:
        client: 客户端
        schema: 源库名
        data_table: 有数据的表
        rows: 该表行数
        empty_table: 空表名（可为空串）
        tmp: 输出目录
        import_schema: DBF 回导目标用户（可为空, 为空则跳过回导）
    """
    section('4. 导出表 XLSX / DBF')

    xlsx_path = os.path.join(tmp, 'flow_test.xlsx')
    ok, message = export_table(client, schema, data_table, xlsx_path, FORMAT_XLSX)
    check('4.1 导出 XLSX', ok, message)
    if ok:
        from openpyxl import load_workbook
        workbook = load_workbook(xlsx_path, read_only=True)
        sheet = workbook.active
        header = [cell.value for cell in next(sheet.iter_rows(min_row=1, max_row=1))]
        xlsx_rows = sum(1 for _ in sheet.iter_rows(min_row=2))
        workbook.close()
        check('4.2 XLSX 数据行数正确', xlsx_rows == rows,
              f'{xlsx_rows} vs {rows}')
        columns = [col['name'] for col in client.get_columns(schema, data_table)]
        check('4.3 XLSX 表头与字段一致', header == columns, str(header[:6]))

    if empty_table:
        empty_xlsx = os.path.join(tmp, 'flow_empty.xlsx')
        ok, message = export_table(client, schema, empty_table,
                                   empty_xlsx, FORMAT_XLSX)
        check('4.4 空表可导出表头', ok, message)
        if ok:
            from openpyxl import load_workbook
            workbook = load_workbook(empty_xlsx, read_only=True)
            sheet = workbook.active
            empty_header = [cell.value for cell in
                            next(sheet.iter_rows(min_row=1, max_row=1))]
            empty_rows = sum(1 for _ in sheet.iter_rows(min_row=2))
            workbook.close()
            check('4.5 空表只有表头', empty_rows == 0 and any(empty_header),
                  f'{empty_rows} 行数据, 表头 {empty_header[:3]}')

    dbf_path = os.path.join(tmp, 'flow_test.dbf')
    fields = suggest_dbf_fields(client.get_columns(schema, data_table))
    ok, message = export_table(client, schema, data_table, dbf_path,
                               FORMAT_DBF, dbf_fields=fields)
    check('4.6 导出 DBF', ok, message)
    if not ok:
        return

    import dbf
    table = dbf.Table(dbf_path)
    table.open()
    try:
        dbf_rows = len(table)
        dbf_fields = list(table.field_names)
    finally:
        table.close()
    check('4.7 DBF 记录数正确', dbf_rows == rows, f'{dbf_rows} vs {rows}')
    check('4.8 DBF 字段与配置一致', len(dbf_fields) == len(fields),
          f'{len(dbf_fields)} vs {len(fields)}')

    if not import_schema:
        return
    target_fields = read_dbf_fields(dbf_path)
    ok, message = import_dbf(client, import_schema, 'T_DBF_IMPORT',
                             target_fields, dbf_path)
    check('4.9 DBF 导入到数据库', ok, message)
    if ok:
        imported = client.count_rows(import_schema, 'T_DBF_IMPORT')
        check('4.10 导入行数正确', imported == rows, f'{imported} vs {rows}')


def test_exp_backup(conn, client, schema, tmp):
    """通过备份对话框执行经典 exp 备份

    参数:
        conn: 连接信息
        client: 客户端
        schema: 要备份的 Schema
        tmp: 输出目录
    """
    section('5. 经典 exp 备份')
    patches = quiet_dialogs()
    patches.start()
    dialog = bd.BackupDialog(conn, client)
    dialog.config_manager.save_backup_output_dir = lambda *a, **k: None
    dialog.show()
    try:
        loaded = wait_until(
            lambda: schema in [dialog.schema_combo.itemText(i)
                               for i in range(dialog.schema_combo.count())], 15000)
        check('5.1 库列表加载完成', loaded)
        index = dialog.method_combo.findData('exp')
        check('5.2 本机 exp 可用', index >= 0,
              str([dialog.method_combo.itemData(i)
                   for i in range(dialog.method_combo.count())]))
        if index < 0:
            return None

        dialog.method_combo.setCurrentIndex(index)
        dialog.schema_combo.setCurrentText(schema)
        dialog.output_row.set_directory(tmp)
        dialog.start_backup()
        finished = wait_until(lambda: not dialog._running, 300000)
        check('5.3 备份执行完成', finished)
        log_text = dialog.log_text.toPlainText()
        check('5.4 日志有输出文件与完成提示',
              '输出文件' in log_text and
              ('备份完成' in log_text or '导出完成' in log_text),
              log_text[-160:])
    finally:
        dialog.close()
        patches.stop()

    files = glob.glob(os.path.join(tmp, f'{schema}_*.dmp'))
    check('5.5 生成 dmp 文件', len(files) == 1, str(files))
    if not files:
        return None
    path = files[0]
    check('5.6 dmp 文件非空', os.path.getsize(path) > 0,
          f'{os.path.getsize(path)} 字节')
    check('5.7 dmp 文件名符合命名规则',
          re.match(rf'^{re.escape(schema)}_\d{{14}}\.dmp$',
                   os.path.basename(path)) is not None,
          os.path.basename(path))
    return path


def test_restore_imp(conn, client, src_schema, dst_schema, tmp):
    """用 exp 生成的 dmp 通过 imp 还原到目标用户

    参数:
        conn: 管理员连接信息
        client: 客户端
        src_schema: 源用户
        dst_schema: 目标用户
        tmp: 输出目录
    """
    section('6. imp 还原')
    dump = glob.glob(os.path.join(tmp, f'{src_schema}_*.dmp'))
    dump = dump[0] if dump else build_export_path(tmp, src_schema, '.dmp', '还原源')
    if not os.path.isfile(dump):
        ok = OracleDumpRunner().export_exp(
            dict(conn, username=src_schema, password=TEST_PASSWORD),
            dump, owner=src_schema)
        check('6.1 生成还原用 dmp', ok and os.path.isfile(dump), dump)
        if not ok:
            return

    runner = OracleDumpRunner()
    ok = runner.import_exp(conn, dump, from_user=src_schema, to_user=dst_schema)
    check('6.2 imp 执行成功', ok, 'imp 命令返回失败')
    tables = client.list_tables(dst_schema)
    check('6.3 目标用户下表已创建', 'T_DEMO' in tables, str(tables))
    if 'T_DEMO' in tables:
        restored = client.count_rows(dst_schema, 'T_DEMO')
        check('6.4 还原数据行数正确', restored == 3, f'{restored} vs 3')


def test_run_sql_script(client, src_schema, tmp):
    """运行 SQL 文件: 生成脚本后按覆盖模式重新执行

    参数:
        client: 客户端
        src_schema: 源用户
        tmp: 输出目录
    """
    section('7. 运行 SQL 文件')
    script = build_export_path(tmp, src_schema, '.sql', '脚本还原')
    ok, message, path = backup_database(client, src_schema, None, script)
    check('7.1 生成 SQL 脚本', ok, message)

    ok, message = restore_from_script(client, script, mode='overwrite')
    check('7.2 脚本执行成功', ok, message)
    check('7.3 执行后数据完整',
          client.count_rows(src_schema, 'T_DEMO') == 3,
          str(client.count_rows(src_schema, 'T_DEMO')))


def test_scheduled_task(conn, client, schema, tmp):
    """定时任务: 界面配置 -> 任务信息 -> 立即执行 -> 文件命名

    参数:
        conn: 连接信息
        client: 客户端
        schema: 备份的 Schema
        tmp: 输出目录
    """
    section('8. 定时任务')
    dialog = TaskDialog(conn, None, client=client)
    dialog.show()
    try:
        loaded = wait_until(
            lambda: schema in [dialog.schema_combo.itemText(i)
                               for i in range(dialog.schema_combo.count())], 15000)
        check('8.1 任务对话框加载库列表', loaded)

        dialog.schema_combo.setCurrentText(schema)
        index = dialog.method_combo.findData('exp')
        if index < 0:
            check('8.2 定时任务使用 exp 方式', False, '本机 exp 不可用')
            return
        dialog.method_combo.setCurrentIndex(index)
        dialog.output_row.set_directory(tmp)
        dialog.output_row.set_note('全流程')
        task = dialog.get_task_info()

        check('8.2 任务保存输出目录', task.get('output_dir') == tmp,
              str(task.get('output_dir')))
        check('8.3 任务保存文件名注释', task.get('file_note') == '全流程',
              str(task.get('file_note')))
        check('8.4 计划表达式有效', str(task.get('schedule', '')).startswith('once:'),
              str(task.get('schedule')))
        check('8.5 示例文件名带注释',
              '全流程' in os.path.basename(task.get('backup_file', '')),
              str(task.get('backup_file')))
    finally:
        dialog.close()

    from utils.scheduler import TaskScheduler
    trigger = None
    try:
        trigger = TaskScheduler().build_trigger(task.get('schedule', ''))
    except Exception as e:
        check('8.6 计划可被调度器解析', False, repr(e))
    check('8.6 计划可被调度器解析', trigger is not None, str(trigger))

    # 前一步刚重建过表, Oracle 11g 的 exp 立刻读取可能报 ORA-01466(表定义已更改),
    # 稍等几秒让数据字典时间戳稳定后再执行, 避免把数据库时序问题误判为程序缺陷
    QTest.qWait(4000)

    try:
        execute_backup_task(task)
        check('8.7 定时任务执行成功', True)
    except Exception as e:
        check('8.7 定时任务执行成功', False, repr(e))

    files = glob.glob(os.path.join(tmp, f'{schema}_*_全流程.dmp'))
    check('8.8 生成带注释的备份文件', len(files) == 1, str(files))
    if files:
        name = os.path.basename(files[0])
        check('8.9 文件名 = 库名_时间戳_注释.dmp',
              re.match(rf'^{re.escape(schema)}_\d{{14}}_全流程\.dmp$', name)
              is not None, name)
        check('8.10 备份文件非空', os.path.getsize(files[0]) > 0,
              f'{os.path.getsize(files[0])} 字节')


def cleanup_users(client, schemas):
    """删除测试用户

    参数:
        client: 客户端
        schemas: 待删除的用户名列表
    """
    section('9. 清理测试对象')
    for name in schemas:
        if not name:
            continue
        ok, message = client.drop_user(name, cascade=True)
        check(f'9.1 删除测试用户 {name}', ok, message)
    remaining = client.list_schemas()
    left = [name for name in schemas if name and name in remaining]
    check('9.2 测试用户已清理干净', not left, str(left))


def prepare_users(client):
    """创建测试用户并写入演示数据

    参数:
        client: 客户端

    返回:
        tuple: (源用户, 目标用户)
    """
    section('1.5 创建临时测试用户')
    stamp = datetime.now().strftime('%m%d%H%M%S')
    src = f'OHF_SRC_{stamp}'
    dst = f'OHF_DST_{stamp}'
    permanent, temporary = client.get_default_tablespaces()

    created = []
    for name in (src, dst):
        ok, message = client.create_user(name, TEST_PASSWORD, permanent,
                                         temporary, ['CONNECT', 'RESOURCE'])
        check(f'1.6 创建测试用户 {name}', ok, message)
        if ok:
            created.append(name)
    if len(created) != 2:
        return '', ''

    columns = [
        {'name': 'ID', 'type': 'N', 'length': 10, 'decimal': 0},
        {'name': 'NAME', 'type': 'C', 'length': 50, 'decimal': 0},
    ]
    ok, message = client.create_table(src, 'T_DEMO', columns)
    check('1.7 在测试用户下建表', ok, message)
    if not ok:
        return src, dst

    ok, message = client.insert_rows(
        src, 'T_DEMO', columns,
        [[1, '第一条'], [2, '第二条'], [3, '第三条']])
    check('1.8 写入演示数据', ok, message)
    check('1.9 演示数据行数正确',
          client.count_rows(src, 'T_DEMO') == 3,
          str(client.count_rows(src, 'T_DEMO')))
    return src, dst


def main():
    """执行全部流程

    返回:
        int: 进程退出码（0 表示全部通过）
    """
    print('=' * 64)
    print('Database Helper 全流程端到端测试')
    print('=' * 64)

    conn = load_connection()
    if not conn:
        print('未找到可用连接配置（dist/config.json 或 config.json），跳过真实库测试')
        return 0

    test_app_startup()

    client = create_client(conn)
    ok, message = client.connect()
    tmp = tempfile.mkdtemp(prefix='oh_full_flow_')
    src_schema = dst_schema = ''
    try:
        check('1.0 连接数据库', ok, message)
        if not ok:
            return 1

        schema, tables = test_connection(client, conn)
        if not tables:
            print('没有可用的业务表, 终止后续真实库流程')
            check('1.6 存在可测试的业务表', False, f'{schema} 下没有表')
            return 1

        row_counts = {}
        for name in tables:
            try:
                row_counts[name] = client.count_rows(schema, name)
            except Exception:
                row_counts[name] = 0
        total_rows = sum(row_counts.values())
        data_table = max(row_counts, key=row_counts.get)
        empty_tables = [name for name, count in row_counts.items() if count == 0]
        empty_table = empty_tables[0] if empty_tables else ''
        print(f'      目标 Schema={schema}, 表={len(tables)}, 数据行={total_rows}, '
              f'测试用表={data_table}({row_counts[data_table]} 行)')

        test_table_browsing(client, schema, data_table, row_counts[data_table])

        src_schema, dst_schema = prepare_users(client)

        test_sql_dump(client, conn, schema, tables, row_counts, tmp)
        test_exports(client, schema, data_table, row_counts[data_table],
                     empty_table, tmp, src_schema)
        test_exp_backup(conn, client, src_schema, tmp)
        test_restore_imp(conn, client, src_schema, dst_schema, tmp)
        test_run_sql_script(client, src_schema, tmp)
        test_scheduled_task(conn, client, src_schema, tmp)
    except Exception:
        traceback.print_exc()
        check('全流程无异常中断', False, 'see traceback above')
    finally:
        if dst_schema or src_schema:
            try:
                cleanup_users(client, [dst_schema, src_schema])
            except Exception:
                traceback.print_exc()
        try:
            client.close()
        except Exception:
            pass

    failed = [name for name, ok in RESULTS if not ok]
    if failed:
        print(f'\n测试文件目录（便于排查）: {tmp}')
    else:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    print('\n' + '=' * 64)
    print(f'共 {len(RESULTS)} 项, 通过 {len(RESULTS) - len(failed)} 项, '
          f'失败 {len(failed)} 项')
    if failed:
        for name in failed:
            print('  失败: ' + name)
        print('结果: 存在失败')
        return 1
    print('结果: 全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
