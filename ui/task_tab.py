# -*- coding: utf-8 -*-
"""
定时任务标签页模块
卡片式布局: 操作按钮卡 + 任务列表表格（状态着色、行内启动/暂停/立即执行按钮）
作者: user-lwl
时间: 2026-11-22 11:30
"""

from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QPushButton, QTableWidget, QTableWidgetItem,
                             QHeaderView, QAbstractItemView)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor
from datetime import datetime

from core.task_runner import TaskRunner
from ui.msgbox import warning, success, error, confirm
from ui.widgets import Card, make_title_label

# 任务状态自动刷新间隔（毫秒）: 任务在后台跑, 停在任务页也要能看到状态变化
STATUS_REFRESH_MS = 3000


def _format_times(hhmm_text):
    """把 0200,1430 形式的多个时间点转为 02:00、14:30

    参数:
        hhmm_text: HHMM 或逗号分隔的多个 HHMM

    返回:
        str: 可读的时间文本
    """
    parts = []
    for item in str(hhmm_text).split(','):
        item = item.strip()
        if len(item) == 4 and item.isdigit():
            parts.append(f"{item[:2]}:{item[2:]}")
    return "、".join(parts)


def format_schedule(schedule):
    """把计划表达式转换为中文描述, 便于在任务列表中阅读

    参数:
        schedule: 计划表达式（once:... / daily_... / weekly_... / monthly_...）

    返回:
        str: 中文描述
    """
    text = (schedule or '').strip()
    weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

    if text.startswith('once'):
        if ':' in text:
            return "一次性 " + text.split(':', 1)[1].replace('T', ' ')
        return "一次性"

    if text.startswith('daily_'):
        return "每天 " + _format_times(text.split('_', 1)[1])

    if text.startswith('weekly_'):
        parts = text.split('_', 2)
        day = weekdays[int(parts[1]) - 1] if len(parts) > 1 and parts[1].isdigit() else ''
        times = _format_times(parts[2]) if len(parts) > 2 else ''
        return f"每{day} {times}".strip()

    if text.startswith('monthly_'):
        parts = text.split('_', 2)
        day = parts[1] if len(parts) > 1 else ''
        times = _format_times(parts[2]) if len(parts) > 2 else ''
        return f"每月 {day} 号 {times}".strip()

    return text


class TaskTab(QWidget):
    """定时任务标签页

    展示定时任务列表, 支持新建/编辑/删除/启停/立即执行。
    """

    def __init__(self, scheduler, config_manager, main_window):
        super().__init__()
        self.scheduler = scheduler
        self.config_manager = config_manager
        self.main_window = main_window
        # 立即执行使用后台线程, 避免阻塞界面
        self.runner = TaskRunner(self)
        # 正在执行的任务 ID: 手动"立即执行"与调度触发都会登记,
        # 列表里据此显示"执行中", 避免用户不知道任务到底跑没跑
        self._running_ids = set()

        self.scheduler.set_callback(self.execute_task)

        self.init_ui()
        self.load_tasks()

        # 状态自动刷新: 任务执行在后台线程, 用户停留本页时也要看到状态变化
        self._status_timer = QTimer(self)
        self._status_timer.setInterval(STATUS_REFRESH_MS)
        self._status_timer.timeout.connect(self.refresh_statuses)
        self._status_timer.start()

    def init_ui(self):
        """初始化界面布局"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # ===== 操作按钮卡片 =====
        btn_card = Card()
        btn_card_layout = QVBoxLayout(btn_card)
        btn_card_layout.setContentsMargins(12, 8, 12, 8)
        btn_card_layout.setSpacing(6)

        btn_card_layout.addWidget(make_title_label("任务管理"))

        btn_row = QWidget()
        btn_layout = QHBoxLayout(btn_row)
        btn_layout.setContentsMargins(0, 0, 0, 0)
        btn_layout.setSpacing(12)

        self.new_task_btn = QPushButton("新建任务")
        self.new_task_btn.setObjectName("primaryBtn")
        self.new_task_btn.clicked.connect(self.new_task)
        btn_layout.addWidget(self.new_task_btn)

        self.edit_task_btn = QPushButton("编辑任务")
        self.edit_task_btn.setEnabled(False)
        self.edit_task_btn.clicked.connect(self.edit_task)
        btn_layout.addWidget(self.edit_task_btn)

        self.delete_task_btn = QPushButton("删除任务")
        self.delete_task_btn.setEnabled(False)
        self.delete_task_btn.clicked.connect(self.delete_task)
        btn_layout.addWidget(self.delete_task_btn)

        btn_layout.addStretch()

        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.clicked.connect(self.load_tasks)
        btn_layout.addWidget(self.refresh_btn)

        btn_card_layout.addWidget(btn_row)
        layout.addWidget(btn_card)

        # ===== 任务列表卡片 =====
        table_card = Card()
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(12, 8, 12, 8)
        table_layout.setSpacing(6)

        table_layout.addWidget(make_title_label("任务列表"))

        self.task_table = QTableWidget()
        self.task_table.setColumnCount(7)
        self.task_table.setHorizontalHeaderLabels(
            ["任务名称", "类型", "计划", "状态", "下次执行", "上次执行", "操作"])
        header = self.task_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Stretch)
        # 操作列固定宽度: 全部 Stretch 时窗口略窄就会把"立即执行"等按钮压扁,
        # 按钮文字被裁掉一半, 因此单独给操作列留够宽度
        header.setSectionResizeMode(6, QHeaderView.Fixed)
        self.task_table.setColumnWidth(6, 200)
        header.setMinimumSectionSize(72)
        self.task_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.task_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.task_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.task_table.verticalHeader().setVisible(False)
        self.task_table.setShowGrid(False)
        self.task_table.setAlternatingRowColors(True)
        self.task_table.itemSelectionChanged.connect(self.on_selection_changed)
        table_layout.addWidget(self.task_table)

        layout.addWidget(table_card, 1)

        self.setLayout(layout)

    def load_tasks(self):
        """加载任务列表并刷新表格内容"""
        self.task_table.setRowCount(0)

        tasks = self.config_manager.get_backup_tasks()

        for task in tasks:
            row = self.task_table.rowCount()
            self.task_table.insertRow(row)

            # 名称列同时以 UserRole 携带任务ID, 供编辑/删除定位使用
            name_item = QTableWidgetItem(task.get('name', '未命名'))
            name_item.setData(Qt.UserRole, task['id'])
            self.task_table.setItem(row, 0, name_item)

            # 类型转中文显示
            type_text = {'full': '完整备份', 'partial': '选择性备份'}.get(
                task.get('type', 'full'), task.get('type', '完整备份'))
            self.task_table.setItem(row, 1, QTableWidgetItem(type_text))

            # 计划文本较长, 列宽不足时用 tooltip 提供完整内容
            schedule_text = format_schedule(task.get('schedule')) or '未设置'
            schedule_item = QTableWidgetItem(schedule_text)
            schedule_item.setToolTip(schedule_text)
            self.task_table.setItem(row, 2, schedule_item)

            status_info = self.scheduler.get_task_status(task['id'])
            status_key = self._status_for(task, status_info)[0]
            self.task_table.setItem(row, 3, self._build_status_item(task, status_info))

            next_run_text = status_info.get('next_run_time') or '未计划'
            next_run_item = QTableWidgetItem(next_run_text)
            next_run_item.setToolTip(next_run_text)
            self.task_table.setItem(row, 4, next_run_item)

            # 上次执行: 时间 + 结果着色
            self.task_table.setItem(row, 5, self._build_last_item(task, status_info))

            # 行内操作按钮（启动/暂停 + 立即执行）
            actions_widget = QWidget()
            actions_layout = QHBoxLayout(actions_widget)
            actions_layout.setContentsMargins(4, 2, 4, 2)
            actions_layout.setSpacing(6)

            if status_key == 'active':
                pause_btn = QPushButton("暂停")
                pause_btn.clicked.connect(lambda checked, tid=task['id']: self.pause_task(tid))
                actions_layout.addWidget(pause_btn)
            else:
                start_btn = QPushButton("启动")
                start_btn.clicked.connect(lambda checked, tid=task['id']: self.start_task(tid))
                actions_layout.addWidget(start_btn)

            execute_btn = QPushButton("立即执行")
            execute_btn.clicked.connect(lambda checked, tid=task['id']: self.execute_now(tid))
            actions_layout.addWidget(execute_btn)

            self.task_table.setCellWidget(row, 6, actions_widget)
            self.task_table.setRowHeight(row, 32)

    def _status_for(self, task, status_info=None):
        """计算任务在列表中展示的状态

        状态优先级: 执行中 > 已停用 > 运行中 > 已暂停 > 一次性任务结果 > 已停止。
        一次性任务执行完成后 APScheduler 会移除 job, 若只按"没有下次执行时间"
        判断, 执行成功的任务会被误显示成"已过期"; 这里用执行记录区分
        "执行过"与"从未执行", 已执行完成的显示"已完成"。

        参数:
            task: 任务配置
            status_info: 调度器状态字典（None 表示现查）

        返回:
            tuple: (状态标识, 显示文本, 颜色, 悬停提示)

        作者: user-lwl
        时间: 2026-11-27 11:50
        """
        task_id = task.get('id')
        if status_info is None:
            status_info = self.scheduler.get_task_status(task_id)

        # 正在后台执行: 优先展示, 用户不用再猜"到底跑了没有"
        if task_id in self._running_ids:
            return ('running', '执行中', '#2563eb',
                    '任务正在执行, 结束后状态会自动刷新')

        if not task.get('enabled', True):
            return ('inactive', '已停止', '#dc2626', '任务已停用, 点击"启动"恢复')

        status = status_info.get('status', 'inactive')
        last_run = status_info.get('last_run_time') or task.get('last_run_time')
        last_status = status_info.get('last_status') or task.get('last_status')

        if status == 'active':
            next_run = status_info.get('next_run_time') or '未计划'
            return ('active', '运行中', '#16a34a', f'下次执行: {next_run}')
        if status == 'paused':
            return ('paused', '已暂停', '#d97706', '任务已暂停, 点击"启动"恢复')

        # 一次性任务: 执行时间已过, 区分"已执行完成"与"从未执行"
        if self._schedule_expired(task.get('schedule')):
            if last_run:
                if last_status == 'failed':
                    message = status_info.get('last_message') or task.get('last_message')
                    return ('finished_failed', '执行失败', '#dc2626',
                            message or f'上次执行失败: {last_run}')
                return ('finished', '已完成', '#16a34a', f'执行完成于 {last_run}')
            return ('expired', '已过期', '#dc2626',
                    '一次性任务的执行时间已过且从未执行, 请编辑任务重新设置')

        return ('inactive', '已停止', '#dc2626', '任务未注册到调度器, 点击"启动"重新注册')

    def _build_status_item(self, task, status_info=None):
        """构造状态列单元格（文本 + 颜色 + 悬停说明）

        参数:
            task: 任务配置
            status_info: 调度器状态字典

        返回:
            QTableWidgetItem: 状态单元格

        作者: user-lwl
        时间: 2026-11-27 11:50
        """
        _key, text, color, tip = self._status_for(task, status_info)
        item = QTableWidgetItem(text)
        item.setForeground(QColor(color))
        item.setToolTip(tip)
        return item

    @staticmethod
    def _build_last_item(task, status_info):
        """构造"上次执行"单元格（时间 + 结果着色）

        参数:
            task: 任务配置
            status_info: 调度器状态字典

        返回:
            QTableWidgetItem: 上次执行单元格

        作者: user-lwl
        时间: 2026-11-27 11:50
        """
        last_run_time = status_info.get('last_run_time') or task.get('last_run_time')
        last_status = status_info.get('last_status') or task.get('last_status')
        item = QTableWidgetItem(last_run_time or '未执行')
        if last_status == 'success':
            item.setForeground(QColor('#16a34a'))
        elif last_status == 'failed':
            item.setForeground(QColor('#dc2626'))
        item.setToolTip(status_info.get('last_message') or task.get('last_message') or '')
        return item

    def refresh_statuses(self):
        """原地刷新状态/下次执行/上次执行三列

        不重建整个表格: 重建会丢选中行、重建行内按钮, 用户正在操作时很难受,
        所以只更新这三列的内容, 定时器按 STATUS_REFRESH_MS 周期调用。

        作者: user-lwl
        时间: 2026-11-27 11:50
        """
        tasks = self.config_manager.get_backup_tasks()
        by_id = {task.get('id'): task for task in tasks}

        for row in range(self.task_table.rowCount()):
            name_item = self.task_table.item(row, 0)
            if name_item is None:
                continue
            task = by_id.get(name_item.data(Qt.UserRole))
            if task is None:
                continue

            status_info = self.scheduler.get_task_status(task['id'])
            self.task_table.setItem(row, 3, self._build_status_item(task, status_info))

            next_run_text = status_info.get('next_run_time') or '未计划'
            next_item = QTableWidgetItem(next_run_text)
            next_item.setToolTip(next_run_text)
            self.task_table.setItem(row, 4, next_item)

            self.task_table.setItem(row, 5, self._build_last_item(task, status_info))

    def on_selection_changed(self):
        """表格选中变化: 联动编辑/删除按钮可用性"""
        has_selection = self.task_table.currentRow() >= 0
        self.edit_task_btn.setEnabled(has_selection)
        self.delete_task_btn.setEnabled(has_selection)

    def new_task(self):
        """新建定时任务（需先连接数据库）"""
        conn = self.main_window.current_connection
        if not conn:
            warning(self, "警告", "请先选择一个已连接的数据库")
            return
        client = self.main_window.clients.get(conn.get('id'))
        if client is None:
            warning(self, "警告", "该连接尚未建立，请先双击连接")
            return

        from ui.task_dialog import TaskDialog
        dialog = TaskDialog(conn, self, client=client)

        if dialog.exec_() == dialog.Accepted:
            task_info = dialog.get_task_info()
            # 必须先保存以拿到生成的 id, 再注册到调度器;
            # 旧代码直接用未带 id 的配置注册, 会被拒绝, 导致任务永远"已停止"
            saved = self.config_manager.save_backup_task(task_info)
            ok, message = self.scheduler.add_task(saved)
            self.load_tasks()
            if ok:
                success(self, "成功", "任务已创建")
            else:
                warning(self, "任务未启动", f"任务已保存, 但未能启动: {message}")

    def edit_task(self):
        """编辑当前选中的任务"""
        current_row = self.task_table.currentRow()
        if current_row < 0:
            return

        task_id = self.task_table.item(current_row, 0).data(Qt.UserRole)
        task = self.get_task_by_id(task_id)

        if task:
            from ui.task_dialog import TaskDialog
            # 优先使用任务自身的连接; 该连接未建立时仍可编辑计划与库名
            task_conn = task.get('connection_info') or self.main_window.current_connection
            client = self.main_window.clients.get((task_conn or {}).get('id'))
            dialog = TaskDialog(task_conn, self, task, client=client)

            if dialog.exec_() == dialog.Accepted:
                updated_task = dialog.get_task_info()
                updated_task['id'] = task_id
                saved = self.config_manager.save_backup_task(updated_task)
                # 先移除旧计划再按新计划注册, 避免修改时间点后仍保留旧 job
                self.scheduler.remove_task(task_id)
                if saved.get('enabled', True):
                    ok, message = self.scheduler.add_task(saved)
                else:
                    ok, message = True, "任务已停用"
                self.load_tasks()
                if ok:
                    success(self, "成功", "任务已更新")
                else:
                    warning(self, "任务未启动", f"任务已保存, 但未能启动: {message}")

    def delete_task(self):
        """删除当前选中的任务（带确认）"""
        current_row = self.task_table.currentRow()
        if current_row < 0:
            return

        task_id = self.task_table.item(current_row, 0).data(Qt.UserRole)
        task = self.get_task_by_id(task_id)
        task_name = task.get('name', '未命名') if task else '未知任务'

        if confirm(self, '确认删除', f"确定要删除任务 '{task_name}' 吗？"):
            self.scheduler.remove_task(task_id)
            self.config_manager.delete_backup_task(task_id)
            self.load_tasks()
            success(self, "成功", "任务已删除")

    def pause_task(self, task_id):
        """暂停指定任务并把停用状态持久化, 保证重启后不会自动恢复

        参数:
            task_id: 任务ID
        """
        self.scheduler.pause_task(task_id)
        task = self.get_task_by_id(task_id)
        if task:
            task['enabled'] = False
            self.config_manager.save_backup_task(task)
        self.load_tasks()

    def start_task(self, task_id):
        """启动指定任务

        任务可能尚未注册（历史配置缺 id、程序重启后未加载等）,
        此时按配置重新注册, 而不是对不存在的 job 调用 resume。

        参数:
            task_id: 任务ID
        """
        task = self.get_task_by_id(task_id)
        if not task:
            warning(self, "启动失败", "任务配置不存在, 请刷新后重试")
            return

        if self.scheduler.has_task(task_id):
            self.scheduler.resume_task(task_id)
            status = self.scheduler.get_task_status(task_id)
            if status.get('next_run_time'):
                ok, message = True, f"任务已恢复, 下次执行 {status['next_run_time']}"
            else:
                # 恢复后没有下次执行时间（一次性任务已过期等）, 按配置重新注册
                ok, message = self.scheduler.add_task(task)
        else:
            ok, message = self.scheduler.add_task(task)

        if ok:
            task['enabled'] = True
            self.config_manager.save_backup_task(task)
            # 明确反馈执行结果, 避免"点了启动却看不出任何变化"
            success(self, "已启动", message)
        else:
            warning(self, "启动失败", message)
        self.load_tasks()

    def execute_now(self, task_id):
        """立即执行指定任务（后台执行, 带确认）

        参数:
            task_id: 任务ID
        """
        task = self.get_task_by_id(task_id)
        if not task:
            return
        if not confirm(self, '确认执行',
                       f"确定要立即执行任务 '{task.get('name', '未命名')}' 吗？"):
            return

        def _work(progress_cb, message_cb):
            self.execute_task(task, progress_cb)

        def _done(result, err):
            run_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            if err:
                error_msg = str(err).strip().splitlines()[0]
                # 同时写入调度器内存状态与配置文件, 两处显示保持一致
                self.scheduler.record_run_status(task_id, run_time, 'failed', error_msg)
                self.refresh_statuses()
                error(self, "执行失败", f"任务执行失败: {error_msg}")
                return

            self.scheduler.record_run_status(task_id, run_time, 'success', '执行完成')
            self.refresh_statuses()
            success(self, "执行完成", f"任务 '{task.get('name', '未命名')}' 执行完成")

        self.runner.run(_work, on_done=_done, name=f"task-{task_id}")

    def execute_task(self, task, progress_cb=None):
        """执行备份任务（调度器回调或手动触发）

        该方法可能在调度器的后台线程中执行, 因此不做任何界面操作,
        失败时直接抛出异常, 由调用方（调度器/后台任务）记录结果。
        执行期间把任务 ID 登记到 _running_ids, 任务列表据此显示"执行中"。

        参数:
            task: 任务配置字典
            progress_cb: 进度回调（当前, 总数, 文本）, 可为空
        """
        from core.task_executor import execute_backup_task

        task_id = (task or {}).get('id')
        if task_id:
            self._running_ids.add(task_id)
        try:
            execute_backup_task(task, progress_cb=progress_cb)
        finally:
            # 无论成功失败都要撤销"执行中"标记, 否则状态会一直卡住
            if task_id:
                self._running_ids.discard(task_id)

    @staticmethod
    def _schedule_expired(schedule):
        """判断一次性任务是否已过执行时间

        参数:
            schedule: 计划表达式

        返回:
            bool: 已过期返回 True

        作者: user-lwl
        时间: 2026-11-23 20:05
        """
        text = str(schedule or '')
        if not text.startswith('once:'):
            return False
        try:
            run_date = datetime.fromisoformat(text.split(':', 1)[1])
        except ValueError:
            return False
        return run_date <= datetime.now()

    def get_task_by_id(self, task_id):
        """按ID查找任务配置

        参数:
            task_id: 任务ID

        返回:
            dict: 任务配置（未找到返回 None）
        """
        tasks = self.config_manager.get_backup_tasks()
        for task in tasks:
            if task.get('id') == task_id:
                return task
        return None
