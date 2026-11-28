# -*- coding: utf-8 -*-
"""
数据泵/经典导出支撑逻辑的单元测试
覆盖: dump 格式识别、文件名安全化、临时目录对象准备与清理、备份取回、
输出日志友好化、命令密码打码。不依赖真实数据库。
作者: user-lwl
时间: 2026-11-24 23:55
"""

import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.command_executor import CommandExecutor
from core.dump_log import DumpLogFilter, object_kind
from core.oracle_dump import (DEFAULT_DIRECTORY, TEMP_DIRECTORY, ascii_dump_name,
                              create_schema_user, detect_dump_kind, finish_export,
                              has_user_admin_privilege, is_local_host, release_stage,
                              server_directory_path, stage_for_export, stage_for_import,
                              user_exists)

PASSED = 0
FAILED = 0


def check(title, condition, detail=''):
    """断言并打印结果

    参数:
        title: 检查项
        condition: 断言条件
        detail: 失败时补充的信息

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    global PASSED, FAILED
    if condition:
        PASSED += 1
        print(f'  [OK]   {title}')
    else:
        FAILED += 1
        print(f'  [FAIL] {title}  {detail}')


class FakeDbaClient:
    """模拟有 DBA 权限的客户端: 支持目录对象查询与 create/drop directory"""

    def __init__(self, server_dir='', allow_create=True):
        self.server_dir = server_dir
        self.allow_create = allow_create
        self.created = {}
        self.sql_log = []

    def list_directories(self):
        """返回目录对象列表"""
        if not self.server_dir:
            return []
        return [{'name': DEFAULT_DIRECTORY, 'path': self.server_dir}]

    def execute_sql(self, sql):
        """模拟 create/drop directory 语句

        参数:
            sql: SQL 语句

        返回:
            tuple: (是否成功, 结果字典或错误信息)
        """
        self.sql_log.append(sql)
        text = str(sql).strip()
        lower = text.lower()
        if lower.startswith('create or replace directory'):
            if not self.allow_create:
                return False, 'ORA-01031: 权限不足'
            name = text.split('"')[1]
            path = text.split("'")[1] if "'" in text else ''
            self.created[name] = path
            return True, {'columns': [], 'rows': [], 'rowcount': 0, 'is_select': False}
        if lower.startswith('drop directory'):
            name = text.split('"')[1]
            self.created.pop(name, None)
            return True, {'columns': [], 'rows': [], 'rowcount': 0, 'is_select': False}
        return True, {'columns': [], 'rows': [], 'rowcount': 0, 'is_select': False}


def test_ascii_name():
    """文件名安全化: 中文名要变成纯 ASCII"""
    print('\n[1] dump 文件名安全化')
    name = ascii_dump_name('D:/work/orcl_demouser2611241146demo初始库.dmp')
    check('中文名被转成 ASCII', name == 'orcl_demouser2611241146.dmp', name)
    check('纯英文名保持不变', ascii_dump_name('/tmp/MSUSER_20261124.dmp') == 'MSUSER_20261124.dmp')
    check('空格名转为下划线', ascii_dump_name('a b.dmp') == 'a_b.dmp')
    check('只有中文时用默认前缀', ascii_dump_name('备份.dmp') == 'dbhelper.dmp',
          ascii_dump_name('备份.dmp'))


def test_detect_kind():
    """dump 格式识别: 经典 exp 与数据泵"""
    print('\n[2] dump 格式识别')
    tmp = tempfile.mkdtemp(prefix='oh_kind_')
    exp_file = os.path.join(tmp, 'a.dmp')
    with open(exp_file, 'wb') as f:
        f.write(b'\x03\x03TEXPORT:V11.02.00\nDSYSTEM\n')
    dp_file = os.path.join(tmp, 'b.dmp')
    with open(dp_file, 'wb') as f:
        f.write(b'\x01\x02\x03master table\x00')
    check('识别经典 exp 导出文件', detect_dump_kind(exp_file) == 'exp', detect_dump_kind(exp_file))
    check('识别数据泵文件', detect_dump_kind(dp_file) == 'dp', detect_dump_kind(dp_file))
    check('文件不存在返回 unknown',
          detect_dump_kind(os.path.join(tmp, 'none.dmp')) == 'unknown')
    for name in ('a.dmp', 'b.dmp'):
        os.remove(os.path.join(tmp, name))
    os.rmdir(tmp)


def test_local_host_and_remote():
    """本机/远程判断与远程库的准备策略"""
    print('\n[3.5] 本机与远程库处理')
    check('localhost/127.0.0.1 视为本机',
          is_local_host('localhost') and is_local_host('127.0.0.1') and is_local_host(''))
    check('远端 IP 不视为本机', not is_local_host('10.0.0.5'))

    tmp = tempfile.mkdtemp(prefix='oh_remote_')
    src = os.path.join(tmp, 'orcl_测试.dmp')
    with open(src, 'wb') as f:
        f.write(b'DMPDATA')

    client = FakeDbaClient(server_dir='D:/oracle/dpdump')
    directory, name, token, err = stage_for_import(client, src, allow_temp=False)
    check('远程库直接用 DATA_PUMP_DIR', directory == DEFAULT_DIRECTORY and err == '',
          f'{directory} {err}')
    check('远程库不复制文件', not any(token.get('files') or []), str(token.get('files')))
    check('远程库给出放置文件提示',
          'DATA_PUMP_DIR' in (token.get('warn') or ''), str(token))
    check('远程库不建临时目录对象', TEMP_DIRECTORY not in client.created, str(client.created))

    client2 = FakeDbaClient()
    directory2, _name2, token2, _err2 = stage_for_export(
        client2, os.path.join(tmp, '备份.dmp'), allow_temp=False)
    check('远程库备份走 DATA_PUMP_DIR', directory2 == DEFAULT_DIRECTORY, directory2)
    check('远程库备份不建目录对象', TEMP_DIRECTORY not in client2.created, str(client2.created))

    for base, _dirs, files in os.walk(tmp, topdown=False):
        for item in files:
            try:
                os.remove(os.path.join(base, item))
            except OSError:
                pass
        try:
            os.rmdir(base)
        except OSError:
            pass


def test_server_directory():
    """目录对象路径解析"""
    print('\n[3] 目录对象路径解析')
    client = FakeDbaClient(server_dir='D:/oracle/dpdump')
    check('解析到 DATA_PUMP_DIR',
          server_directory_path(client) == 'D:/oracle/dpdump', server_directory_path(client))
    check('大小写不敏感',
          server_directory_path(client, 'data_pump_dir') == 'D:/oracle/dpdump')
    check('没有目录对象返回空串', server_directory_path(FakeDbaClient()) == '')


def test_stage_import():
    """还原准备: 优先临时目录对象, 退化时复制到 DATA_PUMP_DIR"""
    print('\n[4] 还原准备 dump 文件')
    tmp = tempfile.mkdtemp(prefix='oh_imp_')
    dump_dir = os.path.join(tmp, '源目录')
    os.makedirs(dump_dir)
    src = os.path.join(dump_dir, 'orcl_demouser2611241146demo初始库.dmp')
    with open(src, 'wb') as f:
        f.write(b'DMPDATA')

    # ---------- 方案一: 建临时目录对象 ----------
    client = FakeDbaClient()
    directory, dump_name, token, err = stage_for_import(client, src)
    check('没有错误', err == '', err)
    check('使用临时目录对象', directory == TEMP_DIRECTORY, directory)
    check('目录对象指向 dump 所在目录',
          client.created.get(TEMP_DIRECTORY) == dump_dir, str(client.created))
    check('服务器端文件名为 ASCII', dump_name.isascii(), dump_name)
    staged_path = os.path.join(dump_dir, dump_name)
    check('中文名已复制成 ASCII 副本', os.path.isfile(staged_path), staged_path)

    release_stage(client, token)
    check('清理时删除目录对象', TEMP_DIRECTORY not in client.created, str(client.created))
    check('清理时删除临时副本', not os.path.isfile(staged_path))

    # ---------- 方案二: 无 DBA 权限, 复制到 DATA_PUMP_DIR ----------
    server_dir = os.path.join(tmp, 'dpdump')
    os.makedirs(server_dir)
    client2 = FakeDbaClient(server_dir=server_dir, allow_create=False)
    directory2, dump_name2, token2, err2 = stage_for_import(client2, src)
    check('退化到 DATA_PUMP_DIR', directory2 == DEFAULT_DIRECTORY, directory2)
    check('退化时无错误', err2 == '', err2)
    check('文件已复制到 DATA_PUMP_DIR', os.path.isfile(os.path.join(server_dir, dump_name2)))
    release_stage(client2, token2)
    check('退化方案的副本被清理', not os.path.isfile(os.path.join(server_dir, dump_name2)))

    # ---------- 文件不存在 ----------
    _d, _n, _t, err3 = stage_for_import(client, os.path.join(tmp, 'none.dmp'))
    check('文件不存在时报错', '找不到' in err3, err3)

    for base, _dirs, files in os.walk(tmp, topdown=False):
        for name in files:
            try:
                os.remove(os.path.join(base, name))
            except OSError:
                pass
        try:
            os.rmdir(base)
        except OSError:
            pass


def test_stage_export():
    """备份准备: 输出目录建目录对象, 完成后文件名还原成用户选择的名字"""
    print('\n[5] 备份准备与取回')
    tmp = tempfile.mkdtemp(prefix='oh_exp_')
    out = os.path.join(tmp, '备份结果.dmp')
    client = FakeDbaClient()

    directory, dump_name, token, err = stage_for_export(client, out)
    check('没有错误', err == '', err)
    check('使用临时目录对象', directory == TEMP_DIRECTORY, directory)
    check('服务器端文件名 ASCII', dump_name.isascii(), dump_name)
    check('目录对象指向输出目录', client.created.get(TEMP_DIRECTORY) == tmp, str(client.created))

    # 模拟 expdp 写出的文件（ASCII 名）
    server_path = token.get('server_path')
    with open(server_path, 'wb') as f:
        f.write(b'EXPORTDATA')
    ok, message = finish_export(token)
    check('取回成功', ok, message)
    check('文件名改回用户选择的名字', os.path.isfile(out), message)
    check('内容一致', open(out, 'rb').read() == b'EXPORTDATA')
    release_stage(client, token)
    check('清理目录对象', TEMP_DIRECTORY not in client.created)

    # 无 DBA 权限 -> 退化到 DATA_PUMP_DIR, 结束后从服务器目录取回
    server_dir = os.path.join(tmp, 'dpdump')
    os.makedirs(server_dir)
    client2 = FakeDbaClient(server_dir=server_dir, allow_create=False)
    out2 = os.path.join(tmp, 'sub', '备份2.dmp')
    directory2, dump_name2, token2, err2 = stage_for_export(client2, out2)
    check('退化到 DATA_PUMP_DIR', directory2 == DEFAULT_DIRECTORY and err2 == '',
          f'{directory2} {err2}')
    with open(os.path.join(server_dir, dump_name2), 'wb') as f:
        f.write(b'DPDATA')
    ok2, message2 = finish_export(token2)
    check('从服务器目录取回成功', ok2 and os.path.isfile(out2), message2)

    for base, _dirs, files in os.walk(tmp, topdown=False):
        for name in files:
            try:
                os.remove(os.path.join(base, name))
            except OSError:
                pass
        try:
            os.rmdir(base)
        except OSError:
            pass


def test_log_filter():
    """日志友好化: 噪音丢弃、表行翻译、错误保留、统计准确"""
    print('\n[6] 输出日志友好化')
    log_filter = DumpLogFilter()
    output = [
        ';;; ',
        '连接到: Oracle Database 11g Enterprise Edition Release 11.2.0.1.0 - 64bit Production',
        'With the Partitioning, OLAP, Data Mining and Real Application Testing options',
        '已成功加载/卸载了主表 "SYSTEM"."SYS_IMPORT_SCHEMA_01"',
        '启动 "SYSTEM"."SYS_IMPORT_SCHEMA_01":  SYSTEM/******** DIRECTORY=DATA_PUMP_DIR',
        '处理对象类型 SCHEMA_EXPORT/TABLE/TABLE',
        '处理对象类型 SCHEMA_EXPORT/TABLE/TABLE_DATA',
        # expdp/impdp 表名较长时会折行, 行数跑到下一行
        '. . 导入了 "AAA"."T_DEPT"                          5.007 KB',
        '      12 行',
        '. . 导入了 "AAA"."T_EMP"                           8.765 KB    1,234 行',
        '处理对象类型 SCHEMA_EXPORT/TABLE/CONSTRAINT/CONSTRAINT',
        '. . 导入了 "AAA"."PK_DEPT"',
        'ORA-31684: 对象类型 USER:"OLDUSER" 已存在',
        '作业 "SYSTEM"."SYS_IMPORT_SCHEMA_01" 已于 星期二 11月 24 23:29:04 2026 成功完成',
    ]
    shown = []
    for line in output:
        shown.extend(log_filter.feed(line))

    texts = [text for _level, text in shown]
    joined = '\n'.join(texts)

    check('表行翻译成中文（折行合并）', '导入表 AAA.T_DEPT  12 行' in texts, joined)
    check('千分位行数正确', '导入表 AAA.T_EMP  1,234 行' in texts, joined)
    check('纯行数行不重复展示', '12 行' not in texts, joined)
    check('约束行不展示', 'PK_DEPT' not in joined, joined)
    check('对象类型噪音被丢弃', '处理对象类型' not in joined, joined)
    check('连接横幅噪音被丢弃', 'With the Partitioning' not in joined, joined)
    check('用户已存在的 ORA-31684 被忽略', 'ORA-31684' not in joined, joined)
    check('表数量统计', log_filter.tables == 2, str(log_filter.tables))
    check('行数统计', log_filter.rows == 1246, str(log_filter.rows))
    check('没有真实错误', log_filter.errors == [], str(log_filter.errors))

    summary = log_filter.summary_text('import', True)
    check('汇总文本正确', summary == '导入完成，表 2 张，数据 1,246 行', summary)
    check('无表时只有结果',
          DumpLogFilter().summary_text('export', False) == '导出失败',
          DumpLogFilter().summary_text('export', False))

    check('TABLE_DATA 判定为表', object_kind('SCHEMA_EXPORT/TABLE/TABLE_DATA') == 'table')
    check('INDEX 判定为索引', object_kind('SCHEMA_EXPORT/TABLE/INDEX/INDEX') == 'index')
    check('其它类型判定为 other', object_kind('SCHEMA_EXPORT/TABLE/GRANT/OBJECT_GRANT') == 'other')

    # ---------- 经典 imp 输出 ----------
    classic = DumpLogFilter()
    classic_lines = [
        '经由常规路径由 EXPORT:V11.02.00 创建的导出文件',
        '. 正在将 DEMOUSER 的对象导入到 OH_FMT',
        '. . 正在导入表                            "CJ"导入了           0 行',
        '. . 正在导入表                       "TD_DCDM"导入了         105 行',
        '成功终止导入, 没有出现警告。',
    ]
    classic_shown = []
    for line in classic_lines:
        classic_shown.extend(classic.feed(line))
    classic_texts = [text for _level, text in classic_shown]
    check('经典 imp 表行翻译', '导入表 TD_DCDM  105 行' in classic_texts, str(classic_texts))
    check('经典 imp 行数统计', classic.rows == 105, str(classic.rows))
    check('经典 imp 表数统计', classic.tables == 2, str(classic.tables))
    check('识别用户映射行', '用户映射: DEMOUSER -> OH_FMT' in classic_texts, str(classic_texts))
    check('识别成功终止标识', classic.job_done)
    check('返回码非 0 但有结束标识也算成功', classic.is_success(False))

    # ---------- 用户已存在这类错误不影响结果 ----------
    tolerant = DumpLogFilter()
    for line in ('ORA-31684: 对象类型 USER:"OH_DPTEST" 已存在',
                 '. . 导入了 "AAA"."T_A"  1 KB  3 行',
                 '作业 "SYSTEM"."SYS_IMPORT_SCHEMA_01" 已于 星期二 成功完成'):
        tolerant.feed(line)
    check('可忽略错误不计入失败', tolerant.errors == [], str(tolerant.errors))
    check('可忽略错误时判成功', tolerant.is_success(False))

    # ---------- 真错误要让整体判失败 ----------
    broken = DumpLogFilter()
    for line in ('ORA-31640: 无法打开要读取的转储文件', '作业 "S"."J" 失败'):
        broken.feed(line)
    check('真错误计入失败', len(broken.errors) == 2, str(broken.errors))
    check('有真错误时判失败', not broken.is_success(True))


def test_mask_command():
    """命令中的密码要打码"""
    print('\n[7] 命令行密码保护')
    cmd = 'impdp "system/Abc123@127.0.0.1:1521/orcl" directory=DATA_PUMP_DIR dumpfile=a.dmp'
    masked = CommandExecutor.mask_command(cmd)
    check('密码被替换', 'Abc123' not in masked, masked)
    check('用户名保留', 'system/******@' in masked, masked)
    check('参数保留', 'dumpfile=a.dmp' in masked, masked)
    check('空命令不报错', CommandExecutor.mask_command('') == '')


def test_user_helpers():
    """目标用户存在性判断与自动创建"""
    print('\n[8] 目标用户判断与创建')

    class CountClient:
        """按给定行数返回 count(*) 的假客户端"""

        def __init__(self, count, fail=False):
            self.count = count
            self.fail = fail
            self.sql = []

        def execute_sql(self, sql):
            """模拟查询/DDL"""
            self.sql.append(sql)
            if self.fail:
                return False, 'ORA-00942: 表或视图不存在'
            if 'count(*)' in sql:
                return True, {'columns': [], 'rows': [[self.count]], 'rowcount': 1}
            return True, {'columns': [], 'rows': [], 'rowcount': 0}

    check('count=1 判定已存在', user_exists(CountClient(1), 'oh_test'))
    check('count=0 判定不存在', not user_exists(CountClient(0), 'oh_test'))
    check('查询失败时保守当作存在', user_exists(CountClient(0, fail=True), 'oh_test'))

    client = CountClient(0)
    ok, message = create_schema_user(client, 'oh_test', 'pwd123', log=lambda t: None)
    check('创建用户成功', ok, message)
    joined = ' '.join(client.sql).lower()
    check('按指定密码建用户',
          'create user "oh_test" identified by "pwd123"' in joined, joined)
    check('授予 CONNECT/RESOURCE', 'grant connect, resource to "oh_test"' in joined, joined)

    client2 = CountClient(0)
    ok2, _msg = create_schema_user(client2, '1bad', 'pwd123')
    check('非法用户名被拒绝', not ok2)
    ok3, _msg = create_schema_user(client2, 'oh_test', '')
    check('空密码被拒绝', not ok3)

    class PrivClient:
        """按给定权限行返回的假客户端"""

        def __init__(self, rows, fail=False):
            self.rows = rows
            self.fail = fail

        def execute_sql(self, sql):
            """模拟 session_privs 查询"""
            if self.fail:
                return False, 'ORA-00942: 表或视图不存在'
            return True, {'columns': ['PRIVILEGE'], 'rows': self.rows, 'rowcount': len(self.rows)}

    check('DBA 账号判定有权限',
          has_user_admin_privilege(PrivClient([['CREATE USER'], ['DROP USER']])))
    check('只有 CONNECT 的账号判定无权限',
          not has_user_admin_privilege(PrivClient([['CREATE SESSION']])))
    check('缺少 DROP USER 判定无权限',
          not has_user_admin_privilege(PrivClient([['CREATE USER']])))
    check('查询失败判定无权限', not has_user_admin_privilege(PrivClient([], fail=True)))


def main():
    """执行全部检查

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    test_ascii_name()
    test_detect_kind()
    test_local_host_and_remote()
    test_server_directory()
    test_stage_import()
    test_stage_export()
    test_log_filter()
    test_mask_command()
    test_user_helpers()
    print(f'\n结果: 通过 {PASSED} 项, 失败 {FAILED} 项')
    return 0 if FAILED == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
