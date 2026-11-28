# -*- coding: utf-8 -*-
"""
Oracle 客户端工具探测与备份方式决策

经典 exp/imp 的文件写在客户端本机, 不需要目录对象、不需要 SSH, 是最通用的
备份方式; 但只有装了完整 Oracle 客户端（Instant Client 不含 exp/imp）才有。
数据泵 expdp/impdp 则只能读写数据库服务器端文件, 跨机器时还需要 SFTP。

因此这里统一做三件事:
    1. 探测 exp / imp / expdp / impdp 的实际路径与版本（不依赖 PATH）
    2. 给出当前连接可用的备份方式（能用 exp 就用 exp）
    3. 判断客户端版本与数据库版本是否匹配, 不匹配时给出提示（不阻止）

作者: user-lwl
时间: 2026-11-27 09:04
"""

import os
import re
import shutil
import subprocess

from core.db_client import DB_ORACLE, default_backup_method

# 需要探测的工具名（Windows 下补 .exe）
TOOL_NAMES = ('exp', 'imp', 'expdp', 'impdp')

# Windows 下隐藏子进程控制台窗口
CREATE_NO_WINDOW = 0x08000000 if os.name == 'nt' else 0

# 版本号正则: 11.2.0.1.0 / 19.3.0.0.0
VERSION_PATTERN = re.compile(r'(\d+)\.(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:\.(\d+))?')

# 探测结果缓存（进程内有效）
_CACHE = {'tools': None}


def parse_version(text):
    """把版本文本解析成元组

    参数:
        text: 版本文本, 如 "11.2.0.1.0"

    返回:
        tuple: (11, 2, 0, 1, 0); 无法解析时返回空元组

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    match = VERSION_PATTERN.search(str(text or ''))
    if not match:
        return ()
    return tuple(int(part) if part else 0 for part in match.groups())


def tool_path(name):
    """获取工具的可执行文件路径（探测不到时返回空串）

    参数:
        name: 工具名（exp / imp / expdp / impdp）

    返回:
        str: 绝对路径, 未找到返回空串

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    return (detect_tools().get(name) or {}).get('path', '')


def tool_version(name):
    """获取工具版本文本

    参数:
        name: 工具名

    返回:
        str: 版本文本, 未知返回空串

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    return (detect_tools().get(name) or {}).get('version', '')


def tool_available(name):
    """判断工具是否可用

    参数:
        name: 工具名

    返回:
        tuple: (是否可用, 提示信息)

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    tools = detect_tools()
    info = tools.get(name) or {}
    if info.get('path'):
        return True, f"{name} {info.get('version') or ''}".strip()
    return False, f"本机未找到 {name} 命令"


def detect_tools(force=False):
    """探测 Oracle 客户端工具（带进程内缓存）

    查找顺序: 配置指定的 BIN 目录 → PATH → ORACLE_HOME → 注册表 →
    常见安装目录扫描。工具路径与版本都会记录, 便于界面展示与排查。

    参数:
        force: 为 True 时忽略缓存重新探测

    返回:
        dict: {工具名: {'path': 路径, 'version': 版本}}

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    if _CACHE['tools'] is not None and not force:
        return _CACHE['tools']

    directories = _candidate_bin_dirs()
    tools = {}
    for name in TOOL_NAMES:
        path = _find_tool(name, directories)
        version = ''
        if path:
            version = _file_version(path) or _banner_version(path)
        tools[name] = {'path': path, 'version': version}

    _CACHE['tools'] = tools
    return tools


def refresh_tools():
    """强制重新探测（界面"重新检测"按钮使用）

    返回:
        dict: 探测结果

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    return detect_tools(force=True)


def summarize_tools():
    """生成一行工具状态描述（界面展示用）

    返回:
        str: 例如 "exp 11.2.0 / imp 11.2.0 / expdp 11.2.0 / impdp 11.2.0"

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    tools = detect_tools()
    parts = []
    for name in TOOL_NAMES:
        info = tools.get(name) or {}
        if info.get('path'):
            version = info.get('version') or '版本未知'
            parts.append(f'{name} {version}')
        else:
            parts.append(f'{name} 未找到')
    return ' / '.join(parts)


def database_version(client):
    """查询数据库主版本

    使用 product_component_version（11g~23ai 普通账号均可查）。

    参数:
        client: 已连接的数据库客户端

    返回:
        tuple: 版本元组, 查询失败返回空元组

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    try:
        ok, result = client.execute_sql(
            "select version from product_component_version "
            "where product like 'Oracle Database%'")
        if ok and result and result.get('rows'):
            return parse_version(result['rows'][0][0])
    except Exception:
        pass
    return ()


def version_note(tool_name, db_version):
    """生成客户端/数据库版本匹配提示

    经典 exp/imp 官方要求工具版本不低于数据库版本; 版本落后时多数场景
    仍能导出, 但可能漏掉新版对象类型, 因此只提示、不阻断。

    参数:
        tool_name: 工具名
        db_version: 数据库版本元组

    返回:
        str: 提示文本, 无风险时返回空串

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    client_version = parse_version(tool_version(tool_name))
    if not client_version or not db_version:
        return ''
    if client_version[0] < db_version[0]:
        return (f"提示: 本机 {tool_name} 版本 {tool_version(tool_name)} 低于"
                f"数据库版本 {'.'.join(str(p) for p in db_version)}，"
                f"属于逆向版本组合，可能无法完整导出新版本对象")
    return ''


def backup_methods(db_type):
    """按数据库类型给出可用备份方式（Oracle 优先经典 exp）

    参数:
        db_type: 数据库类型

    返回:
        list: [(显示文字, 方式标识)]

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    if str(db_type or '').lower() != DB_ORACLE:
        return [default_backup_method(db_type)]

    tools = detect_tools()
    methods = []
    if (tools.get('exp') or {}).get('path'):
        # 经典 exp: 文件直接写本机, 不需要目录对象/SSH, 远程库同样可用
        methods.append(("经典导出 exp (.dmp, 本机)", "exp"))
    # expdp 始终保留: 本机库可直接用, 远程库配合 SSH 使用
    methods.append(("数据泵 expdp (.dmp)", "dump"))
    return methods


def default_backup_method_for(db_type):
    """取该数据库类型的默认备份方式（列表第一项）

    参数:
        db_type: 数据库类型

    返回:
        str: 方式标识

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    methods = backup_methods(db_type)
    return methods[0][1] if methods else 'sql'


def backup_method_available(method):
    """判断某种备份方式当前是否可执行

    参数:
        method: exp / dump / mysqldump / native / sql

    返回:
        tuple: (是否可用, 提示信息)

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    tool = {'exp': 'exp', 'dump': 'expdp'}.get(method)
    if not tool:
        return True, ''
    return tool_available(tool)


def restore_tool_for(dump_kind):
    """按 dump 格式选择还原工具

    参数:
        dump_kind: exp（经典导出）/ dp（数据泵）/ unknown

    返回:
        tuple: (工具名, 是否可用, 提示信息)

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    name = 'imp' if dump_kind == 'exp' else 'impdp'
    ok, message = tool_available(name)
    if ok:
        return name, True, message

    if name == 'imp':
        return name, False, (f"该文件是经典 exp 导出的 dmp，需要本机安装 imp（当前未找到）。\n"
                             f"完整 Oracle 客户端自带 imp；Instant Client 只有 impdp。\n"
                             f"也可以改用数据泵 expdp 生成的 dmp 再还原。")
    return name, False, (f"该文件是数据泵 expdp 导出的 dmp，需要本机安装 impdp（当前未找到）。\n"
                         f"请安装 Oracle 客户端或使用经典 exp 生成的 dmp 搭配 imp 还原。")


# ==================== 内部工具 ====================
def _find_tool(name, directories):
    """在候选目录与 PATH 中查找工具

    参数:
        name: 工具名
        directories: 候选 BIN 目录列表

    返回:
        str: 绝对路径, 未找到返回空串

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    exe_name = name + ('.exe' if os.name == 'nt' else '')

    found = shutil.which(name)
    if found:
        return found

    for directory in directories:
        candidate = os.path.join(directory, exe_name)
        if os.path.isfile(candidate):
            return candidate
    return ''


def _candidate_bin_dirs():
    """收集可能包含 Oracle 客户端工具的目录

    依次收集: 配置指定目录、PATH 中包含 sqlplus/expdp 的目录、
    ORACLE_HOME、Windows 注册表 ORACLE_HOME、常见安装目录扫描结果。

    返回:
        list: 去重后的目录列表

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    dirs = []

    def _add(path):
        text = str(path or '').strip()
        if text and text not in dirs and os.path.isdir(text):
            dirs.append(text)

    # 1. 配置里手工指定的 BIN 目录（可选, 解决 PATH 未配置的情况）
    try:
        from utils.config_manager import ConfigManager
        _add(ConfigManager().get_settings().get('oracle_client_bin'))
    except Exception:
        pass

    # 2. PATH 中带 Oracle 工具的目录
    exe_suffix = '.exe' if os.name == 'nt' else ''
    for entry in (os.environ.get('PATH') or '').split(os.pathsep):
        if not entry:
            continue
        if any(os.path.isfile(os.path.join(entry, tool + exe_suffix))
               for tool in ('sqlplus', 'expdp', 'exp')):
            _add(entry)

    # 3. ORACLE_HOME
    oracle_home = os.environ.get('ORACLE_HOME')
    if oracle_home:
        _add(oracle_home)
        _add(os.path.join(oracle_home, 'bin'))
        _add(os.path.join(oracle_home, 'BIN'))

    # 4. Windows 注册表中的 ORACLE_HOME
    if os.name == 'nt':
        for home in _registry_oracle_homes():
            _add(home)
            _add(os.path.join(home, 'bin'))
            _add(os.path.join(home, 'BIN'))

    # 5. 常见安装目录扫描（深度受限, 避免全盘遍历）
    for root in _common_install_roots():
        for found in _scan_bin_dirs(root, max_depth=5, limit=12):
            _add(found)

    return dirs


def _registry_oracle_homes():
    """读取 Windows 注册表中的 ORACLE_HOME 列表

    返回:
        list: ORACLE_HOME 路径列表

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    homes = []
    try:
        import winreg
    except ImportError:
        return homes

    for root_key in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root_key, r'SOFTWARE\ORACLE') as oracle_key:
                index = 0
                while True:
                    try:
                        sub_name = winreg.EnumKey(oracle_key, index)
                    except OSError:
                        break
                    index += 1
                    if not sub_name.upper().startswith('KEY_'):
                        continue
                    try:
                        with winreg.OpenKey(oracle_key, sub_name) as sub_key:
                            try:
                                home = winreg.QueryValueEx(sub_key, 'ORACLE_HOME')[0]
                            except OSError:
                                continue
                            if home:
                                homes.append(str(home))
                    except OSError:
                        continue
        except OSError:
            continue
    return homes


def _common_install_roots():
    """列出可能安装了 Oracle 的根目录

    返回:
        list: 目录列表（只返回存在的）

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    if os.name != 'nt':
        return ['/opt/oracle', '/u01/app/oracle', '/usr/lib/oracle']

    roots = []
    for drive in ('C:', 'D:', 'E:'):
        for base in ('oracle', 'app', 'oracle\\product', 'app\\oracle'):
            path = os.path.join(drive + os.sep, base)
            if os.path.isdir(path):
                roots.append(path)
    return roots


def _scan_bin_dirs(root, max_depth=5, limit=12):
    """在安装根目录下扫描包含 Oracle 工具的 BIN 目录

    参数:
        root: 起始目录
        max_depth: 最大递归深度
        limit: 最多返回的目录数

    返回:
        list: BIN 目录列表

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    found = []
    root = str(root or '')
    if not os.path.isdir(root):
        return found

    base_depth = root.rstrip('\\/').count(os.sep)
    for current, sub_dirs, files in os.walk(root):
        depth = current.rstrip('\\/').count(os.sep) - base_depth
        if depth >= max_depth:
            sub_dirs[:] = []

        lower_files = {name.lower() for name in files}
        if current.rstrip('\\/').lower().endswith(('bin', 'bin\\', 'bin/')):
            if 'expdp.exe' in lower_files or 'sqlplus.exe' in lower_files:
                found.append(current)
                if len(found) >= limit:
                    break
    return found


def _file_version(path):
    """读取 Windows 可执行文件的版本号（固定版本信息, 毫秒级）

    参数:
        path: 可执行文件路径

    返回:
        str: 版本号文本, 读取失败返回空串

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    if os.name != 'nt':
        return ''
    try:
        import ctypes

        size = ctypes.windll.version.GetFileVersionInfoSizeW(str(path), None)
        if not size:
            return ''
        buffer = ctypes.create_string_buffer(size)
        if not ctypes.windll.version.GetFileVersionInfoW(str(path), 0, size, buffer):
            return ''

        pointer = ctypes.c_void_p()
        length = ctypes.c_uint()
        if not ctypes.windll.version.VerQueryValueW(
                buffer, '\\', ctypes.byref(pointer), ctypes.byref(length)):
            return ''
        if not pointer.value or length.value < 16:
            return ''

        data = ctypes.string_at(pointer, length.value)
        ms = int.from_bytes(data[8:12], 'little')
        ls = int.from_bytes(data[12:16], 'little')
        return f'{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}'
    except Exception:
        return ''


def _banner_version(path):
    """通过 `工具名 help=y` 的横幅解析版本（文件版本读取失败时兜底）

    参数:
        path: 可执行文件路径

    返回:
        str: 版本号文本, 解析失败返回空串

    作者: user-lwl
    时间: 2026-11-27 09:04
    """
    try:
        process = subprocess.run(
            [str(path), 'help=y'],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=8, creationflags=CREATE_NO_WINDOW)
    except Exception:
        return ''

    raw = process.stdout or b''
    texts = []
    for encoding in ('utf-8', 'gbk', 'latin-1'):
        try:
            texts.append(raw.decode(encoding, errors='ignore'))
        except Exception:
            continue
    for text in texts:
        match = re.search(r'Release\s+([\d.]+)', text)
        if match:
            return match.group(1)
    return ''
