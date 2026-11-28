# -*- coding: utf-8 -*-
"""
UI 自动化回归测试脚本（Navicat 式主界面）
覆盖: 主窗口构建、连接树懒加载、表标签页、备份/还原/连接对话框、消息框、消息面板
使用假的数据库客户端, 无需真实数据库即可运行。
输出: tests/screenshots/ 下的分步截图 + 控制台测试结果
作者: user-lwl
时间: 2026-11-22 21:30

运行: python tests/ui_test.py
"""

import sys
import os
import time
from pathlib import Path

# 保证可从项目根目录导入模块
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication

SCREENSHOT_DIR = Path(PROJECT_ROOT) / "tests" / "screenshots"
SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)

RESULTS = []  # (用例名, 是否通过, 备注)


def record(name, ok, note=""):
    """记录一条测试结果并打印

    参数:
        name: 用例名
        ok: 是否通过
        note: 备注
    """
    RESULTS.append((name, bool(ok), note))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {('- ' + note) if note else ''}")


def snap(widget, filename):
    """将控件当前画面保存为截图

    参数:
        widget: 目标控件
        filename: 保存文件名
    """
    widget.repaint()
    QApplication.processEvents()
    widget.grab().save(str(SCREENSHOT_DIR / filename))
    print(f"    截图: tests/screenshots/{filename}")


def wait_until(condition, timeout=5.0, interval=0.02):
    """等待条件成立（期间持续处理 Qt 事件, 让后台线程回调得以执行）

    参数:
        condition: 无参可调用对象, 返回真表示条件成立
        timeout: 最长等待秒数
        interval: 每次轮询间隔秒数

    返回:
        bool: 条件是否在超时前成立
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        QApplication.processEvents()
        try:
            if condition():
                return True
        except RuntimeError:
            # 控件已被销毁, 视为不成立
            return False
        time.sleep(interval)
    QApplication.processEvents()
    return bool(condition())


SHOWN_BOXES = []  # 记录弹出的消息框, 供断言检查


def patch_message_box():
    """替换 QMessageBox.exec_

    无界面(offscreen)运行时嵌套模态事件循环会阻塞, 这里改为记录后立即返回,
    既避免测试卡死, 又能校验弹窗标题与按钮是否按预期构建。
    """
    from PyQt5.QtWidgets import QMessageBox

    def _fake_exec(self):
        SHOWN_BOXES.append(self)
        return 0

    QMessageBox.exec_ = _fake_exec


class FakeClient:
    """假数据库客户端

    仅实现界面所依赖的接口, 返回固定数据, 用于离线回归测试。
    """

    def __init__(self):
        self.connected = False
        self.closed = False

    def connect(self):
        """模拟建立连接"""
        self.connected = True
        return True, "假连接已建立"

    def close(self):
        """模拟关闭连接"""
        self.connected = False
        self.closed = True

    def is_connected(self):
        """是否已连接"""
        return self.connected

    def supports_database_ddl(self):
        """Oracle 的 Schema 与用户绑定, 不支持界面建库"""
        return False

    def supports_create_user(self):
        """支持新建用户（Schema）"""
        return True

    def list_schemas(self):
        """返回固定的库列表"""
        return ["SCOTT", "HR"]

    def list_tables(self, schema):
        """返回固定的表列表"""
        return ["EMP", "DEPT", "BONUS"]

    def get_columns(self, schema, table):
        """返回列定义"""
        return [
            {'name': 'ID', 'type': 'NUMBER', 'nullable': False},
            {'name': 'NAME', 'type': 'VARCHAR2', 'nullable': True},
        ]

    def get_primary_keys(self, schema, table):
        """返回主键列"""
        return ["ID"]

    def count_rows(self, schema, table):
        """返回总行数"""
        return 3

    def fetch_rows(self, schema, table, offset, limit):
        """返回一页数据"""
        return {
            'columns': self.get_columns(schema, table),
            'rows': [[1, '张三'], [2, None], [3, '王五']],
            'key_values': [[1], [2], [3]],
            'key_columns': ['ID'],
            'total': 3,
            'editable': True,
        }

    def update_row(self, schema, table, key_columns, key_values, changes):
        """模拟更新成功"""
        return True, "更新成功"

    def fetch_all(self, schema, table, batch_size=2000, progress_cb=None):
        """供导出使用: 返回全部列与数据"""
        return self.get_columns(schema, table), [[1, '张三'], [2, None], [3, '王五']]

    def execute_sql(self, sql):
        """模拟执行 SQL: 权限探测返回空结果（视为无 DBA 权限）"""
        return True, {'columns': [], 'rows': [], 'rowcount': 0, 'is_select': True}


CONN_INFO = {
    'id': 'fake',
    'name': '假数据库',
    'db_type': 'oracle',
    'host': '127.0.0.1',
    'port': 1521,
    'sid': 'ORCL',
    'username': 'scott',
    'password': 'tiger',
}


def main():
    """主测试流程"""
    app = QApplication(sys.argv)
    from ui.styles import get_global_qss
    app.setStyleSheet(get_global_qss())
    # 拦截消息框执行, 保证无界面环境下不阻塞
    patch_message_box()

    # ========== 0. 样式图标资源 ==========
    from ui.icons import get_icon_paths
    icons = get_icon_paths()
    needed = ("chevron-down", "chevron-up", "check-white", "dot-white", "close")
    record("QSS 图标资源生成", all(name in icons for name in needed),
           f"已生成 {len(icons)} 个图标")
    qss = get_global_qss()
    record("样式表已注入图标路径", "check-white.png" in qss or "close.png" in qss)
    record("样式表不再使用无效三角写法", "border-top: 5px solid" not in qss)
    record("勾选对勾图标已写入样式", "check-white.png" in qss)

    # ========== 1. 主窗口构建 ==========
    import ui.main_window as mw
    from ui.main_window import MainWindow, NODE_CONN, NODE_SCHEMA

    window = MainWindow()
    window.show()
    QApplication.processEvents()
    record("主窗口创建与显示", window.isVisible(), window.windowTitle())
    record("欢迎页存在", window.tabs.count() == 1 and window.tabs.tabText(0) == "欢迎")
    snap(window, "01_main_window.png")

    # ========== 2. 消息面板 ==========
    window.log("消息面板测试", "info")
    window.log("成功消息测试", "success")
    window.log("错误消息测试", "error")
    QApplication.processEvents()
    panel_text = window.message_text.toPlainText()
    record("消息面板按级别前缀输出",
           "[信息] 消息面板测试" in panel_text and "[成功]" in panel_text and "[错误]" in panel_text)

    # ========== 3. 连接树: 连接 + 懒加载库/Schema ==========
    mw.create_client = lambda conn: FakeClient()
    # 用假连接替换配置读取, 避免写入真实配置文件
    window.config_manager.get_connections = lambda: [dict(CONN_INFO)]
    window.load_connections()
    QApplication.processEvents()

    item = window.find_conn_item(CONN_INFO['id'])
    record("连接树加载保存的连接",
           item is not None and "（未连接）" in item.text(0),
           item.text(0) if item else "未找到节点")

    window.connect_connection(CONN_INFO['id'], item)
    ok = wait_until(lambda: CONN_INFO['id'] in window.clients)
    record("后台连接成功并写入客户端缓存", ok)
    record("连接节点状态转为已连接", "（未连接）" not in item.text(0), item.text(0))

    ok = wait_until(lambda: item.childCount() == 2)
    record("后台加载库/Schema 列表", ok, f"子节点 {item.childCount()} 个")

    # ========== 4. 展开 Schema 加载表 ==========
    schema_item = window.find_schema_item(CONN_INFO['id'], "SCOTT")
    record("定位 SCOTT 节点", schema_item is not None)
    schema_item.setExpanded(True)
    ok = wait_until(lambda: schema_item.childCount() == 3)
    record("展开 Schema 后台加载表列表", ok, f"表数量 {schema_item.childCount()}")
    snap(window, "02_tree_loaded.png")

    # 占位节点应已被移除
    record("懒加载占位节点已清理",
           not any(schema_item.child(i).text(0) == "加载中..."
                   for i in range(schema_item.childCount())))

    # ========== 5. 打开表标签页 ==========
    window.open_table(CONN_INFO['id'], "SCOTT", "EMP")
    ok = wait_until(lambda: window.tabs.count() == 2)
    record("双击表打开标签页", ok, f"标签数 {window.tabs.count()}")

    tab = window.open_tabs.get((CONN_INFO['id'], 'SCOTT', 'EMP'))
    ok = wait_until(lambda: tab is not None and tab.total_rows == 3)
    record("表数据加载到表格", ok, f"行数 {tab.total_rows if tab else 0}")
    record("表格列数正确", tab is not None and tab.model.columnCount() == 2,
           f"列数 {tab.model.columnCount() if tab else 0}")

    # 重复打开同一张表应复用标签页
    window.open_table(CONN_INFO['id'], 'SCOTT', 'EMP')
    QApplication.processEvents()
    record("重复打开表复用标签页", window.tabs.count() == 2)
    snap(window, "03_table_tab.png")

    # ========== 5.1 连接树搜索过滤 ==========
    window.search_edit.setText("DEPT")
    QApplication.processEvents()
    record("搜索命中时保留连接与所属库",
           not item.isHidden() and not schema_item.isHidden())
    window.search_edit.setText("zzz_not_exist")
    QApplication.processEvents()
    record("搜索无命中时隐藏连接节点", item.isHidden())
    window.search_edit.clear()
    QApplication.processEvents()
    record("清空搜索后恢复显示", not item.isHidden() and not schema_item.isHidden())

    # ========== 6. 备份/还原对话框 ==========
    from ui.backup_dialog import BackupDialog
    bd = BackupDialog(dict(CONN_INFO), window.clients[CONN_INFO['id']], "SCOTT", "EMP", window)
    bd.show()
    ok = wait_until(lambda: bd.schema_combo.count() == 2)
    record("备份对话框加载库列表", ok, f"库数量 {bd.schema_combo.count()}")
    ok = wait_until(lambda: bd.table_list.count() == 3)
    record("备份对话框加载表列表", ok, f"表数量 {bd.table_list.count()}")
    # Oracle 默认走数据泵, 输出扩展名为 .dmp
    record("备份默认填充输出文件名",
           bd.output_row.preview_name().strip().endswith((".dmp", ".sql")))
    snap(bd, "04_dialog_backup.png")
    bd.close()

    import ui.restore_dialog as rdmod
    # 权限探测会新建连接, 测试中用假客户端替代, 避免连真实库
    rdmod.create_client = lambda info: FakeClient()
    from ui.restore_dialog import RestoreDialog
    rd = RestoreDialog(dict(CONN_INFO), window.clients[CONN_INFO['id']], parent=window)
    rd.show()
    QApplication.processEvents()
    record("还原对话框打开", rd.isVisible() and rd.isModal())
    # Oracle 只提供数据泵一种还原方式, 默认即显示数据泵参数区
    QApplication.processEvents()
    record("还原方式联动数据泵参数",
           rd.method_combo.currentData() == 'dump' and rd.dump_row.isVisible(),
           f"{rd.method_combo.currentData()} / {rd.dump_row.isVisible()}")
    snap(rd, "05_dialog_restore.png")
    rd.close()

    # ========== 7. 连接对话框 ==========
    from ui.connection_dialog import ConnectionDialog
    cd = ConnectionDialog(window)
    cd.show()
    QApplication.processEvents()
    record("连接对话框打开且为模态", cd.isVisible() and cd.isModal())
    record("连接对话框挂载父窗口", cd.parent() is window)
    cd.validate_and_accept()
    record("连接对话框空表单校验拦截", cd.result() != 1)
    record("校验失败弹出输入错误提示",
           bool(SHOWN_BOXES) and SHOWN_BOXES[-1].windowTitle() == "输入错误")
    snap(cd, "06_dialog_connection.png")
    cd.close()

    # ========== 8. 消息框（exec_ 已拦截, 只校验构建结果） ==========
    from ui import msgbox
    msgbox.info(window, "测试信息", "这是一条信息提示")
    box = SHOWN_BOXES[-1]
    record("消息框-info 标题与确定按钮",
           box.windowTitle() == "测试信息" and any(b.text() == "确定" for b in box.buttons()))

    ok_result = msgbox.confirm(window, "测试确认", "确认框测试")
    record("消息框-confirm 返回布尔值", isinstance(ok_result, bool))

    # ========== 9. 导出入口（选择框被拦截即视为取消） ==========
    tab.export_table()
    QApplication.processEvents()
    record("导出表弹窗可正常弹出与取消", tab.export_btn.isEnabled())

    # ========== 10. 断开连接清理标签页 ==========
    window.disconnect_connection(CONN_INFO['id'])
    QApplication.processEvents()
    record("断开连接关闭所属标签页",
           window.tabs.count() == 1 and (CONN_INFO['id'], 'SCOTT', 'EMP') not in window.open_tabs)
    item = window.find_conn_item(CONN_INFO['id'])
    record("断开后节点状态恢复未连接",
           item is not None and "（未连接）" in item.text(0))

    # ========== 11. 定时任务 ==========
    # 测试期间禁止写真实配置文件
    original_save = window.config_manager._save_config
    original_tasks = list(window.config_manager.config.get('backup_tasks', []))
    window.config_manager._save_config = lambda: None
    window.config_manager.config['backup_tasks'] = []

    window.open_task_tab()
    record("定时任务页可打开", window.task_tab is not None
           and window.tabs.currentWidget() is window.task_tab)

    from ui.task_dialog import TaskDialog
    # 传入假客户端, 让库/表列表走本地假数据而不是真实连接
    td = TaskDialog(dict(CONN_INFO), window, client=FakeClient())
    td.show()
    wait_until(lambda: td.schema_combo.count() > 0)
    record("任务对话框默认整库 + SQL 脚本",
           td.full_radio.isChecked() and td.method_combo.currentData() == 'sql')

    td.name_edit.setText("夜间备份")
    td.schema_combo.setCurrentText("SCOTT")
    wait_until(lambda: td.table_list.count() > 0)
    td.partial_radio.setChecked(True)
    wait_until(lambda: td.table_list.count() >= 2)
    for index in range(td.table_list.count()):
        item = td.table_list.item(index)
        if item.text() in ("EMP", "DEPT"):
            item.setCheckState(Qt.Checked)
    td.schedule_type_combo.setCurrentIndex(1)  # 每天
    task_info = td.get_task_info()
    record("任务配置包含表与输出路径",
           task_info['tables'] == ['EMP', 'DEPT'] and task_info['backup_file'].endswith('.sql'),
           f"{task_info['tables']} / {task_info['backup_file']}")
    record("每天计划生成 daily_HHMM", task_info['schedule'].startswith('daily_'),
           task_info['schedule'])

    saved_task = window.config_manager.save_backup_task(task_info)
    record("任务保存并生成 ID", bool(saved_task.get('id')), saved_task.get('id', ''))

    window.task_tab.load_tasks()
    record("任务列表展示已保存任务", window.task_tab.task_table.rowCount() == 1,
           f"行数 {window.task_tab.task_table.rowCount()}")

    ok, msg = window.scheduler.add_task(saved_task)
    status = window.scheduler.get_task_status(saved_task['id'])
    record("任务注册到调度器并处于运行中", ok and status['status'] == 'active',
           msg if not ok else status.get('next_run_time', ''))

    # 计划表达式解析
    trigger_ok = True
    for schedule in ('daily_0200', 'weekly_1_0230', 'monthly_15_0300', 'once', '0 2 * * *'):
        try:
            window.scheduler.build_trigger(schedule)
        except Exception:
            trigger_ok = False
    record("五种计划表达式均可解析", trigger_ok)

    window.scheduler.remove_task(saved_task['id'])
    window.config_manager.delete_backup_task(saved_task['id'])
    record("任务删除后列表为空", window.config_manager.get_backup_tasks() == [])

    window.config_manager._save_config = original_save
    window.config_manager.config['backup_tasks'] = original_tasks

    # ========== 12. 备份/还原取消能力 ==========
    bd2 = BackupDialog(dict(CONN_INFO), window.clients.get(CONN_INFO['id']) or FakeClient(), "SCOTT", "EMP", window)
    record("备份对话框提供取消执行按钮",
           '取消执行' in bd2.buttons and not bd2.buttons['取消执行'].isEnabled())
    bd2.close()

    rd2 = RestoreDialog(dict(CONN_INFO), FakeClient(), window)
    record("还原对话框提供取消执行按钮",
           '取消执行' in rd2.buttons and not rd2.buttons['取消执行'].isEnabled())
    rd2.close()

    # ========== 汇总 ==========
    print("\n" + "=" * 60)
    total = len(RESULTS)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    for name, ok, note in RESULTS:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({note})" if note else ""))
    print("=" * 60)
    print(f"测试结果: {passed}/{total} 通过")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
