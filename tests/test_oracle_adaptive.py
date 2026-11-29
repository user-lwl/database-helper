# -*- coding: utf-8 -*-
"""
Oracle 备份方式自适应测试（exp 优先, 不可用回退 expdp）

覆盖:
    - 工具探测与版本解析
    - 备份方式列表（Oracle 有 exp 时优先 exp, expdp 始终保留）
    - exp / imp 命令拼装（绝对路径、引号、owner/tables 互斥）
    - 定时任务执行时的方式回退（exp 缺失 → expdp; 远程无 SSH → exp）
    - 客户端版本低于数据库版本时的提示

运行: python tests/test_oracle_adaptive.py
作者: user-lwl
时间: 2026-11-27 09:04
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import oracle_tools, task_executor
from core.command_executor import CommandExecutor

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


def test_version_parse():
    """版本解析与版本提示"""
    check("解析 11.2.0.1.0", oracle_tools.parse_version('11.2.0.1.0')[:2] == (11, 2))
    check("解析 19.3", oracle_tools.parse_version('19.3')[:2] == (19, 3))
    check("无法解析返回空", oracle_tools.parse_version('unknown') == ())

    original = oracle_tools.tool_version
    oracle_tools.tool_version = lambda name: '11.2.0.1.0'
    try:
        note = oracle_tools.version_note('exp', (19, 3, 0))
        check("客户端低于数据库时提示", '逆向版本' in note, note)
        check("版本匹配时不提示", oracle_tools.version_note('exp', (11, 2, 0)) == '')
        check("库版本未知时不提示", oracle_tools.version_note('exp', ()) == '')
    finally:
        oracle_tools.tool_version = original


def test_detect_and_methods():
    """工具探测与备份方式列表"""
    tools = oracle_tools.refresh_tools()
    check("探测结果包含四个工具",
          set(tools) == {'exp', 'imp', 'expdp', 'impdp'}, f"{list(tools)}")

    for name, info in tools.items():
        if info['path']:
            check(f"{name} 路径存在", os.path.isfile(info['path']), info['path'])
            check(f"{name} 版本已识别", bool(info['version']), f"{info}")

    methods = oracle_tools.backup_methods('oracle')
    values = [value for _text, value in methods]
    check("Oracle 始终提供 expdp", 'dump' in values, f"{values}")
    check("Oracle 不提供通用 SQL 方式", 'sql' not in values, f"{values}")
    if tools['exp']['path']:
        check("有 exp 时优先 exp", values[0] == 'exp', f"{values}")
        check("有 exp 时默认方式为 exp",
              oracle_tools.default_backup_method_for('oracle') == 'exp')
    else:
        check("无 exp 时只有 expdp", values == ['dump'], f"{values}")

    check("MySQL 方式不变", oracle_tools.backup_methods('mysql')[0][1] == 'mysqldump')
    check("SQL Server 方式不变",
          oracle_tools.backup_methods('sqlserver')[0][1] == 'native')

    check("exp 可用性判定与探测一致",
          oracle_tools.backup_method_available('exp')[0] == bool(tools['exp']['path']))


def test_restore_tool_selection():
    """还原工具按文件格式选择"""
    name, ok, message = oracle_tools.restore_tool_for('exp')
    check("exp 文件用 imp", name == 'imp', f"{name}")
    check("imp 探测状态与结论一致", ok == bool(oracle_tools.tool_path('imp')), message)

    name, ok, _message = oracle_tools.restore_tool_for('dp')
    check("数据泵文件用 impdp", name == 'impdp', f"{name}")


def _capture_command(build):
    """执行 build(executor) 并返回生成的命令行

    参数:
        build: 接收 CommandExecutor 的回调

    返回:
        str: 生成的命令行
    """
    executor = CommandExecutor()
    captured = {}

    def _fake_execute(command, **kwargs):
        captured['command'] = command
        return True

    executor.execute_command = _fake_execute
    build(executor)
    return captured.get('command', '')


def test_command_building():
    """exp / imp 命令拼装"""
    conn = {'username': 'system', 'password': 'pwd', 'host': '10.0.0.9',
            'port': 1521, 'sid': 'ORCL'}
    work_dir = tempfile.mkdtemp(prefix='dbhelper_exp_')
    dump_file = os.path.join(work_dir, 'demo.dmp')

    # 整用户导出: 用 owner 模式, 不出现 tables
    command = _capture_command(
        lambda executor: executor.execute_exp_command(conn, dump_file, None, 'SCOTT'))
    check("exp 命令包含 owner", 'owner=SCOTT' in command, command)
    check("exp 命令不混用 tables", 'tables=' not in command, command)
    check("exp 命令包含一致性导出", 'consistent=y' in command, command)
    # 低版本客户端(11g) exp 导出高版本库(19c) 时, 不跳过统计信息会报
    # ORA-00904 / ORA-01467 导致部分表导出失败, 该参数不能丢
    check("exp 命令跳过统计信息", 'statistics=none' in command, command)
    check("exp 命令日志放在程序 log 文件夹",
          'log="' in command and os.path.join('log', '') in command.lower()
          and 'demo_' in command, command)
    check("exp 命令给路径加引号", f'file="{dump_file}"' in command, command)
    check("exp 命令使用绝对路径或裸命令",
          command.startswith('"') or command.startswith('exp'), command)

    # 指定表: 用 库名.表名, 不再出现 owner
    command = _capture_command(
        lambda executor: executor.execute_exp_command(
            conn, dump_file, ['SCOTT.T1', 'SCOTT.T2'], 'SCOTT'))
    check("exp 指定表", 'tables=(SCOTT.T1,SCOTT.T2)' in command, command)
    check("exp 指定表时不加 owner", 'owner=' not in command, command)

    # imp 命令
    command = _capture_command(
        lambda executor: executor.execute_import_command(conn, dump_file, 'SCOTT', 'SCOTT'))
    check("imp 命令包含 fromuser/touser",
          'fromuser=SCOTT' in command and 'touser=SCOTT' in command, command)
    check("imp 命令使用 ignore/commit",
          'ignore=y' in command and 'commit=y' in command, command)
    check("imp 命令不导入统计信息", 'statistics=none' in command, command)

    # restore_manager 走的另一个 imp 入口同样不能导入统计信息
    command = _capture_command(
        lambda executor: executor.execute_imp_command(conn, dump_file, ['SCOTT.T1']))
    check("imp 兼容入口不导入统计信息", 'statistics=none' in command, command)

    try:
        os.remove(dump_file)
    except OSError:
        pass
    import shutil
    shutil.rmtree(work_dir, ignore_errors=True)


def test_task_method_fallback():
    """定时任务执行时的方式回退"""
    original = (oracle_tools.detect_tools, task_executor.is_local_host,
                task_executor.ssh_settings)

    def _set(exp=True, expdp=True, local=False, ssh=None):
        oracle_tools.detect_tools = lambda force=False: {
            'exp': {'path': 'C:\\oracle\\exp.exe' if exp else '', 'version': '11.2.0.1.0'},
            'imp': {'path': 'C:\\oracle\\imp.exe' if exp else '', 'version': '11.2.0.1.0'},
            'expdp': {'path': 'C:\\oracle\\expdp.exe' if expdp else '', 'version': '11.2.0.1.0'},
            'impdp': {'path': 'C:\\oracle\\impdp.exe' if expdp else '', 'version': '11.2.0.1.0'},
        }
        task_executor.is_local_host = lambda host: local
        task_executor.ssh_settings = lambda info: ssh

    conn_remote = {'host': '10.0.0.9', 'db_type': 'oracle'}
    try:
        _set(exp=True, expdp=True, local=False, ssh=None)
        method, note = task_executor.resolve_task_method({'method': 'exp'}, conn_remote)
        check("有 exp 时按 exp 执行", method == 'exp' and not note, f"{method}/{note}")

        _set(exp=False, expdp=True, local=False, ssh={'host': 'x'})
        method, note = task_executor.resolve_task_method({'method': 'exp'}, conn_remote)
        check("无 exp 时回退 expdp", method == 'dump' and '改用数据泵' in note, f"{method}/{note}")

        _set(exp=False, expdp=False, local=True)
        try:
            task_executor.resolve_task_method({'method': 'exp'}, conn_remote)
        except RuntimeError as e:
            check("两者都没有时明确报错", '未找到 exp' in str(e), str(e))
        else:
            check("两者都没有时明确报错", False, '未抛出异常')

        # 远程 expdp 且无 SSH → 有 exp 则改用 exp
        _set(exp=True, expdp=True, local=False, ssh=None)
        method, note = task_executor.resolve_task_method({'method': 'dump'}, conn_remote)
        check("远程无 SSH 时改用 exp", method == 'exp' and 'SSH' in note, f"{method}/{note}")

        # 远程 expdp 且无 SSH 且无 exp → 报错
        _set(exp=False, expdp=True, local=False, ssh=None)
        try:
            task_executor.resolve_task_method({'method': 'dump'}, conn_remote)
        except RuntimeError as e:
            check("远程无 SSH 又无 exp 时报错", 'SSH' in str(e), str(e))
        else:
            check("远程无 SSH 又无 exp 时报错", False, '未抛出异常')

        # 本机 expdp 正常
        _set(exp=True, expdp=True, local=True)
        method, note = task_executor.resolve_task_method({'method': 'dump'}, conn_remote)
        check("本机 expdp 按原方式执行", method == 'dump' and not note, f"{method}/{note}")
    finally:
        (oracle_tools.detect_tools, task_executor.is_local_host,
         task_executor.ssh_settings) = original


def test_executor_no_stdin_hang():
    """命令执行器不应因等待交互输入而挂起（exp 认证失败会追问用户名）"""
    import time

    executor = CommandExecutor()
    code = "import sys; d=sys.stdin.readline(); print('got', d)"
    command = f'"{sys.executable}" -c "{code}"'

    started = time.time()
    ok = executor.execute_command(command, save_log=False)
    elapsed = time.time() - started
    check("等待输入的命令能立即结束", ok and elapsed < 15, f"ok={ok} 耗时={elapsed:.1f}s")


def main():
    """执行全部自适应测试"""
    test_version_parse()
    test_detect_and_methods()
    test_restore_tool_selection()
    test_command_building()
    test_task_method_fallback()
    test_executor_no_stdin_hang()

    print("=" * 50)
    if FAILED:
        print(f"失败 {len(FAILED)} 项: {', '.join(FAILED)}")
        sys.exit(1)
    print("全部通过")
    sys.exit(0)


if __name__ == '__main__':
    main()
