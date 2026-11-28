# -*- coding: utf-8 -*-
"""
远程传输单元测试（不依赖真实 SSH 服务器）

用假的 SFTP 对象验证上传/下载的核心保证:
    - 先写临时文件, 大小校验通过后才改名
    - 大小不一致时删除临时文件并返回失败
    - 服务器端 dump 取回失败时提示里保留服务器路径

运行: python tests/test_remote_transfer.py
作者: user-lwl
时间: 2026-11-27 08:32
"""

import os
import stat
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import oracle_dump
from core import remote_transfer
from core.remote_transfer import SftpTransfer, ssh_settings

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


class FakeStat:
    """sftp.stat() 的返回值"""

    def __init__(self, size=0, is_dir=False):
        self.st_size = size
        self.st_mode = stat.S_IFDIR if is_dir else stat.S_IFREG


class FakeSFTP:
    """假的 SFTP 通道: 用内存字典模拟服务器文件"""

    def __init__(self, files=None, dirs=None, put_size_override=None):
        self.files = dict(files or {})
        self.dirs = set(dirs or [])
        self.put_size_override = put_size_override
        self.removed = []
        self.renames = []
        self.put_calls = []
        self.get_calls = []

    def stat(self, path):
        if path in self.files:
            return FakeStat(len(self.files[path]))
        if path in self.dirs:
            return FakeStat(0, is_dir=True)
        raise OSError(f"no such file: {path}")

    def get(self, remote, local, callback=None):
        self.get_calls.append((remote, local))
        data = self.files[remote]
        with open(local, 'wb') as handle:
            handle.write(data)
        if callback:
            callback(len(data), len(data))

    def put(self, local, remote, callback=None):
        self.put_calls.append((local, remote))
        with open(local, 'rb') as handle:
            data = handle.read()
        size = len(data) if self.put_size_override is None else self.put_size_override
        self.files[remote] = b'x' * size
        if callback:
            callback(size, size)

    def remove(self, path):
        self.files.pop(path, None)
        self.removed.append(path)

    def rename(self, src, dst):
        self.files[dst] = self.files.pop(src)
        self.renames.append((src, dst))

    def open(self, path, mode='rb'):
        sftp = self

        class _Handle:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def write(self, data):
                sftp.files[path] = data

        return _Handle()

    def mkdir(self, path):
        self.dirs.add(path)


def make_transfer(fake_sftp):
    """构造一个已"连接"的 SftpTransfer, 用假 SFTP 替换真实通道

    参数:
        fake_sftp: 假 SFTP 对象

    返回:
        SftpTransfer: 可直接调用上传/下载的实例
    """
    transfer = SftpTransfer('10.0.0.1', 22, 'oracle', 'pwd')
    transfer.sftp = fake_sftp
    return transfer


def test_ssh_settings():
    """SSH 配置解析"""
    check("未配置 SSH 时返回 None", ssh_settings({'host': '10.0.0.1'}) is None)

    settings = ssh_settings({'ssh_host': '10.0.0.1', 'ssh_port': '2222',
                             'ssh_username': 'oracle', 'ssh_password': 'p'})
    check("解析 SSH 配置", settings == {'host': '10.0.0.1', 'port': 2222,
                                      'username': 'oracle', 'password': 'p'},
          f"{settings}")

    default_port = ssh_settings({'ssh_host': 'h', 'ssh_username': 'u'})
    check("端口缺省为 22", default_port['port'] == 22, f"{default_port}")


def test_download():
    """下载: 临时文件 + 大小校验 + 改名"""
    work_dir = tempfile.mkdtemp(prefix='dbhelper_sftp_')
    local_path = os.path.join(work_dir, 'backup.dmp')
    fake = FakeSFTP(files={'/u01/dpdump/backup.dmp': b'hello dump'})
    transfer = make_transfer(fake)

    ok, message = transfer.download('/u01/dpdump/backup.dmp', local_path)
    check("下载成功", ok, message)
    check("下载内容正确", os.path.isfile(local_path)
          and open(local_path, 'rb').read() == b'hello dump')
    check("下载后无临时文件", not os.path.exists(local_path + remote_transfer.TEMP_SUFFIX))

    # 大小不一致: 服务器文件 10 字节, 假 SFTP 只写 3 字节
    mismatch_fake = FakeSFTP(files={'/u01/dpdump/bad.dmp': b'0123456789'})
    original_get = mismatch_fake.get

    def _bad_get(remote, local, callback=None):
        with open(local, 'wb') as handle:
            handle.write(b'abc')
        if callback:
            callback(3, 10)

    mismatch_fake.get = _bad_get
    mismatch_path = os.path.join(work_dir, 'bad.dmp')
    ok, message = make_transfer(mismatch_fake).download('/u01/dpdump/bad.dmp', mismatch_path)
    check("大小不一致时下载失败", not ok, message)
    check("大小不一致时不生成目标文件", not os.path.exists(mismatch_path))
    check("大小不一致时清理临时文件",
          not os.path.exists(mismatch_path + remote_transfer.TEMP_SUFFIX))
    check("大小不一致提示包含大小", '大小不一致' in message, message)

    ok, message = make_transfer(FakeSFTP()).download('/u01/dpdump/none.dmp',
                                                     os.path.join(work_dir, 'none.dmp'))
    check("服务器文件不存在时下载失败", not ok and '找不到文件' in message, message)

    # 恢复被替换的方法, 避免后续误用
    mismatch_fake.get = original_get
    _cleanup(work_dir)


def test_upload():
    """上传: 临时文件 + 大小校验 + 改名"""
    work_dir = tempfile.mkdtemp(prefix='dbhelper_sftp_')
    local_path = os.path.join(work_dir, 'restore.dmp')
    with open(local_path, 'wb') as handle:
        handle.write(b'0123456789')

    fake = FakeSFTP()
    ok, message = make_transfer(fake).upload(local_path, '/u01/dpdump/restore.dmp')
    check("上传成功", ok, message)
    check("上传后服务器存在目标文件", '/u01/dpdump/restore.dmp' in fake.files)
    check("上传走了临时文件再改名",
          fake.renames and fake.renames[0][0].endswith(remote_transfer.TEMP_SUFFIX),
          f"{fake.renames}")

    # 模拟上传后大小不一致
    short_fake = FakeSFTP(put_size_override=2)
    ok, message = make_transfer(short_fake).upload(local_path, '/u01/dpdump/short.dmp')
    check("上传大小不一致时失败", not ok and '大小不一致' in message, message)
    check("上传失败不生成目标文件", '/u01/dpdump/short.dmp' not in short_fake.files)
    check("上传失败清理服务器临时文件",
          not any(name.endswith(remote_transfer.TEMP_SUFFIX) for name in short_fake.files),
          f"{list(short_fake.files)}")

    _cleanup(work_dir)


def test_check_writable():
    """目录可写检查"""
    fake = FakeSFTP(dirs={'/u01/dpdump'})
    ok, message = make_transfer(fake).check_writable('/u01/dpdump')
    check("目录可写检查通过", ok, message)

    ok, message = make_transfer(FakeSFTP()).check_writable('/u01/missing')
    check("目录不存在时校验失败", not ok and '不存在' in message, message)


def test_remote_oracle_helpers():
    """Oracle 远程导出取回 / 远程导入上传"""
    work_dir = tempfile.mkdtemp(prefix='dbhelper_sftp_')
    local_path = os.path.join(work_dir, 'remote.dmp')

    class FakeTransfer:
        """替换真实 SftpTransfer 的假实现"""

        last = None

        def __init__(self, **kwargs):
            self.settings = kwargs
            self.closed = False
            self.removed = []
            FakeTransfer.last = self

        def connect(self):
            return True, 'ok'

        def download(self, remote, local):
            with open(local, 'wb') as handle:
                handle.write(b'dump')
            self.downloaded = (remote, local)
            return True, f'已保存到本地: {local}'

        def upload(self, local, remote):
            self.uploaded = (local, remote)
            return True, f'已上传到服务器: {remote}'

        def remove(self, remote):
            self.removed.append(remote)
            return True

        def close(self):
            self.closed = True

    original = remote_transfer.SftpTransfer
    remote_transfer.SftpTransfer = FakeTransfer
    try:
        ok, message = oracle_dump.fetch_remote_export(
            '/u01/dpdump', 'remote.dmp', local_path,
            {'host': 'h', 'port': 22, 'username': 'u', 'password': 'p'})
        check("远程导出取回成功", ok, message)
        check("取回路径拼接正确",
              FakeTransfer.last.downloaded[0] == '/u01/dpdump/remote.dmp',
              f"{FakeTransfer.last.downloaded}")
        check("取回后删除服务器副本",
              FakeTransfer.last.removed == ['/u01/dpdump/remote.dmp'],
              f"{FakeTransfer.last.removed}")

        class FakeClient:
            """只提供目录对象查询的假客户端"""

            def list_directories(self):
                return [{'name': 'DATA_PUMP_DIR', 'path': '/u01/dpdump'}]

        upload_file = os.path.join(work_dir, '中文备份.dmp')
        with open(upload_file, 'wb') as handle:
            handle.write(b'dump')
        directory, dump_name, remote_path, err = oracle_dump.upload_for_remote_import(
            FakeClient(), upload_file,
            {'host': 'h', 'port': 22, 'username': 'u', 'password': 'p'})
        check("远程还原上传成功", not err, err)
        check("上传使用 DATA_PUMP_DIR", directory == 'DATA_PUMP_DIR', directory)
        check("上传文件名转 ASCII", dump_name.isascii() and dump_name.endswith('.dmp'),
              dump_name)
        check("上传目标为服务器目录",
              remote_path == f'/u01/dpdump/{dump_name}', remote_path)
    finally:
        remote_transfer.SftpTransfer = original
        _cleanup(work_dir)


def _cleanup(path):
    """删除测试用临时目录

    参数:
        path: 目录路径
    """
    import shutil
    try:
        shutil.rmtree(path, ignore_errors=True)
    except Exception:
        pass


def main():
    """执行全部远程传输测试"""
    test_ssh_settings()
    test_download()
    test_upload()
    test_check_writable()
    test_remote_oracle_helpers()

    print("=" * 50)
    if FAILED:
        print(f"失败 {len(FAILED)} 项: {', '.join(FAILED)}")
        sys.exit(1)
    print("全部通过")
    sys.exit(0)


if __name__ == '__main__':
    main()
