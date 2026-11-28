# -*- coding: utf-8 -*-
"""
数据库驱动层回归测试（无需真实数据库）
重点覆盖 Oracle 连接参数传递方式、SID/服务名重试与 thick 模式兜底。
作者: user-lwl
时间: 2026-11-22 23:10

运行: python tests/db_client_test.py
"""

import sys
import types
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

RESULTS = []


def record(name, ok, note=""):
    """记录测试结果

    参数:
        name: 用例名
        ok: 是否通过
        note: 备注
    """
    RESULTS.append((name, bool(ok), note))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {('- ' + note) if note else ''}")


def install_fake_driver(connect_impl):
    """安装假的 oracledb 模块

    参数:
        connect_impl: 模拟 connect 行为的函数

    返回:
        dict: 用于记录调用情况的容器
    """
    fake = types.ModuleType("oracledb")
    log = {"connect_calls": [], "init_calls": 0}

    def _connect(**kwargs):
        log["connect_calls"].append(kwargs)
        return connect_impl(kwargs, len(log["connect_calls"]))

    def _makedsn(host, port, sid):
        return f"(DESCRIPTION=(ADDRESS=(HOST={host})(PORT={port}))(CONNECT_DATA=(SID={sid})))"

    def _init_oracle_client():
        log["init_calls"] += 1

    fake.connect = _connect
    fake.makedsn = _makedsn
    fake.init_oracle_client = _init_oracle_client
    fake.DatabaseError = Exception
    sys.modules["oracledb"] = fake
    return log


CONN = {
    'db_type': 'oracle',
    'host': '10.0.0.9',
    'port': 1521,
    'sid': 'ORCL',
    'username': 'scott',
    'password': 'tiger',
}


def case_keyword_args():
    """用例 1: 用户名/密码/DSN 必须以关键字方式传给 connect

    旧实现使用 connect(user, password, dsn) 三个位置参数,
    oracledb 2.x 起会抛 "connect() takes from 0 to 1 positional arguments but 3 were given"。
    """
    from core.db_client import OracleClient

    fake_module = types.ModuleType("oracledb")
    calls = []

    def _connect(*args, **kwargs):
        calls.append((args, kwargs))
        if args:
            raise TypeError("connect() takes from 0 to 1 positional arguments but 3 were given")
        return object()

    fake_module.connect = _connect
    fake_module.makedsn = lambda host, port, sid: f"(SID={sid})"
    fake_module.DatabaseError = Exception
    sys.modules["oracledb"] = fake_module

    ok, msg = OracleClient(dict(CONN)).connect()
    record("Oracle 连接不使用位置参数", ok and len(calls) == 1 and not calls[0][0], msg)
    record("Oracle 连接传入 user/password/dsn 关键字",
           calls and calls[0][1].get("user") == "scott"
           and calls[0][1].get("password") == "tiger"
           and calls[0][1].get("dsn") == "10.0.0.9:1521/ORCL")


def case_service_name_retry():
    """用例 2: 首次按服务名连接失败时, 自动用 SID 描述符重试"""
    from core.db_client import OracleClient

    def _impl(kwargs, call_index):
        if call_index == 1:
            raise Exception("ORA-12514: TNS:listener does not currently know of service requested")
        return object()

    log = install_fake_driver(_impl)
    ok, msg = OracleClient(dict(CONN)).connect()

    record("服务名失败后按 SID 重试", ok and len(log["connect_calls"]) == 2, msg)
    record("SID 重试使用描述符", "SID=ORCL" in log["connect_calls"][-1]["dsn"],
           log["connect_calls"][-1]["dsn"])


def case_thick_fallback():
    """用例 3: thin 模式不支持时（如 Oracle 11g）自动切 thick 兜底"""
    from core.db_client import OracleClient

    def _impl(kwargs, call_index):
        if call_index == 1:
            raise Exception("DPY-3010: connections to this database server version "
                            "are not supported by python-oracledb in thin mode")
        return object()

    log = install_fake_driver(_impl)
    ok, msg = OracleClient(dict(CONN)).connect()

    record("thin 不支持时切换 thick 模式", ok and log["init_calls"] == 1, msg)


def case_auth_error_no_retry():
    """用例 4: 认证类错误不重试, 直接返回带建议的提示"""
    from core.db_client import OracleClient

    def _impl(kwargs, call_index):
        raise Exception("ORA-01017: invalid username/password; logon denied")

    log = install_fake_driver(_impl)
    ok, msg = OracleClient(dict(CONN)).connect()

    record("认证失败不重复重试", not ok and len(log["connect_calls"]) == 1, msg)
    record("认证失败附带排查建议", "用户名或密码错误" in msg, msg)


def case_full_descriptor():
    """用例 5: 支持直接填写完整描述符/URL"""
    from core.db_client import OracleClient

    record("完整描述符原样使用",
           OracleClient.build_dsn("h", 1521, "//h:1521/orcl") == "//h:1521/orcl")
    record("普通服务名拼接 EZConnect",
           OracleClient.build_dsn("h", 1521, "ORCL") == "h:1521/ORCL")


def main():
    """执行全部用例"""
    for case in (case_keyword_args, case_service_name_retry, case_thick_fallback,
                 case_auth_error_no_retry, case_full_descriptor):
        try:
            case()
        except Exception as e:
            record(case.__name__, False, f"用例异常: {e}")

    print("\n" + "=" * 56)
    total = len(RESULTS)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"测试结果: {passed}/{total} 通过")
    print("=" * 56)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
