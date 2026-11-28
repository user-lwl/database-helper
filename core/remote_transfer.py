# -*- coding: utf-8 -*-
"""
远程文件传输模块（SSH / SFTP）

Oracle 数据泵（expdp/impdp）只能读写数据库服务器端目录对象指向的文件,
当数据库在另一台机器（例如 Linux）时, 必须有人把 dump 文件在本地与服务器
之间搬运。本模块封装 paramiko 的 SFTP 能力: 连接、目录探测、上传/下载,
传输统一走"临时文件 + 改名", 结束后比对文件大小, 避免出现半截文件。

作者: user-lwl
时间: 2026-11-27 08:32
"""

import os
import posixpath
import stat

# SSH 默认端口
DEFAULT_SSH_PORT = 22

# 连接与认证超时（秒）
CONNECT_TIMEOUT = 15

# 传输过程中的临时后缀（成功后改名, 失败则删除）
TEMP_SUFFIX = '.dbhelper.part'


def sftp_available():
    """判断本机是否已安装 paramiko（SFTP 依赖）

    返回:
        bool: 可用返回 True

    作者: user-lwl
    时间: 2026-11-27 08:32
    """
    try:
        import paramiko  # noqa: F401
    except Exception:
        return False
    return True


def ssh_settings(conn_info):
    """从连接信息里取出 SSH 配置

    连接信息中保存为 ssh_host / ssh_port / ssh_username / ssh_password,
    未配置时返回 None（调用方据此提示用户先配置）。

    参数:
        conn_info: 连接信息字典

    返回:
        dict: {host, port, username, password}, 未配置返回 None

    作者: user-lwl
    时间: 2026-11-27 08:32
    """
    info = conn_info or {}
    host = str(info.get('ssh_host') or '').strip()
    username = str(info.get('ssh_username') or '').strip()
    if not host or not username:
        return None

    try:
        port = int(info.get('ssh_port') or DEFAULT_SSH_PORT)
    except (TypeError, ValueError):
        port = DEFAULT_SSH_PORT

    return {
        'host': host,
        'port': port,
        'username': username,
        'password': info.get('ssh_password') or '',
    }


class SftpTransfer:
    """SFTP 传输客户端

    用法:
        sftp = SftpTransfer(**settings)
        ok, message = sftp.connect()
        if ok:
            ok, message = sftp.download('/u01/dpdump/a.dmp', r'D:\\bak\\a.dmp')
        sftp.close()
    """

    def __init__(self, host, port=DEFAULT_SSH_PORT, username='', password='',
                 timeout=CONNECT_TIMEOUT):
        """保存连接参数（真正连接在 connect 中完成）

        参数:
            host: SSH 主机
            port: SSH 端口
            username: SSH 用户名
            password: SSH 密码（为空时尝试本机密钥/agent）
            timeout: 连接超时（秒）

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        self.host = str(host or '').strip()
        self.port = int(port or DEFAULT_SSH_PORT)
        self.username = str(username or '').strip()
        self.password = password or ''
        self.timeout = timeout
        self.client = None
        self.sftp = None

    # ================= 连接管理 =================
    def connect(self):
        """建立 SSH 连接并打开 SFTP 通道

        返回:
            tuple: (是否成功, 提示信息)

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        if not self.host or not self.username:
            return False, '未配置 SSH 主机或用户名'

        try:
            import paramiko
        except Exception:
            return False, ('缺少 SSH 组件 paramiko, 请先安装: '
                           'pip install paramiko（打包版已内置）')

        client = paramiko.SSHClient()
        # 首次连接自动接受主机公钥: 桌面工具无需用户手工维护 known_hosts
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        # 有密码时只走密码认证, 避免本机 agent 里的其它密钥先被尝试导致认证失败
        use_keys = not self.password

        try:
            client.connect(
                hostname=self.host,
                port=self.port,
                username=self.username,
                password=self.password or None,
                timeout=self.timeout,
                banner_timeout=self.timeout,
                auth_timeout=self.timeout,
                look_for_keys=use_keys,
                allow_agent=use_keys,
            )
        except Exception as e:
            try:
                client.close()
            except Exception:
                pass
            return False, f'SSH 连接失败（{self.username}@{self.host}:{self.port}）: {e}'

        try:
            self.sftp = client.open_sftp()
        except Exception as e:
            try:
                client.close()
            except Exception:
                pass
            return False, f'打开 SFTP 通道失败: {e}'

        self.client = client
        return True, f'SSH 已连接: {self.username}@{self.host}:{self.port}'

    def close(self):
        """关闭 SFTP 通道与 SSH 连接（失败忽略）

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        for target in (self.sftp, self.client):
            if target is None:
                continue
            try:
                target.close()
            except Exception:
                pass
        self.sftp = None
        self.client = None

    # ================= 服务器端检查 =================
    def is_dir(self, remote_path):
        """判断服务器路径是否为目录

        参数:
            remote_path: 服务器端路径

        返回:
            bool: 是目录返回 True

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        try:
            return stat.S_ISDIR(self.sftp.stat(remote_path).st_mode)
        except Exception:
            return False

    def exists(self, remote_path):
        """判断服务器文件是否存在

        参数:
            remote_path: 服务器端路径

        返回:
            bool: 存在返回 True

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        try:
            self.sftp.stat(remote_path)
            return True
        except Exception:
            return False

    def remote_size(self, remote_path):
        """读取服务器端文件大小

        参数:
            remote_path: 服务器端路径

        返回:
            int: 字节数, 读取失败返回 -1

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        try:
            return int(self.sftp.stat(remote_path).st_size)
        except Exception:
            return -1

    def check_writable(self, remote_dir):
        """检查目录是否可写（写入并删除一个探针文件）

        参数:
            remote_dir: 服务器端目录

        返回:
            tuple: (是否可写, 提示信息)

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        if not self.is_dir(remote_dir):
            return False, f'服务器目录不存在或不可访问: {remote_dir}'

        probe = posixpath.join(remote_dir, f'.dbhelper_write_test_{os.getpid()}')
        try:
            with self.sftp.open(probe, 'wb') as handle:
                handle.write(b'ok')
            self.sftp.remove(probe)
        except Exception as e:
            return False, f'服务器目录不可写: {remote_dir}（{e}）'
        return True, '服务器目录可写'

    def free_space(self, remote_dir):
        """查询目录所在磁盘剩余空间（尽力而为）

        通过 `df -Pk` 解析, 读取失败返回 None, 调用方不做强校验。

        参数:
            remote_dir: 服务器端目录

        返回:
            int: 剩余字节数, 未知返回 None

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        if self.client is None:
            return None
        try:
            command = f"df -Pk '{str(remote_dir).replace(chr(39), '')}'"
            _stdin, stdout, _stderr = self.client.exec_command(command, timeout=10)
            lines = stdout.read().decode('utf-8', errors='replace').splitlines()
            if len(lines) >= 2:
                parts = lines[-1].split()
                if len(parts) >= 4 and parts[3].isdigit():
                    return int(parts[3]) * 1024
        except Exception:
            return None
        return None

    # ================= 传输 =================
    def upload(self, local_path, remote_path, progress_cb=None):
        """把本地文件上传到服务器

        先写到 `文件名.dbhelper.part`, 校验大小一致后再改名为目标文件,
        中途失败会删除临时文件, 服务器上不会留下半截 dump。

        参数:
            local_path: 本地文件路径
            remote_path: 服务器端目标路径
            progress_cb: 进度回调 (已传输字节, 总字节), 可为 None

        返回:
            tuple: (是否成功, 提示信息)

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        local_path = str(local_path or '')
        remote_path = str(remote_path or '')

        if not os.path.isfile(local_path):
            return False, f'本地文件不存在: {local_path}'
        if not remote_path:
            return False, '未指定服务器端目标路径'

        total = os.path.getsize(local_path)
        temp_path = remote_path + TEMP_SUFFIX

        def _progress(done, size):
            if progress_cb:
                progress_cb(done, size)

        try:
            self._mkdir_for(remote_path)
            self.sftp.put(local_path, temp_path, callback=_progress)
        except Exception as e:
            self._remove_quietly(temp_path)
            return False, f'上传到服务器失败: {e}'

        uploaded = self.remote_size(temp_path)
        if uploaded != total:
            self._remove_quietly(temp_path)
            return False, (f'上传后大小不一致（本地 {total} 字节, 服务器 {uploaded} 字节）, '
                           f'已删除服务器上的临时文件, 请重试')

        try:
            self._remove_quietly(remote_path)
            self.sftp.rename(temp_path, remote_path)
        except Exception as e:
            self._remove_quietly(temp_path)
            return False, f'上传完成但改名失败: {e}'

        return True, f'已上传到服务器: {remote_path}（{total / 1024 / 1024:.1f} MB）'

    def download(self, remote_path, local_path, progress_cb=None):
        """把服务器文件下载到本地

        先写到 `本地名.dbhelper.part`, 校验大小一致后再改名为目标文件,
        中途失败会删除临时文件, 本地不会留下半截 dump。

        参数:
            remote_path: 服务器端文件路径
            local_path: 本地保存路径
            progress_cb: 进度回调 (已传输字节, 总字节), 可为 None

        返回:
            tuple: (是否成功, 提示信息)

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        remote_path = str(remote_path or '')
        local_path = str(local_path or '')

        if not remote_path or not local_path:
            return False, '未指定服务器文件或本地保存路径'

        total = self.remote_size(remote_path)
        if total < 0:
            return False, f'服务器上找不到文件: {remote_path}'

        parent = os.path.dirname(os.path.abspath(local_path))
        try:
            os.makedirs(parent, exist_ok=True)
        except OSError as e:
            return False, f'创建本地目录失败: {e}'

        temp_local = local_path + TEMP_SUFFIX

        def _progress(done, size):
            if progress_cb:
                progress_cb(done, size)

        try:
            self.sftp.get(remote_path, temp_local, callback=_progress)
        except Exception as e:
            self._remove_local_quietly(temp_local)
            return False, f'从服务器下载失败: {e}'

        local_size = os.path.getsize(temp_local) if os.path.isfile(temp_local) else -1
        if local_size != total:
            self._remove_local_quietly(temp_local)
            return False, (f'下载后大小不一致（服务器 {total} 字节, 本地 {local_size} 字节）, '
                           f'已删除本地临时文件, 请重试')

        try:
            os.replace(temp_local, local_path)
        except OSError as e:
            self._remove_local_quietly(temp_local)
            return False, f'下载完成但保存为目标文件失败: {e}'

        return True, f'已保存到本地: {local_path}（{total / 1024 / 1024:.1f} MB）'

    def remove(self, remote_path):
        """删除服务器文件

        参数:
            remote_path: 服务器端路径

        返回:
            bool: 删除成功（或文件本来不存在）返回 True

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        if not self.exists(remote_path):
            return True
        try:
            self.sftp.remove(remote_path)
            return True
        except Exception:
            return False

    # ================= 内部工具 =================
    def _mkdir_for(self, remote_path):
        """确保目标文件的上级目录存在

        兼容 Windows 服务端: 形如 C:/backup/dpdump 的盘符路径不能按 POSIX
        根目录逐级拼接(会拼出 /C: 这种无效路径), 改为从盘符本身开始逐级创建;
        反斜杠路径(D:\\backup)先统一成正斜杠再解析, 否则 posixpath 拆不出目录。

        参数:
            remote_path: 服务器端文件路径

        作者: user-lwl
        时间: 2026-11-27 09:40
        """
        remote_dir = posixpath.dirname(
            str(remote_path or '').replace('\\', '/')).rstrip('/')
        if not remote_dir or self.is_dir(remote_dir):
            return

        parts = [part for part in remote_dir.split('/') if part]

        # 盘符(C:/...)作为起点时不能再加前导斜杠, 否则 Windows 上是无效路径
        current = ''
        if parts and len(parts[0]) == 2 and parts[0][1] == ':':
            current = parts.pop(0)

        for part in parts:
            current = f'{current}/{part}' if current else f'/{part}'
            if not self.is_dir(current):
                self.sftp.mkdir(current)

    def _remove_quietly(self, remote_path):
        """删除服务器文件（失败忽略）

        参数:
            remote_path: 服务器端路径

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        try:
            self.sftp.remove(remote_path)
        except Exception:
            pass

    @staticmethod
    def _remove_local_quietly(local_path):
        """删除本地文件（失败忽略）

        参数:
            local_path: 本地路径

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        try:
            os.remove(local_path)
        except OSError:
            pass


def test_connection(settings, remote_dir=None):
    """测试 SSH 连接（可选顺带校验目录可写）

    参数:
        settings: ssh_settings() 返回的字典
        remote_dir: 需要校验的服务器目录, 可为 None

    返回:
        tuple: (是否成功, 提示信息)

    作者: user-lwl
    时间: 2026-11-27 08:32
    """
    if not settings:
        return False, '未配置 SSH 主机或用户名'

    sftp = SftpTransfer(**settings)
    ok, message = sftp.connect()
    if not ok:
        return False, message

    try:
        if remote_dir:
            return sftp.check_writable(remote_dir)
        return True, message
    finally:
        sftp.close()
