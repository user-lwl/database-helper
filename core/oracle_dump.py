# -*- coding: utf-8 -*-
"""
Oracle 数据泵/经典导出封装
复用 CommandExecutor 的 expdp/impdp/imp 能力, 为 UI 提供简洁的调用接口。

关于目录对象: 数据泵(expdp/impdp)只认数据库服务器端目录对象下的文件, 所以界面上
不再让用户手选。备份时由程序自动建一个临时目录对象指向用户选择的本地目录(或退化为
DATA_PUMP_DIR + 复制), 还原时同理, 结束后自动清理。
经典导出文件（exp/imp 生成, 文件名无关）则直接用 imp 按本地路径导入, 完全不需要目录对象。
作者: user-lwl
时间: 2026-11-24 23:55
"""

import os
import posixpath
import re
import shutil
from datetime import datetime
from pathlib import Path

from core.command_executor import CommandExecutor

# 数据泵默认目录对象, 建库时由 Oracle 自带
DEFAULT_DIRECTORY = 'DATA_PUMP_DIR'

# 程序自动创建/替换的临时目录对象名（用完即删, 不污染用户的目录对象）
TEMP_DIRECTORY = 'DBHELPER_DUMP_DIR'

# 非 ASCII 的 dump 文件名在 Oracle 11g 上容易报 ORA-31640, 统一换成安全名
UNSAFE_NAME_PATTERN = re.compile(r'[^A-Za-z0-9_.-]')

# 合法用户名: 字母开头, 只含字母/数字/_/$/#, 长度不超过 30
USER_NAME_PATTERN = re.compile(r'^[A-Za-z][A-Za-z0-9_$#]{0,29}$')

# 宽松版本号解析: 支持 "11.2"、"11.2.0.4"、"11.02.00" 等常见写法
VERSION_PATTERN_SIMPLE = re.compile(r'(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:\.(\d+))?')

# 经典 exp 文件头版本标识: 明文 "EXPORT:V11.02.00", imp 导入时校验该版本
EXP_VERSION_PATTERN = re.compile(rb'EXPORT:V(\d{2}\.\d{2}\.\d{2})')

# 数据泵文件头的数据库版本明文: 五段两位数字, 如 "11.02.00.04.00"
DP_DB_VERSION_PATTERN = re.compile(rb'(\d{2})\.(\d{2})\.(\d{2})\.(\d{2})\.(\d{2})')

# 版本识别读取的文件头长度: exp 版本在前几十字节, expdp 的 DB_VERSION 在 0x1D0 附近
HEADER_READ_SIZE = 1024


def ascii_dump_name(file_path, prefix='dbhelper'):
    """把 dump 文件名换成 ASCII 安全名

    Oracle 11g 的 expdp/impdp 在 Windows 上处理含中文的 dump 文件名不稳定
    （常见报错 ORA-31640 无法打开要读取的转储文件）, 因此统一用安全名。

    参数:
        file_path: 原始文件路径（可含中文）
        prefix: 文件名无法保留时的前缀

    返回:
        str: ASCII 安全文件名（带原扩展名, 默认 .dmp）

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    name = Path(str(file_path or '')).name
    stem = Path(name).stem
    safe_stem = UNSAFE_NAME_PATTERN.sub('_', stem).strip('_.')
    if not safe_stem:
        safe_stem = prefix
    return f'{safe_stem}{Path(name).suffix or ".dmp"}'


def detect_dump_kind(file_path):
    """判断 dump 文件是经典 exp 导出还是数据泵 expdp 导出

    经典 exp 文件在开头就写着 "EXPORT:V11.02.00" 这样的版本标识,
    数据泵文件则没有; 两者必须分别用 imp / impdp 才能导入。

    参数:
        file_path: dump 文件路径

    返回:
        str: 'exp'（经典导出）/ 'dp'（数据泵）/ 'unknown'（读不了）

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    try:
        with open(str(file_path), 'rb') as f:
            head = f.read(64)
    except OSError:
        return 'unknown'
    if b'EXPORT:V' in head:
        return 'exp'
    return 'dp'


def detect_dump_version(file_path):
    """识别 dump 文件头中的 Oracle 版本号

    两种格式:
        经典 exp: 文件头是明文 "EXPORT:V11.02.00", 版本即 exp 工具版本;
        数据泵 expdp: 文件头 0x1D0 附近有明文 "11.02.00.04.00" 五段式
                      数据库版本（DB_VERSION 字段, 仅在 1d0/1e0 区记录）。

    参数:
        file_path: dump 文件路径

    返回:
        str: 版本号文本（如 "11.02.00" / "11.02.00.04.00"）, 识别失败返回空串

    作者: user-lwl
    时间: 2026-11-28 09:30
    """
    try:
        with open(str(file_path), 'rb') as f:
            head = f.read(HEADER_READ_SIZE)
    except OSError:
        return ''

    match = EXP_VERSION_PATTERN.search(head)
    if match:
        return match.group(1).decode('ascii')
    # 数据泵头里的版本是五段式, 取 0x80 之后的第一个匹配, 避免误命中前导区
    match = DP_DB_VERSION_PATTERN.search(head[0x80:])
    if match:
        return match.group(0).decode('ascii')
    return ''


def fix_dump_exp_version(file_path, target_version, log=None):
    """把经典 exp 文件头的版本号修改为目标版本（生成临时副本, 原文件不动）

    exp 格式的版本是明文 ASCII "EXPORT:V11.02.00", 且新旧版本串等长
    （均为 Vxx.xx.xx 三段两位数字）, 等长替换不会移动任何数据偏移,
    是处理 imp 报 IMP-00010 头校验失败的标准做法。
    数据泵 expdp 文件的版本嵌在二进制结构里, 改动会破坏 GUID/字符集等
    字段导致文件报废（ORA-39200）, 因此本函数只处理 exp 格式。

    参数:
        file_path: 原 dump 文件路径
        target_version: 目标库版本, 如 "11.02.00" 或 "11.2.0.4"
        log: 日志回调, 可为 None

    返回:
        tuple: (修改后的文件路径, 错误信息); 失败时路径为空串

    作者: user-lwl
    时间: 2026-11-28 09:30
    """
    def _log(text):
        if log:
            log(text)

    src = Path(str(file_path or ''))
    if not src.is_file():
        return '', f'找不到 dump 文件: {file_path}'

    # 目标版本规整成 exp 头的三段式 Vxx.xx.xx, 与原串等长
    target = normalize_exp_version(target_version)
    if not target:
        return '', f'目标版本号无法识别: {target_version}'

    try:
        with open(str(src), 'rb') as f:
            head = f.read(HEADER_READ_SIZE)
    except OSError as e:
        return '', f'读取 dump 文件头失败: {e}'

    match = EXP_VERSION_PATTERN.search(head)
    if not match:
        return '', '该文件不是经典 exp 格式, 无法修改文件头版本号'

    old_text = match.group(1).decode('ascii')
    if old_text == target:
        _log(f'文件版本已是 {target}, 无需修改')
        return str(src), ''

    # 中文文件名在 Oracle 11g 上打不开, 临时副本统一用 ASCII 名
    safe_name = ascii_dump_name(src, prefix='dbhelper_ver')
    # 压掉连续下划线: 文件名里的中文字符替换后可能产生
    # "MSWP2027_202611281543____33" 这类重复下划线, 统一压成一个
    clean_stem = re.sub(r'_{2,}', '_', Path(safe_name).stem)

    # 改头副本统一放到 log/dump/ 分类子目录: 不污染 dmp 原目录,
    # 集中管理, 导入结束后自动删除
    from config import get_log_dir
    log_dir = Path(get_log_dir('dump'))
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return '', f'创建临时文件目录失败: {e}'
    dst = log_dir / f'{clean_stem}_v{target.replace(".", "")}.dmp'

    try:
        # 只改文件头里那一处版本文本, 其余字节原样复制, 保证大文件秒级完成
        with open(str(src), 'rb') as fin, open(str(dst), 'wb') as fout:
            fout.write(head[:match.start(1)])
            fout.write(target.encode('ascii'))
            fout.write(head[match.end(1):])
            # 头部已按上述方式写出, 跳过源文件已写部分, 避免重复复制
            fin.seek(len(head))
            shutil.copyfileobj(fin, fout, length=1024 * 1024)
    except OSError as e:
        try:
            os.remove(str(dst))
        except OSError:
            pass
        return '', f'生成修改版本号的临时文件失败: {e}'

    _log(f'源文件未改动, 已生成改头副本（版本 {old_text} -> {target}）: {dst}')
    return str(dst), ''


def normalize_exp_version(text):
    """把任意写法的 Oracle 版本号规整成 exp 头的三段式 "11.02.00"

    支持输入: "11.2.0.4"、"11.02.00"、"11.2" 等常见写法。
    exp 文件头的版本固定为三段两位数字（V11.02.00）, 目标版本也必须
    按此格式写入, 否则 imp 的头校验仍会失败。

    参数:
        text: 版本号文本

    返回:
        str: 规整后的三段式版本（两位数字, 点分隔）, 无法解析时返回空串

    作者: user-lwl
    时间: 2026-11-28 09:30
    """
    match = VERSION_PATTERN_SIMPLE.search(str(text or ''))
    if not match:
        return ''
    parts = [int(part) for part in match.groups() if part is not None]
    while len(parts) < 3:
        parts.append(0)
    if len(parts) > 3:
        parts = parts[:3]
    return '.'.join(f'{part:02d}' for part in parts)


def is_local_host(host):
    """判断数据库是否在本机（本机才能用本地目录做目录对象）

    参数:
        host: 连接信息里的主机名/IP

    返回:
        bool: 本机返回 True

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    name = str(host or '').strip().lower()
    if name in ('', '.', 'localhost', '127.0.0.1', '::1'):
        return True
    try:
        import socket
        local_names = {socket.gethostname().lower(), socket.getfqdn().lower()}
    except Exception:
        local_names = set()
    return name in local_names


def server_directory_path(client, directory=DEFAULT_DIRECTORY):
    """查询目录对象指向的服务器路径

    参数:
        client: 已连接的数据库客户端
        directory: 目录对象名

    返回:
        str: 服务器路径, 查询不到时返回空字符串

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    try:
        items = client.list_directories() or []
    except Exception:
        return ''

    for item in items:
        name = str(item.get('name') or '')
        if name.upper() == str(directory).upper():
            return str(item.get('path') or '')
    return ''


def create_directory_object(client, path, name=TEMP_DIRECTORY):
    """创建（或替换）指向指定路径的目录对象

    数据泵只能通过目录对象访问服务器端文件, 这里用 DBA 账号临时建一个,
    指向 dump 文件所在目录（或备份输出目录）, 用完由 release_stage 删除。

    参数:
        client: 已连接的数据库客户端（需 DBA 权限）
        path: 要映射的目录路径
        name: 目录对象名

    返回:
        tuple: (是否成功, 提示信息)

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    text = str(path or '')
    if not text:
        return False, '目录路径为空'
    if "'" in text:
        return False, f'目录路径不能包含单引号: {text}'

    try:
        ok, msg = client.execute_sql(
            f"create or replace directory \"{name}\" as '{text}'")
    except Exception as e:
        return False, f'创建目录对象 {name} 失败: {e}'
    if not ok:
        return False, f'创建目录对象 {name} 失败: {msg}'
    return True, f'已创建目录对象 {name} -> {text}'


def drop_directory_object(client, name=TEMP_DIRECTORY):
    """删除临时目录对象（失败不影响主流程）

    参数:
        client: 已连接的数据库客户端
        name: 目录对象名

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    try:
        client.execute_sql(f'drop directory "{name}"')
    except Exception:
        pass


def fetch_dump_file(server_dir, dump_name, local_path):
    """把服务器目录里的 dump 文件取回到本地路径（备份的退化方案）

    参数:
        server_dir: 目录对象指向的服务器路径
        dump_name: 服务器端 dump 文件名
        local_path: 本地保存路径

    返回:
        tuple: (是否成功, 提示信息)

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    if not server_dir:
        return False, (f'未能获取目录对象的服务器路径, dump 文件保留在数据库服务器上\n'
                       f'文件名: {dump_name}（目录对象 {DEFAULT_DIRECTORY} 下）')

    src = Path(str(server_dir)) / str(dump_name)
    if not src.is_file():
        return False, (f'服务器目录中未找到 dump 文件: {src}\n'
                       f'请确认数据库服务进程有该目录的写权限')

    target = Path(str(local_path or ''))
    if not target.name:
        return False, f'本地保存路径无效: {local_path}'

    try:
        same_path = src.resolve() == target.resolve()
    except OSError:
        same_path = False
    if same_path:
        return True, f'dump 文件已生成: {target}'

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src), str(target))
    except OSError as e:
        return False, (f'把 dump 文件从 {src} 复制到 {target} 失败: {e}\n'
                       f'dump 文件仍在服务器目录下, 可手工复制')
    return True, f'dump 文件已保存到: {target}'


def _copy_to_server_dir(src, server_dir):
    """把 dump 文件复制到目录对象指向的服务器目录（退化方案）

    参数:
        src: 本地 dump 路径
        server_dir: 目录对象指向的服务器路径

    返回:
        tuple: (服务器端路径, 提示列表, 错误信息)

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    tips = []
    target_dir = Path(str(server_dir or ''))
    if not target_dir.is_dir():
        return '', tips, (f'目录对象指向的路径在本机不可访问: {server_dir}\n'
                          f'请确认当前用户有该目录的读写权限')

    target = target_dir / src.name
    try:
        same_dir = src.parent.resolve() == target_dir.resolve()
    except OSError:
        same_dir = False
    if same_dir:
        return str(src), tips, ''

    try:
        shutil.copy2(str(src), str(target))
    except OSError as e:
        return '', tips, (f'复制 dump 文件到 {server_dir} 失败: {e}\n'
                          f'请确认当前用户有该目录的写权限, 或用 DBA 账号执行')
    tips.append(f'已把 dump 文件复制到服务器目录: {target}')
    return str(target), tips, ''


def stage_for_import(client, file_path, log=None, allow_temp=True):
    """还原前准备 dump 文件, 返回 impdp 需要的目录对象与文件名

    优先给 dump 所在目录建临时目录对象（不复制文件, 也不要求 DATA_PUMP_DIR 可写）;
    建不了（如非 DBA 账号）时退化为把文件复制进 DATA_PUMP_DIR。
    数据库不在本机时本机目录对服务器无意义, 直接按原文件名交给 impdp。

    参数:
        client: 已连接的数据库客户端（建议 DBA 账号）
        file_path: 用户选择的 dump 文件路径
        log: 日志回调, 可为 None
        allow_temp: 是否允许用本机目录建临时目录对象（远程库传 False）

    返回:
        tuple: (目录对象名, dump 文件名, 清理信息, 错误信息)

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    def _log(text):
        if log:
            log(text)

    token = {'directory': '', 'files': [], 'warn': ''}
    src = Path(str(file_path or ''))
    if not src.is_file():
        return '', '', token, f'找不到 dump 文件: {file_path}'

    # 远程库: 本机的路径服务器看不到, 只能假设文件已在服务器目录对象下
    if not allow_temp:
        token['warn'] = (f'数据库不在本机, 无法自动上传文件; 请确认 dump 文件'
                         f'（{src.name}）已放在服务器 {DEFAULT_DIRECTORY} 指向的目录下')
        return DEFAULT_DIRECTORY, src.name, token, ''

    # 中文名先复制成 ASCII 名, 否则 Oracle 11g 打不开
    if UNSAFE_NAME_PATTERN.search(src.name):
        safe = src.with_name(f'dbhelper_imp_{datetime.now().strftime("%Y%m%d_%H%M%S")}.dmp')
        try:
            shutil.copy2(str(src), str(safe))
        except OSError as e:
            return '', '', token, (f'把 dump 文件复制成英文名失败: {e}\n'
                                   f'请确认对该目录有写权限')
        token['files'].append(str(safe))
        _log(f'文件名为中文, 已复制成英文名: {safe.name}')
        src = safe

    # 方案一: 临时目录对象直接指向 dump 所在目录, 服务器直接读, 不需要复制
    ok, message = create_directory_object(client, str(src.parent))
    if ok:
        token['directory'] = TEMP_DIRECTORY
        _log(message)
        return TEMP_DIRECTORY, src.name, token, ''

    # 方案二: 复制到 DATA_PUMP_DIR
    _log(f'无法创建临时目录对象（{message}）, 改为复制到 DATA_PUMP_DIR')
    server_dir = server_directory_path(client)
    staged, _tips, err = _copy_to_server_dir(src, server_dir)
    if err:
        return '', '', token, (f'{err}\n'
                               f'请使用有 DBA 权限的账号（如 system）执行还原, '
                               f'或手工把 dump 文件放到 DATA_PUMP_DIR 指向的目录')
    if staged and Path(staged) != src:
        token['files'].append(staged)
    return DEFAULT_DIRECTORY, Path(staged).name, token, ''


def stage_for_export(client, output_path, log=None, allow_temp=True):
    """备份前准备输出位置, 返回 expdp 需要的目录对象与文件名

    优先给输出目录建临时目录对象, expdp 直接把文件写到用户选择的位置;
    建不了时（或数据库不在本机）退化为写 DATA_PUMP_DIR,
    备份结束后由 finish_export 取回本地。

    参数:
        client: 已连接的数据库客户端（建议 DBA 账号）
        output_path: 用户选择的本地 dump 路径
        log: 日志回调, 可为 None
        allow_temp: 是否允许用本机目录建临时目录对象（远程库传 False）

    返回:
        tuple: (目录对象名, dump 文件名, 清理信息, 错误信息)

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    def _log(text):
        if log:
            log(text)

    token = {'directory': '', 'files': [], 'server_path': '', 'target_path': ''}
    final = Path(str(output_path or ''))
    if not final.name:
        return '', '', token, f'备份输出路径无效: {output_path}'

    # 服务器端文件名必须 ASCII, 中文名导出的 dump 之后 impdp 打不开
    name = ascii_dump_name(final, prefix='dbhelper')
    token['target_path'] = str(final)

    try:
        final.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return '', '', token, f'创建备份目录失败: {e}'

    if allow_temp:
        ok, message = create_directory_object(client, str(final.parent))
        if ok:
            token['directory'] = TEMP_DIRECTORY
            token['server_path'] = str(final.parent / name)
            _log(message)
            return TEMP_DIRECTORY, name, token, ''
        _log(f'无法创建临时目录对象（{message}）, 改为写入 DATA_PUMP_DIR 后取回')

    # 退化方案: 写到服务器默认目录, 结束后尝试取回本地
    token['server_dir'] = server_directory_path(client)
    token['dump_name'] = name
    return DEFAULT_DIRECTORY, name, token, ''


def finish_export(token):
    """备份结束后确认文件已落到用户选择的位置

    参数:
        token: stage_for_export 返回的清理信息

    返回:
        tuple: (是否成功, 提示信息)

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    target = (token or {}).get('target_path') or ''
    server_path = (token or {}).get('server_path') or ''

    if server_path:
        if not os.path.isfile(server_path):
            return False, (f'数据泵未在目标目录生成 dump 文件: {server_path}\n'
                           f'请确认数据库服务进程对该目录有写权限, 或改用 DATA_PUMP_DIR')
        if target and os.path.abspath(server_path) != os.path.abspath(target):
            try:
                os.replace(server_path, target)
            except OSError as e:
                return False, f'dump 文件已生成, 但改名为目标文件名失败: {e}'
        return True, f'dump 文件已保存到: {target}'

    return fetch_dump_file(token.get('server_dir'), token.get('dump_name'), target)


def release_stage(client, token):
    """清理临时目录对象与临时文件（失败不影响主流程）

    参数:
        client: 已连接的数据库客户端
        token: stage_for_import / stage_for_export 返回的清理信息

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    token = token or {}
    if token.get('directory'):
        drop_directory_object(client, token['directory'])
    for path in token.get('files') or []:
        try:
            os.remove(path)
        except OSError:
            pass


# ==================== 远程库（SSH/SFTP 搬运文件） ====================
def remote_server_dir(client):
    """读取 DATA_PUMP_DIR 指向的服务器目录（远程搬运文件的落脚点）

    参数:
        client: 已连接的数据库客户端

    返回:
        tuple: (服务器目录, 提示信息) 读取失败时目录为空串

    作者: user-lwl
    时间: 2026-11-27 08:32
    """
    server_dir = server_directory_path(client)
    if server_dir:
        return server_dir, ''
    return '', ('未能读取 DATA_PUMP_DIR 指向的服务器目录, 无法确定 dump 的存放位置。\n'
                '请确认登录账号可以查询 dba_directories（普通账号需 DBA 授权），'
                '或在数据库服务器上确认 DATA_PUMP_DIR 目录对象存在。')


def stage_for_remote_export(client, output_path, log=None):
    """远程库备份前的准备: 固定写到服务器 DATA_PUMP_DIR

    与本地备份不同, 远程库无法用本机目录建目录对象, 因此统一写
    DATA_PUMP_DIR, 导出完成后由 fetch_remote_export 通过 SFTP 取回。

    参数:
        client: 已连接的数据库客户端
        output_path: 本地目标路径（仅用于生成服务器端文件名）
        log: 日志回调, 可为 None

    返回:
        tuple: (目录对象名, 服务器端文件名, 服务器目录, 错误信息)

    作者: user-lwl
    时间: 2026-11-27 08:32
    """
    directory, dump_name, _token, err = stage_for_export(
        client, output_path, log=log, allow_temp=False)
    if err:
        return '', '', '', err

    server_dir, err = remote_server_dir(client)
    if err:
        return '', '', '', err
    return directory, dump_name, server_dir, ''


def fetch_remote_export(remote_dir, dump_name, local_path, ssh, log=None,
                        cleanup=True):
    """通过 SFTP 把服务器端的 dump 取回本地

    下载采用"临时文件 + 改名 + 大小校验", 失败时服务器上的 dump 保持原样,
    提示里会给出服务器路径, 不会让备份白丢。

    参数:
        remote_dir: 服务器目录（DATA_PUMP_DIR 指向的路径）
        dump_name: 服务器端 dump 文件名
        local_path: 本地保存路径
        ssh: SSH 配置字典（host/port/username/password）
        log: 日志回调, 可为 None
        cleanup: 下载成功后是否删除服务器端 dump

    返回:
        tuple: (是否成功, 提示信息)

    作者: user-lwl
    时间: 2026-11-27 08:32
    """
    from core.remote_transfer import SftpTransfer

    def _log(text):
        if log:
            log(text)

    remote_path = posixpath.join(remote_dir, dump_name)
    _log(f'远程库: dump 已生成在服务器 {remote_path}, 开始通过 SFTP 取回本地')

    sftp = SftpTransfer(**ssh)
    ok, message = sftp.connect()
    if not ok:
        return False, (f'{message}\n'
                       f'dump 已保存在数据库服务器: {remote_path}\n'
                       f'可手工复制到本机, 或在连接属性中配置可用的 SSH 账号后重试')

    try:
        moved, message = sftp.download(remote_path, local_path)
        if not moved:
            return False, (f'{message}\n'
                           f'dump 已保存在数据库服务器: {remote_path}\n'
                           f'可手工复制到本机后重试')

        _log(message)
        if cleanup and sftp.remove(remote_path):
            _log(f'已删除服务器端副本: {remote_path}')
        return True, message
    finally:
        sftp.close()


def upload_for_remote_import(client, file_path, ssh, log=None):
    """远程库还原前把本地 dump 上传到服务器 DATA_PUMP_DIR

    文件名统一转成 ASCII 安全名（与导出侧一致）, 上传后校验大小。

    参数:
        client: 已连接的数据库客户端
        file_path: 本地 dump 文件路径
        ssh: SSH 配置字典（host/port/username/password）
        log: 日志回调, 可为 None

    返回:
        tuple: (目录对象名, 服务器端文件名, 服务器端完整路径, 错误信息)

    作者: user-lwl
    时间: 2026-11-27 08:32
    """
    from core.remote_transfer import SftpTransfer

    def _log(text):
        if log:
            log(text)

    server_dir, err = remote_server_dir(client)
    if err:
        return '', '', '', err

    dump_name = ascii_dump_name(file_path, prefix='dbhelper_imp')
    remote_path = posixpath.join(server_dir, dump_name)

    sftp = SftpTransfer(**ssh)
    ok, message = sftp.connect()
    if not ok:
        return '', '', '', (f'{message}\n'
                            f'还原需要先把 dump 上传到数据库服务器, '
                            f'请在连接属性中配置可用的 SSH 账号')

    try:
        moved, message = sftp.upload(file_path, remote_path)
        if not moved:
            return '', '', '', message
        _log(message)
        return DEFAULT_DIRECTORY, dump_name, remote_path, ''
    finally:
        sftp.close()


def remove_remote_file(ssh, remote_path, log=None):
    """删除服务器端的临时 dump（失败不影响主流程）

    参数:
        ssh: SSH 配置字典
        remote_path: 服务器端路径
        log: 日志回调, 可为 None

    作者: user-lwl
    时间: 2026-11-27 08:32
    """
    from core.remote_transfer import SftpTransfer

    if not remote_path:
        return
    sftp = SftpTransfer(**ssh)
    ok, _message = sftp.connect()
    if not ok:
        return
    try:
        if sftp.remove(remote_path) and log:
            log(f'已删除服务器端临时文件: {remote_path}')
    finally:
        sftp.close()


def user_exists(client, username):
    """判断数据库用户是否存在

    参数:
        client: 数据库客户端
        username: 用户名

    返回:
        bool: 存在返回 True; 查询失败也返回 True（避免误删/误建）

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    name = str(username or '').strip().upper()
    if not name:
        return False
    ok, result = client.execute_sql(
        f"select count(*) from dba_users where username = '{name}'")
    if not ok:
        # 没有 DBA 权限时退回 all_users, 仍然失败就当作存在, 交给导入过程报错
        ok, result = client.execute_sql(
            f"select count(*) from all_users where username = '{name}'")
        if not ok:
            return True
    try:
        return int(result['rows'][0][0]) > 0
    except (KeyError, IndexError, TypeError, ValueError):
        return True


def has_user_admin_privilege(client):
    """判断当前连接是否具备创建/删除用户的权限（重建目标用户的前提）

    DBA 角色在 session_privs 里会展开出 CREATE USER / DROP USER 等系统权限,
    普通业务账号查不到, 因此用它来判断是否该在界面上提供"重建用户"选项。

    参数:
        client: 已连接的数据库客户端

    返回:
        bool: 同时具备 CREATE USER 与 DROP USER 时返回 True

    作者: user-lwl
    时间: 2026-11-25 00:20
    """
    ok, result = client.execute_sql(
        "select privilege from session_privs where privilege in "
        "('CREATE USER', 'ALTER USER', 'DROP USER')")
    if not ok:
        return False
    rows = (result or {}).get('rows') or []
    privileges = {str(row[0]).upper() for row in rows if row}
    return 'CREATE USER' in privileges and 'DROP USER' in privileges


def create_schema_user(client, username, password, log=None):
    """创建数据库用户并授予基本权限（目标用户不存在时使用）

    参数:
        client: 已连接的客户端（需 DBA 权限）
        username: 目标用户名
        password: 新用户密码
        log: 日志回调（接收文本）, 可为 None

    返回:
        tuple: (是否成功, 提示信息)

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    def _log(text):
        if log:
            log(text)

    name = str(username or '').strip().upper()
    if not USER_NAME_PATTERN.match(name):
        return False, f'用户名不合法: {username}'
    if not password:
        return False, '新用户密码不能为空'
    if '"' in password:
        return False, '新用户密码不能包含双引号'

    # 取数据库默认永久表空间
    tablespace = ''
    ok, result = client.execute_sql(
        "select property_value from database_properties "
        "where property_name = 'DEFAULT_PERMANENT_TABLESPACE'")
    if ok and result.get('rows'):
        tablespace = str(result['rows'][0][0] or '')

    sql = f'create user "{name}" identified by "{password}"'
    if tablespace:
        sql += f' default tablespace "{tablespace}" quota unlimited on "{tablespace}"'
    ok, msg = client.execute_sql(sql)
    if not ok:
        return False, f'创建用户 {name} 失败: {msg}'
    _log(f'已创建用户 {name}, 默认表空间: {tablespace or "数据库默认"}')

    ok, msg = client.execute_sql(f'grant connect, resource to "{name}"')
    if not ok:
        return False, f'授予用户 {name} CONNECT/RESOURCE 权限失败: {msg}'
    _log(f'已授予 {name} CONNECT/RESOURCE 权限')
    return True, f'已创建用户 {name}'


def kill_user_sessions(client, username, log=None):
    """杀掉目标用户的所有数据库会话（还原前清场）

    还原（DROP USER / impdp REPLACE）时如果有其它连接占着目标库,
    会报 ORA-01940（无法删除当前有会话连接的用户）或导入冲突;
    这里先查出该用户的所有会话并用 alter system kill session 逐个结束,
    marked for kill 的会话由 PMON 自动清理, 不影响还原继续执行。

    参数:
        client: 已连接的客户端（需 DBA 权限, 如 system）
        username: 目标用户名
        log: 日志回调（接收文本）, 可为 None

    返回:
        tuple: (是否成功, 提示信息); 无会话时也返回成功

    作者: user-lwl
    时间: 2026-11-28 15:30
    """
    def _log(text):
        if log:
            log(text)

    name = str(username or '').strip().upper()
    if not name:
        return True, ''

    # 查出该用户的全部会话（排除当前进程自己的连接）,
    # 需要查 v$session, 权限不足时跳过清场, 由后续 DROP USER 报错兜底
    ok, result = client.execute_sql(
        "select sid, serial#, status from v$session "
        f"where username = '{name}'")
    if not ok:
        return False, (f'查询用户 {name} 的会话失败, 无法自动清理占用连接: {result}\n'
                       f'请确认执行账号有 DBA 权限（如 system）')
    rows = (result or {}).get('rows') or []
    if not rows:
        return True, f'用户 {name} 无占用会话'

    killed = 0
    for sid, serial, status in rows:
        ok, msg = client.execute_sql(
            f'alter system kill session \'{sid},{serial}\' immediate')
        if ok:
            killed += 1
        else:
            text = str(msg)
            # 会话已自行退出/已被标记: 视为清理成功
            if 'ORA-00026' in text or 'ORA-00030' in text or 'ORA-00031' in text:
                killed += 1
            else:
                _log(f'结束会话 {sid},{serial}（{status}）失败: {text}')
    _log(f'已结束用户 {name} 的 {killed}/{len(rows)} 个占用会话')
    return True, f'已结束用户 {name} 的 {killed}/{len(rows)} 个占用会话'


def recreate_schema_user(client, username, password, log=None):
    """删除并重建数据库用户（DROP USER ... CASCADE + CREATE USER）

    数据泵按 schema 导入前先把目标用户清空重建, 可以避免旧对象残留导致
    ORA-00955/ORA-01430 等"对象已存在"错误; 重建后由调用方用 remap_schema
    把 dump 中的原用户映射到该用户。

    参数:
        client: 已连接的客户端（需有 DBA 权限, 如 system）
        username: 目标用户名
        password: 新用户密码
        log: 日志回调（接收文本）, 可为 None

    返回:
        tuple: (是否成功, 提示信息)

    作者: user-lwl
    时间: 2026-11-24 22:55
    """
    def _log(text):
        if log:
            log(text)

    # 统一转大写: Oracle 未加引号的用户名默认大写, 保持与 remap_schema 一致
    name = str(username or '').strip().upper()
    if not USER_NAME_PATTERN.match(name):
        return False, f'用户名不合法: {username}'
    if not password:
        return False, '新用户密码不能为空'
    if '"' in password:
        return False, '新用户密码不能包含双引号'

    # 沿用原用户的默认表空间, 用户不存在时取数据库的默认永久表空间
    tablespace = ''
    ok, result = client.execute_sql(
        f"select default_tablespace from dba_users where username = '{name}'")
    if not ok:
        return False, (f'查询用户 {name} 失败: {result}\n'
                       f'该功能需要 DBA 权限, 请用 system 等有权限的账号执行导入')
    if result.get('rows'):
        tablespace = str(result['rows'][0][0] or '')
    if not tablespace:
        ok, result = client.execute_sql(
            "select property_value from database_properties "
            "where property_name = 'DEFAULT_PERMANENT_TABLESPACE'")
        if ok and result.get('rows'):
            tablespace = str(result['rows'][0][0] or '')

    # 删除用户及其所有对象: 用户本就不存在(ORA-01918)时继续往下创建
    ok, msg = client.execute_sql(f'drop user "{name}" cascade')
    if not ok:
        text = str(msg)
        if 'ORA-01918' in text:
            _log(f'用户 {name} 不存在, 直接创建')
        elif 'ORA-01940' in text:
            # 用户有会话连接: 自动查杀占用会话后重试一次
            _log(f'用户 {name} 被其它会话占用, 自动结束占用会话后重试...')
            kill_user_sessions(client, name, log=_log)
            ok, msg = client.execute_sql(f'drop user "{name}" cascade')
            if not ok:
                return False, (f'删除用户 {name} 失败（已尝试自动结束占用会话）: {msg}\n'
                               f'请断开目标库上的其它连接后重试')
            _log(f'已清理占用会话并删除用户 {name}（含其下所有对象）')
        else:
            return False, f'删除用户 {name} 失败: {text}'
    else:
        _log(f'已删除用户 {name}（含其下所有对象）')

    sql = f'create user "{name}" identified by "{password}"'
    if tablespace:
        sql += f' default tablespace "{tablespace}" quota unlimited on "{tablespace}"'
    ok, msg = client.execute_sql(sql)
    if not ok:
        return False, f'创建用户 {name} 失败: {msg}'
    _log(f'已创建用户 {name}, 默认表空间: {tablespace or "数据库默认"}')

    # impdp 导入表/索引等对象需要基本权限
    ok, msg = client.execute_sql(f'grant connect, resource to "{name}"')
    if not ok:
        return False, f'授予用户 {name} CONNECT/RESOURCE 权限失败: {msg}'
    _log(f'已授予 {name} CONNECT/RESOURCE 权限')

    return True, f'已重建用户 {name}'


class OracleDumpRunner:
    """Oracle 数据泵/经典导出执行器

    封装 expdp/impdp/imp 命令构建与执行, 输出日志通过回调转发。
    """

    def __init__(self):
        self.executor = CommandExecutor()

    def set_output_callback(self, callback):
        """设置标准输出回调

        参数:
            callback: 回调函数（接收文本）
        """
        self.executor.set_output_callback(callback)

    def set_error_callback(self, callback):
        """设置错误输出回调

        参数:
            callback: 回调函数（接收文本）
        """
        self.executor.set_error_callback(callback)

    def set_completion_callback(self, callback):
        """设置完成回调

        参数:
            callback: 回调函数（成功标志, 消息）
        """
        self.executor.set_completion_callback(callback)

    def is_running(self):
        """判断是否有命令正在执行

        返回:
            bool: 运行中返回 True
        """
        return self.executor.is_running

    def cancel(self):
        """取消当前执行的命令

        返回:
            bool: 取消成功返回 True

        作者: user-lwl
        时间: 2026-11-24 23:55
        """
        return self.executor.cancel()

    def backup(self, conn_info, dump_path, tables=None, directory=DEFAULT_DIRECTORY,
               dump_name=None, schemas=None):
        """执行数据泵备份（expdp）

        参数:
            conn_info: 连接信息（需含 username/password/host/port/sid）
            dump_path: 本地 dmp 路径（仅用于确定服务器端文件名）
            tables: 表名列表（None 表示当前用户全部对象）
            directory: Oracle 目录对象名
            dump_name: 服务器端 dump 文件名（None 表示取 dump_path 的文件名）
            schemas: 要导出的 Schema（用 system 等 DBA 账号导出业务用户时必填）

        返回:
            bool: 命令是否执行成功

        作者: user-lwl
        时间: 2026-11-24 23:55
        """
        info = self._conn_info(conn_info)
        return self.executor.execute_backup_command(
            info, dump_path, tables, directory, dump_name, schemas)

    def export_exp(self, conn_info, dump_path, tables=None, owner=None):
        """执行经典导出（exp, 客户端直写本地文件）

        与 expdp 不同, exp 的 dump 写在运行命令的客户端本机, 不需要目录对象,
        也不需要 SSH; 远程数据库同样可用。代价是官方已不推荐（12c 起
        desupported）, 新版本对象可能导出不完整。

        参数:
            conn_info: 连接信息（需含 username/password/host/port/sid）
            dump_path: 本地 dmp 保存路径
            tables: 表名列表（None 表示按 owner 导出整个用户）
            owner: 要导出的用户名（tables 为空时生效）

        返回:
            bool: 命令是否执行成功

        作者: user-lwl
        时间: 2026-11-27 09:04
        """
        info = self._conn_info(conn_info)
        return self.executor.execute_exp_command(info, dump_path, tables, owner)

    def restore(self, conn_info, dump_path, tables=None,
                directory=DEFAULT_DIRECTORY, table_exists_action="REPLACE",
                remap_schema=None, dump_name=None):
        """执行数据泵还原（impdp）

        参数:
            conn_info: 连接信息
            dump_path: 服务器端 dmp 文件路径（取文件名）
            tables: 表名列表
            directory: Oracle 目录对象名
            table_exists_action: 表已存在时的处理方式（REPLACE/APPEND/SKIP/TRUNCATE）
            remap_schema: 用户映射（原用户:目标用户）
            dump_name: 服务器端 dump 文件名（None 表示取 dump_path 的文件名）

        返回:
            bool: 命令是否执行成功
        """
        info = self._conn_info(conn_info)
        return self.executor.execute_restore_command(
            info, dump_path, tables, directory, table_exists_action, remap_schema,
            dump_name)

    def import_exp(self, conn_info, dump_file, from_user=None, to_user=None,
                   tables=None):
        """导入经典 exp 导出文件（imp, 客户端直接读本地文件, 不需要目录对象）

        参数:
            conn_info: 连接信息
            dump_file: 本地 dump 文件路径
            from_user: dump 中的原用户名
            to_user: 目标用户名（为空表示导入到原用户）
            tables: 表名列表（None 表示全部）

        返回:
            bool: 命令是否执行成功

        作者: user-lwl
        时间: 2026-11-24 23:55
        """
        info = self._conn_info(conn_info)
        return self.executor.execute_import_command(
            info, dump_file, from_user, to_user, tables)

    @staticmethod
    def _conn_info(conn_info):
        """把界面上的连接信息转成命令执行器需要的字段

        参数:
            conn_info: 连接信息（可能用 database 代替 sid）

        返回:
            dict: 含 username/password/host/port/sid

        作者: user-lwl
        时间: 2026-11-24 23:55
        """
        return {
            'username': conn_info.get('username', ''),
            'password': conn_info.get('password', ''),
            'host': conn_info.get('host', ''),
            'port': conn_info.get('port', 1521),
            'sid': conn_info.get('sid') or conn_info.get('database', ''),
        }
