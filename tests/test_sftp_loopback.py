# -*- coding: utf-8 -*-
"""
SFTP 传输本机回环测试

在 127.0.0.1 上启动一个真实的 paramiko SFTP 服务端（临时目录作为根目录）,
用 core.remote_transfer.SftpTransfer 走真实的 SSH 握手、上传、下载、改名、
删除, 验证参数与 paramiko 版本兼容, 且文件内容/大小校验逻辑在真实链路上成立。

运行: python tests/test_sftp_loopback.py
作者: user-lwl
时间: 2026-11-27 08:32
"""

import logging
import os
import shutil
import socket
import stat
import sys
import tempfile
import threading
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import paramiko

# 服务端线程在连接异常中断时会打印 protocol banner 堆栈, 测试中屏蔽掉
logging.getLogger('paramiko').setLevel(logging.CRITICAL)

from core.remote_transfer import SftpTransfer, TEMP_SUFFIX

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


class DemoServer(paramiko.ServerInterface):
    """只接受 demo/demo 密码认证的 SSH 服务端"""

    def check_auth_password(self, username, password):
        if username == 'demo' and password == 'demo':
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return 'password'

    def check_channel_request(self, kind, chanid):
        if kind == 'session':
            return paramiko.OPEN_SUCCEEDED
        return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED


class DemoFilesystem(paramiko.SFTPServerInterface):
    """把 SFTP 根目录映射到本地临时目录的文件系统接口"""

    ROOT = ''

    def _real(self, path):
        return os.path.join(self.ROOT, str(path).lstrip('/'))

    def list_folder(self, path):
        try:
            return [paramiko.SFTPAttributes.from_stat(
                os.stat(os.path.join(self._real(path), name)), name)
                for name in os.listdir(self._real(path))]
        except OSError as e:
            return paramiko.SFTPServer.convert_errno(e.errno)

    def stat(self, path):
        try:
            return paramiko.SFTPAttributes.from_stat(os.stat(self._real(path)))
        except OSError as e:
            return paramiko.SFTPServer.convert_errno(e.errno)

    def lstat(self, path):
        return self.stat(path)

    def open(self, path, flags, attr):
        real_path = self._real(path)
        writable = bool(flags & (os.O_WRONLY | os.O_RDWR))
        try:
            handle_file = open(real_path, 'wb' if writable else 'rb')
        except OSError as e:
            return paramiko.SFTPServer.convert_errno(e.errno)

        handle = paramiko.SFTPHandle(flags)
        if writable:
            handle.writefile = handle_file
        else:
            handle.readfile = handle_file
        return handle

    def remove(self, path):
        try:
            os.remove(self._real(path))
            return paramiko.SFTP_OK
        except OSError as e:
            return paramiko.SFTPServer.convert_errno(e.errno)

    def rename(self, oldpath, newpath):
        try:
            os.replace(self._real(oldpath), self._real(newpath))
            return paramiko.SFTP_OK
        except OSError as e:
            return paramiko.SFTPServer.convert_errno(e.errno)

    def mkdir(self, path, attr):
        try:
            os.mkdir(self._real(path))
            return paramiko.SFTP_OK
        except OSError as e:
            return paramiko.SFTPServer.convert_errno(e.errno)


class LoopbackServer:
    """本机 SFTP 服务端（后台线程）"""

    def __init__(self, root):
        self.root = root
        self.host_key = paramiko.RSAKey.generate(2048)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.running = True

    def start(self):
        self.thread.start()

    def _serve(self):
        try:
            client_sock, _addr = self.sock.accept()
        except OSError:
            return

        DemoFilesystem.ROOT = self.root
        transport = paramiko.Transport(client_sock)
        transport.add_server_key(self.host_key)
        transport.set_subsystem_handler('sftp', paramiko.SFTPServer, DemoFilesystem)
        try:
            transport.start_server(server=DemoServer())
            while self.running and transport.is_active():
                transport.join(0.2)
        except Exception:
            pass
        finally:
            try:
                transport.close()
            except Exception:
                pass

    def stop(self):
        self.running = False
        try:
            self.sock.close()
        except OSError:
            pass


def test_roundtrip():
    """真实 SFTP 链路上的上传/下载/删除"""
    root = tempfile.mkdtemp(prefix='dbhelper_sftp_server_')
    work_dir = tempfile.mkdtemp(prefix='dbhelper_sftp_client_')
    os.makedirs(os.path.join(root, 'dpdump'), exist_ok=True)

    server = LoopbackServer(root)
    server.start()

    transfer = SftpTransfer('127.0.0.1', server.port, 'demo', 'demo')
    try:
        ok, message = transfer.connect()
        check("回环 SSH 连接成功", ok, message)
        if not ok:
            return

        ok, message = transfer.check_writable('/dpdump')
        check("回环目录可写", ok, message)

        # 上传: 带大小校验与临时文件改名
        local_upload = os.path.join(work_dir, 'up.dmp')
        payload = b'0123456789' * 1024
        with open(local_upload, 'wb') as handle:
            handle.write(payload)

        ok, message = transfer.upload(local_upload, '/dpdump/up.dmp')
        check("回环上传成功", ok, message)
        check("服务器落盘大小正确",
              os.path.getsize(os.path.join(root, 'dpdump', 'up.dmp')) == len(payload))
        check("上传未残留临时文件",
              not os.path.exists(os.path.join(root, 'dpdump', 'up.dmp' + TEMP_SUFFIX)))

        # 下载: 同样校验大小, 内容一致
        local_download = os.path.join(work_dir, 'down.dmp')
        ok, message = transfer.download('/dpdump/up.dmp', local_download)
        check("回环下载成功", ok, message)
        downloaded = open(local_download, 'rb').read() if os.path.isfile(local_download) else b''
        check("下载内容一致", downloaded == payload)
        check("下载未残留临时文件", not os.path.exists(local_download + TEMP_SUFFIX))

        # 删除 + 错误路径
        check("删除服务器文件", transfer.remove('/dpdump/up.dmp'))
        check("删除后文件不存在", not transfer.exists('/dpdump/up.dmp'))
        ok, message = transfer.download('/dpdump/missing.dmp',
                                        os.path.join(work_dir, 'missing.dmp'))
        check("下载不存在文件时失败", not ok and '找不到文件' in message, message)

        # 认证失败路径
        bad = SftpTransfer('127.0.0.1', server.port, 'demo', 'wrong')
        ok, message = bad.connect()
        check("密码错误时连接失败", not ok and 'SSH 连接失败' in message, message)
        bad.close()
    finally:
        transfer.close()
        server.stop()
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(work_dir, ignore_errors=True)


class FakeSftp:
    """记录 mkdir 调用的假 SFTP 通道（只验证路径拼装, 不建立真实连接）"""

    def __init__(self, existing=None):
        """保存已存在的目录集合

        参数:
            existing: 初始已存在的目录列表
        """
        self.dirs = set(existing or ())
        self.mkdirs = []

    def stat(self, path):
        """只认已注册的目录, 其余一律当作不存在"""
        if path not in self.dirs:
            raise IOError(f'no such directory: {path}')
        return types.SimpleNamespace(st_mode=stat.S_IFDIR | 0o755)

    def mkdir(self, path, attr=None):
        """记录创建动作并登记为已存在"""
        self.mkdirs.append(path)
        self.dirs.add(path)


def test_mkdir_for_drive_path():
    """目录自动创建要兼容 Windows 盘符路径与反斜杠路径

    目录已存在时走不到这段逻辑, 所以这里用假通道直接验证拼装结果:
    盘符路径必须从 C: 开始, 不能拼出 /C: 这种 Windows 上的无效路径。
    """
    transfer = SftpTransfer('127.0.0.1', 22, 'demo', 'demo')

    # Windows 正斜杠盘符路径
    transfer.sftp = FakeSftp()
    transfer._mkdir_for('C:/backup/dpdump/a.dmp')
    check("盘符路径从盘符开始逐级创建",
          transfer.sftp.mkdirs == ['C:/backup', 'C:/backup/dpdump'],
          transfer.sftp.mkdirs)
    check("盘符路径不生成无效的 /C:",
          '/C:' not in transfer.sftp.mkdirs, transfer.sftp.mkdirs)

    # Windows 反斜杠路径: 先统一成正斜杠再解析
    transfer.sftp = FakeSftp()
    transfer._mkdir_for(r'D:\oracle\dpdump\a.dmp')
    check("反斜杠路径按正斜杠逐级创建",
          transfer.sftp.mkdirs == ['D:/oracle', 'D:/oracle/dpdump'],
          transfer.sftp.mkdirs)

    # Linux 绝对路径保持原有行为不变
    transfer.sftp = FakeSftp()
    transfer._mkdir_for('/u01/dpdump/a.dmp')
    check("POSIX 路径保持原有根目录拼接",
          transfer.sftp.mkdirs == ['/u01', '/u01/dpdump'], transfer.sftp.mkdirs)

    # 目标目录已存在时不做任何创建
    transfer.sftp = FakeSftp(['C:/backup/dpdump'])
    transfer._mkdir_for('C:/backup/dpdump/a.dmp')
    check("目标目录已存在时不重复创建", transfer.sftp.mkdirs == [],
          transfer.sftp.mkdirs)


def main():
    """执行回环测试"""
    test_mkdir_for_drive_path()
    test_roundtrip()

    print("=" * 50)
    if FAILED:
        print(f"失败 {len(FAILED)} 项: {', '.join(FAILED)}")
        sys.exit(1)
    print("全部通过")
    sys.exit(0)


if __name__ == '__main__':
    main()
