# -*- coding: utf-8 -*-
"""表数据编辑-提交回归测试（三库）

流程: 建临时表 -> 插入数据 -> 打开 TableTab -> 连续两次修改同一单元格
      -> 提交 -> 重新读取数据库校验值 -> 清理。

作者: user-lwl
时间: 2026-11-23 19:15
"""

import base64
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cryptography.fernet import Fernet
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import QApplication

from core.db_client import create_client
from ui.styles import get_global_qss

TABLE = 'OH_TEST_EDIT'
COLUMNS = [
    {'name': 'ID', 'type': 'N', 'length': 10, 'decimal': 0, 'nullable': False},
    {'name': 'NAME', 'type': 'C', 'length': 30, 'decimal': 0, 'nullable': True},
]


def load_connections():
    """读取并解密全部连接配置

    返回:
        list: 连接信息列表
    """
    config = json.load(open(os.path.join(ROOT, 'dist', 'config.json'), encoding='utf-8'))
    cipher = Fernet(open(os.path.join(ROOT, 'dist', '.key'), 'rb').read())
    result = []
    for conn in config.get('connections', []):
        info = dict(conn)
        try:
            info['password'] = cipher.decrypt(
                base64.b64decode(conn.get('password') or '')).decode()
        except Exception:
            info['password'] = ''
        result.append(info)
    return result


def pick_schema(client):
    """选择测试库

    参数:
        client: 数据库客户端

    返回:
        str: 库名
    """
    schemas = client.list_schemas()
    preferred = {'oracle': 'SYSTEM', 'mysql': 'nmykbc2025data',
                 'sqlserver': 'eidonline_nmg'}.get(client.db_type)
    for name in schemas:
        if preferred and str(name).lower() == str(preferred).lower():
            return name
    return schemas[0] if schemas else ''


def wait_until(app, predicate, timeout=6.0):
    """等待条件成立

    :param app: QApplication
    :param predicate: 无参判断函数
    :param timeout: 超时秒数
    :return: bool 是否成立
    """
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return False


def main():
    # 支持只测某一种库: python _test_edit_commit.py mysql
    only = sys.argv[1].lower() if len(sys.argv) > 1 else ''

    app = QApplication([sys.argv[0]])
    app.setFont(QFont("Microsoft YaHei UI", 9))
    app.setStyleSheet(get_global_qss())

    # 自动化测试里不能有模态弹窗（会一直等人点确定）, 统一替换为空实现
    import ui.table_tab as table_tab_module
    table_tab_module.success = lambda *args, **kwargs: None
    table_tab_module.warning = lambda *args, **kwargs: None
    table_tab_module.show_error = lambda *args, **kwargs: None
    table_tab_module.confirm = lambda *args, **kwargs: True

    from ui.table_tab import TableTab
    from utils.config_manager import ConfigManager

    failed = 0
    for info in load_connections():
        db_type = info.get('db_type')
        if only and str(db_type).lower() != only:
            continue
        client = create_client(info)
        ok, message = client.connect()
        print(f"\n=== {db_type} === 连接: {ok} {message}")
        if not ok:
            failed += 1
            continue

        schema = pick_schema(client)
        try:
            client.drop_table(schema, TABLE)
            ok, message = client.create_table(schema, TABLE, COLUMNS)
            print(f"[{db_type}] 建表: {ok} {message}")
            if not ok:
                failed += 1
                continue

            for sql in (
                f"INSERT INTO {client.qualified_name(schema, TABLE)} "
                f"VALUES (1, 'aaa')",
                f"INSERT INTO {client.qualified_name(schema, TABLE)} "
                f"VALUES (2, 'bbb')",
            ):
                client.execute_sql(sql)
            client.commit()

            tab = TableTab(client, schema, TABLE, ConfigManager(), None, conn_info=info)
            tab.resize(760, 320)
            tab.show()
            if not wait_until(app, lambda: tab.model.rowCount() >= 2):
                print(f"[{db_type}] 表数据未加载")
                failed += 1
                continue

            # 连续两次修改同一单元格（等价于改两次后回车确认）
            tab.model.setData(tab.model.index(0, 1), 'MOD_A', Qt.EditRole)
            app.processEvents()
            tab.model.setData(tab.model.index(0, 1), 'MOD_B', Qt.EditRole)
            app.processEvents()
            print(f"[{db_type}] 待提交: {tab._changed}")

            tab.submit_changes()
            wait_until(app, lambda: not tab.submit_btn.isEnabled(), 8.0)
            # 提交成功后会触发一次后台 reload, 等它结束后再用同一连接校验
            wait_until(app, lambda: tab.model.rowCount() > 0
                       and tab.model.item(0, 1).text() == 'MOD_B', 6.0)

            # 用独立连接校验: 界面的 reload 也在后台线程使用同一连接, 直接复用会串包
            verify_client = create_client(info)
            verify_client.connect()
            try:
                page = verify_client.fetch_rows(schema, TABLE, 0, 10)
                values = [row[1] for row in page['rows']]
            finally:
                verify_client.close()
            print(f"[{db_type}] 提交后数据库值: {values}")
            if values[:1] != ['MOD_B']:
                failed += 1

            tab.close()
            tab.deleteLater()
        except Exception as e:
            failed += 1
            import traceback
            traceback.print_exc()
            print(f"[{db_type}] 异常: {type(e).__name__}: {e}")
        finally:
            try:
                client.drop_table(schema, TABLE)
            except Exception:
                pass
            client.close()

    print(f"\n结果: {'全部通过' if failed == 0 else f'{failed} 项失败'}")
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
