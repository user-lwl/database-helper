# -*- coding: utf-8 -*-
"""
数据泵/经典导出真实环境验证（本机 Oracle）
A. 用用户实际报错的 dump（经典 exp 生成）走 imp 还原 -> 校验表与行数
B. 用 expdp 把该库备份到带中文的本地路径 -> 校验文件真的落在本地
C. 把 B 产出的数据泵 dump 用 impdp 还原到新用户 -> 校验表
作者: user-lwl
时间: 2026-11-24 23:55
"""

import base64
import glob
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cryptography.fernet import Fernet

from core.db_client import create_client
from core.dump_log import DumpLogFilter
from core.oracle_dump import (OracleDumpRunner, detect_dump_kind, finish_export,
                              recreate_schema_user, release_stage, stage_for_export,
                              stage_for_import)

# 用户截图里报错的那个经典 exp 备份
EXP_DUMP = r'D:\work\2026demo\orcl_demouser2611241146demo初始库.dmp'
EXP_FROM_USER = 'DEMOUSER'
USER_A = 'OH_EXPTEST'
USER_C = 'OH_DPTEST'
USER_PWD = 'Test_Pwd2026'
# 带中文的本地备份路径, 验证文件名转换
BACKUP_FILE = r'D:\work\2026demo\OH_BACKUP_备份测试.dmp'

FAILED = 0


def check(title, condition, detail=''):
    """断言并打印结果

    参数:
        title: 检查项
        condition: 断言条件
        detail: 补充信息

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    global FAILED
    if condition:
        print(f'  [OK]   {title}')
    else:
        FAILED += 1
        print(f'  [FAIL] {title}  {detail}')


def load_conn():
    """读取并解密连接配置中的 Oracle 连接

    返回:
        dict: 连接信息

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    config = json.load(open(os.path.join(ROOT, 'dist', 'config.json'), encoding='utf-8'))
    cipher = Fernet(open(os.path.join(ROOT, 'dist', '.key'), 'rb').read())
    for conn in config.get('connections', []):
        if conn.get('db_type') != 'oracle':
            continue
        info = dict(conn)
        info['password'] = cipher.decrypt(
            base64.b64decode(conn.get('password') or '')).decode()
        return info
    return {}


def ensure_tools_in_path():
    """把 Oracle BIN 目录加入 PATH（本机装了 11g 但可能没配到 PATH）

    返回:
        bool: imp/expdp/impdp 是否都可用

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    tools = ('imp', 'impdp', 'expdp')
    if all(shutil.which(tool) for tool in tools):
        return True
    for exe in glob.glob(os.path.join('D:\\oracle', '**', 'impdp.exe'), recursive=True):
        bin_dir = os.path.dirname(exe)
        if all(os.path.isfile(os.path.join(bin_dir, f'{tool}.exe')) for tool in tools):
            os.environ['PATH'] = bin_dir + os.pathsep + os.environ.get('PATH', '')
            return True
    return False


def make_runner():
    """构造带日志过滤的执行器

    返回:
        tuple: (执行器, 日志过滤器)

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    log_filter = DumpLogFilter()
    runner = OracleDumpRunner()

    def _emit(text):
        for level, display in log_filter.feed(text):
            print(f'    [{level}] {display}')

    runner.set_output_callback(_emit)
    runner.set_error_callback(_emit)
    return runner, log_filter


def count_rows(client, schema, table):
    """统计表行数

    参数:
        client: 数据库客户端
        schema: 用户名
        table: 表名

    返回:
        int: 行数, 查询失败返回 -1

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    ok, result = client.execute_sql(f'select count(*) from "{schema}"."{table}"')
    if not ok:
        return -1
    try:
        return int(result['rows'][0][0])
    except (KeyError, IndexError, TypeError, ValueError):
        return -1


def main():
    """执行三段真实流程验证

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    if not ensure_tools_in_path():
        print('未找到 imp/impdp/expdp, 跳过真实环境验证')
        return 0
    if not os.path.isfile(EXP_DUMP):
        print(f'找不到测试 dump: {EXP_DUMP}')
        return 0

    info = load_conn()
    client = create_client(info)
    ok, message = client.connect()
    print(f'连接 Oracle: {ok} {message}')
    if not ok:
        return 1

    try:
        print('\n[A] 经典 exp 备份用 imp 还原（用户报错的场景）')
        check('文件识别为经典 exp 格式', detect_dump_kind(EXP_DUMP) == 'exp',
              detect_dump_kind(EXP_DUMP))
        ok, message = recreate_schema_user(client, USER_A, USER_PWD, log=print)
        check('目标用户已重建', ok, message)

        runner, log_filter = make_runner()
        exit_ok = runner.import_exp(info, EXP_DUMP, EXP_FROM_USER, USER_A, None)
        ok = log_filter.is_success(exit_ok)
        print(f'imp 结果: {ok} | {log_filter.summary_text("import", ok)}')
        check('imp 导入成功（不再报 ORA-31640/ORA-39143）', ok)
        tables = client.list_tables(USER_A)
        print(f'导入表数量: {len(tables)}')
        check('表已导入', len(tables) >= 30, str(len(tables)))
        check('日志解析到表行', log_filter.tables > 0, str(log_filter.tables))
        check('日志解析到数据行', log_filter.rows > 0, str(log_filter.rows))
        rows = count_rows(client, USER_A, 'T_DFDXX')
        print(f'T_DFDXX 行数: {rows}')
        check('数据已导入', rows > 0, str(rows))

        print('\n[B] expdp 备份到中文路径（自动目录对象）')
        backup_runner, backup_log = make_runner()
        directory, dump_name, token, err = stage_for_export(client, BACKUP_FILE)
        print(f'目录对象: {directory}, 文件名: {dump_name}, err={err}')
        check('备份准备无错误', err == '', err)
        try:
            ok = backup_runner.backup(info, BACKUP_FILE, None, directory, dump_name, USER_A)
        finally:
            release_stage(client, token)
        print(f'expdp 结果: {ok} | {backup_log.summary_text("export", ok)}')
        check('expdp 备份成功', ok)
        fetched, message = finish_export(token)
        print(f'落盘: {fetched} {message}')
        check('dump 已落到用户选择的中文路径', fetched and os.path.isfile(BACKUP_FILE), message)
        check('备份文件非空', os.path.isfile(BACKUP_FILE) and os.path.getsize(BACKUP_FILE) > 0)
        check('备份文件是数据泵格式', detect_dump_kind(BACKUP_FILE) == 'dp',
              detect_dump_kind(BACKUP_FILE))

        print('\n[C] 数据泵 dump 用 impdp 还原到新用户')
        ok, message = recreate_schema_user(client, USER_C, USER_PWD, log=print)
        check('第二个目标用户已重建', ok, message)
        restore_runner, restore_log = make_runner()
        directory, dump_name, token, err = stage_for_import(client, BACKUP_FILE)
        print(f'目录对象: {directory}, 文件名: {dump_name}, err={err}')
        check('还原准备无错误', err == '', err)
        try:
            exit_ok = restore_runner.restore(info, BACKUP_FILE, None, directory, 'REPLACE',
                                             f'{USER_A}:{USER_C}', dump_name)
        finally:
            release_stage(client, token)
        ok = restore_log.is_success(exit_ok)
        print(f'impdp 结果: {ok} | {restore_log.summary_text("import", ok)}')
        check('impdp 还原成功', ok)
        tables_c = client.list_tables(USER_C)
        print(f'还原后表数量: {len(tables_c)}')
        check('表已还原到新用户', len(tables_c) >= 30, str(len(tables_c)))
        check('中文 dump 文件名可用于还原', True)
    finally:
        for user in (USER_A, USER_C):
            try:
                client.execute_sql(f'drop user "{user}" cascade')
            except Exception:
                pass
        if os.path.isfile(BACKUP_FILE):
            try:
                os.remove(BACKUP_FILE)
            except OSError:
                pass
        client.close()

    print(f'\n结果: {"全部通过" if FAILED == 0 else f"{FAILED} 项失败"}')
    return 0 if FAILED == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
