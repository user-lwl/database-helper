# -*- coding: utf-8 -*-
"""日志分类归档的单元测试（离线运行, 不连数据库）

覆盖:
    1. get_log_dir 各分类返回正确子目录
    2. ensure_directories 创建全部分类子目录
    3. tool_log_path: exp 备份日志落 backup/, imp 还原日志落 restore/
    4. CommandExecutor 命令输出日志落 command/
    5. Logger: 操作日志落 ops/, 运行日志落 app/, 历史日志兼容读取

作者: user-lwl
时间: 2026-11-28 16:30
"""

import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pathlib import Path

from config import LOG_DIR, LOG_SUBDIRS, ensure_directories, get_log_dir
from core.command_executor import CommandExecutor, tool_log_path
from utils.logger import Logger

RESULTS = []


def check(name, cond, detail=''):
    """记录单条断言结果

    参数:
        name: 断言名称
        cond: 断言结果
        detail: 失败时的补充信息

    作者: user-lwl
    时间: 2026-11-28 16:30
    """
    ok = bool(cond)
    RESULTS.append((name, ok))
    print(('  [OK]   ' if ok else '  [FAIL] ') + name + ('' if ok or not detail else f' -> {detail}'))


def test_category_dirs():
    """分类子目录配置"""
    print('\n[1] 分类子目录')
    check('backup 分类返回 log/backup',
          os.path.abspath(get_log_dir('backup')) == os.path.abspath(LOG_DIR / 'backup'),
          get_log_dir('backup'))
    check('restore 分类返回 log/restore',
          os.path.abspath(get_log_dir('restore')) == os.path.abspath(LOG_DIR / 'restore'),
          get_log_dir('restore'))
    check('command 分类返回 log/command',
          os.path.abspath(get_log_dir('command')) == os.path.abspath(LOG_DIR / 'command'),
          get_log_dir('command'))
    check('dump 分类返回 log/dump',
          os.path.abspath(get_log_dir('dump')) == os.path.abspath(LOG_DIR / 'dump'),
          get_log_dir('dump'))
    check('ops 分类返回 log/ops',
          os.path.abspath(get_log_dir('ops')) == os.path.abspath(LOG_DIR / 'ops'),
          get_log_dir('ops'))
    check('app 分类返回 log/app',
          os.path.abspath(get_log_dir('app')) == os.path.abspath(LOG_DIR / 'app'),
          get_log_dir('app'))
    check('未知分类回退 log 根目录',
          os.path.abspath(get_log_dir('unknown')) == os.path.abspath(LOG_DIR),
          get_log_dir('unknown'))
    check('None 回退 log 根目录',
          os.path.abspath(get_log_dir()) == os.path.abspath(LOG_DIR))

    ensure_directories()
    missing = [sub for sub in LOG_SUBDIRS.values()
               if not (LOG_DIR / sub).is_dir()]
    check('ensure_directories 创建全部子目录', not missing, str(missing))


def test_tool_log_path():
    """exp/imp 工具日志路径归类"""
    print('\n[2] tool_log_path')
    path = tool_log_path('D:/data/orcl_backup.dmp')
    check('默认（备份）日志在 backup/ 子目录',
          os.path.dirname(os.path.abspath(path)) == os.path.abspath(get_log_dir('backup')),
          path)
    check('日志名含原 dmp 名', 'orcl_backup' in os.path.basename(path),
          os.path.basename(path))
    check('日志名含时间戳', '_2026' in os.path.basename(path), os.path.basename(path))

    path2 = tool_log_path('D:/data/orcl_backup.dmp', category='restore')
    check('还原日志在 restore/ 子目录',
          os.path.dirname(os.path.abspath(path2)) == os.path.abspath(get_log_dir('restore')),
          path2)


def test_command_executor_log():
    """命令输出日志归类"""
    print('\n[3] CommandExecutor 日志')
    executor = CommandExecutor()
    # 直接构造一条不实际执行外部命令的场景不可行（会启动进程）,
    # 这里只验证日志文件名的组装逻辑: 触发一次注定失败的命令但 save_log=True
    executor.execute_command('cmd /c exit 1', save_log=True)
    log_file = executor.get_log_file_path()
    check('命令日志在 command/ 子目录',
          log_file and os.path.dirname(os.path.abspath(log_file))
          == os.path.abspath(get_log_dir('command')), log_file)
    check('命令日志名为 command_ 前缀',
          log_file and os.path.basename(log_file).startswith('command_'),
          os.path.basename(log_file))


def test_logger_categories():
    """Logger 日志归类"""
    print('\n[4] Logger 分类')
    logger = Logger()

    # 操作日志 -> ops/
    logger.log_operation('TEST', '日志分类测试条目')
    date = __import__('datetime').datetime.now().strftime('%Y%m%d')
    ops_file = Path(get_log_dir('ops')) / f'operations_{date}.log'
    check('操作日志写入 log/ops/', ops_file.is_file(), str(ops_file))
    if ops_file.is_file():
        content = ops_file.read_text(encoding='utf-8')
        check('操作日志内容包含测试条目', '日志分类测试条目' in content)

    # 读取接口能读到新目录与旧目录的历史文件
    logs = logger.get_operation_logs(operation_type='TEST', date=date)
    check('get_operation_logs 能读到新位置日志',
          any('日志分类测试条目' in line for line in logs), str(logs[-1:]))

    # 运行日志 -> app/
    app_logger = logger.get_logger('oracle_helper')
    app_logger.info('日志分类运行测试')
    app_file = Path(get_log_dir('app')) / f'oracle_helper_{date}.log'
    check('运行日志写入 log/app/', app_file.is_file(), str(app_file))


def main():
    """执行全部测试

    作者: user-lwl
    时间: 2026-11-28 16:30
    """
    test_category_dirs()
    test_tool_log_path()
    test_command_executor_log()
    test_logger_categories()
    ok = sum(1 for _name, passed in RESULTS if passed)
    failed = len(RESULTS) - ok
    print(f'\n结果: 通过 {ok} 项, 失败 {failed} 项')
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
