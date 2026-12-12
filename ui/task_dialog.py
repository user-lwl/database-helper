# -*- coding: utf-8 -*-
"""
定时任务配置对话框
可视化配置备份范围（库/Schema 与指定表）、备份方式与执行计划;
执行计划支持一次性、每天 / 每周 / 每月的多个时间点, 用户无需手写 cron 表达式。
作者: user-lwl
时间: 2026-11-23 11:05
"""

import datetime
from pathlib import Path

from PyQt5.QtWidgets import (QLineEdit, QComboBox, QSpinBox, QCheckBox,
                             QDateTimeEdit, QTimeEdit, QWidget, QVBoxLayout,
                             QHBoxLayout, QLabel, QPushButton, QFileDialog,
                             QRadioButton, QButtonGroup, QListWidget,
                             QListWidgetItem, QAbstractItemView)
from PyQt5.QtCore import Qt, QDateTime, QTime

from core import oracle_tools
from core.db_client import (DB_ORACLE, DB_MYSQL, DB_SQLSERVER,
                            backup_method_suffix)
from core.native_backup import find_mysqldump
from core.oracle_dump import is_local_host
from core.task_runner import TaskRunner
from ui.ssh_dialog import ensure_ssh_settings
from utils.config_manager import ConfigManager
from ui.dialog_base import StyledDialog
from ui.export_path_row import ExportPathRow
from ui.msgbox import warning
from ui.widgets import tidy_calendar_popup

# 表单标签列宽与标签-输入框间距: 所有行（含输出目录/文件名行）必须一致
FORM_LABEL_WIDTH = 74
FORM_ROW_SPACING = 10


class TaskDialog(StyledDialog):
    """定时任务配置对话框

    - 备份对象: 选择库/Schema, 再选择整库或指定表
    - 执行计划: 一次性 / 每天 / 每周 / 每月（每种计划可配置多个时间点）
    """

    def __init__(self, connection_info, parent=None, task_data=None, client=None):
        super().__init__(parent, title="定时任务配置", width=580)
        self.connection_info = connection_info or {}
        self.task_data = task_data or {}
        self.client = client
        self.db_type = str(self.connection_info.get('db_type') or DB_ORACLE).lower()
        self.runner = TaskRunner(self)
        # SQL Server 实例默认备份目录（native 方式下填充 .bak 路径）
        self._native_dir = ''
        # 用户是否手动改过输出路径: 改过就不再自动覆盖（编辑已有任务时保留原路径）
        self._output_edited = False

        # 回填用: 库列表/表列表是异步加载的, 先暂存待设置的库与表
        self._pending_schema = self.task_data.get('schema')
        self._pending_tables = list(self.task_data.get('tables') or [])

        self.init_ui()
        if task_data:
            self.load_task_data(task_data)
        self.load_schemas()

    # ================= 界面 =================
    def init_ui(self):
        """初始化对话框布局"""
        db_label = {
            DB_ORACLE: 'Oracle', DB_MYSQL: 'MySQL', DB_SQLSERVER: 'SQL Server',
        }.get(self.db_type, self.db_type)
        self.add_header("任务信息",
                        f"目标连接: {self.connection_info.get('name') or self.connection_info.get('host')}"
                        f"  [{db_label}]")

        form = QVBoxLayout()
        form.setSpacing(8)

        # 任务名称与描述
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("任务名称")
        form.addWidget(self._row("任务名称", self.name_edit))

        self.description_edit = QLineEdit()
        self.description_edit.setPlaceholderText("任务描述（可选）")
        form.addWidget(self._row("描述", self.description_edit))

        # 库/Schema
        self.schema_combo = QComboBox()
        self.schema_combo.setMinimumWidth(240)
        self.schema_combo.setEditable(True)
        self.schema_combo.currentIndexChanged.connect(self.on_schema_changed)
        form.addWidget(self._row("库/Schema", self.schema_combo))

        # 备份范围
        range_row = QWidget()
        range_layout = QHBoxLayout(range_row)
        range_layout.setContentsMargins(0, 0, 0, 0)
        range_layout.setSpacing(14)

        self.range_group = QButtonGroup(self)
        self.full_radio = QRadioButton("整个库")
        self.full_radio.setChecked(True)
        self.full_radio.toggled.connect(self.on_range_changed)
        self.partial_radio = QRadioButton("指定表")
        self.partial_radio.toggled.connect(self.on_range_changed)
        self.range_group.addButton(self.full_radio)
        self.range_group.addButton(self.partial_radio)
        range_layout.addWidget(self.full_radio)
        range_layout.addWidget(self.partial_radio)
        range_layout.addStretch()
        form.addWidget(self._row("备份范围", range_row))

        # 表列表（指定表时显示, 可多选）
        self.table_list = QListWidget()
        self.table_list.setFixedHeight(140)
        self.table_list.setSelectionMode(QAbstractItemView.NoSelection)
        self.table_list.setVisible(False)
        self.table_list.itemChanged.connect(self.update_table_count)
        form.addWidget(self.table_list)

        self.table_ops = QWidget()
        ops_layout = QHBoxLayout(self.table_ops)
        ops_layout.setContentsMargins(74, 0, 0, 0)
        ops_layout.setSpacing(8)
        self.select_all_check = QCheckBox("全选")
        self.select_all_check.toggled.connect(self.on_select_all)
        ops_layout.addWidget(self.select_all_check)
        self.table_count_label = QLabel("")
        self.table_count_label.setStyleSheet("color: #9ca3af;")
        ops_layout.addWidget(self.table_count_label)
        ops_layout.addStretch()
        self.table_ops.setVisible(False)
        form.addWidget(self.table_ops)

        # 备份方式: 与备份对话框共用 core.oracle_tools 的判定结果
        # (Oracle 有 exp 时优先 exp, 否则 expdp; MySQL mysqldump; SQL Server 原生 .bak)
        self.method_combo = QComboBox()
        for method_text, method_key in oracle_tools.backup_methods(self.db_type):
            self.method_combo.addItem(method_text, method_key)
        # 没有可选项时禁用下拉, 仅作方式说明
        self.method_combo.setEnabled(self.method_combo.count() > 1)
        self.method_combo.currentIndexChanged.connect(self.on_method_changed)
        form.addWidget(self._row("备份方式", self.method_combo))

        # 输出目录: 文件名统一按 库名[_时间戳][_注释].扩展名 在执行时生成,
        # 时间戳默认勾选, 定时任务多次执行不会互相覆盖
        self.output_row = ExportPathRow(
            label_text="输出目录", suffix=".dmp", base="backup",
            label_width=FORM_LABEL_WIDTH, row_spacing=FORM_ROW_SPACING,
            parent=self)
        self.output_row.directory_edit.textEdited.connect(self._on_output_edited)
        self.output_row.path_picked.connect(self._on_output_edited)
        self.output_row.browse_handler = self.browse_output
        form.addWidget(self.output_row)

        # 数据泵的目录对象固定使用 DATA_PUMP_DIR, 不需要用户在界面上选

        # 计划类型（不再提供 cron 手写入口）
        self.schedule_type_combo = QComboBox()
        self.schedule_type_combo.addItem("一次性", "once")
        self.schedule_type_combo.addItem("每天", "daily")
        self.schedule_type_combo.addItem("每周", "weekly")
        self.schedule_type_combo.addItem("每月", "monthly")
        self.schedule_type_combo.currentIndexChanged.connect(self.on_schedule_type_changed)
        form.addWidget(self._row("计划类型", self.schedule_type_combo))

        # 一次性执行时间
        self.datetime_edit = QDateTimeEdit()
        self.datetime_edit.setDateTime(QDateTime.currentDateTime().addSecs(3600))
        self.datetime_edit.setCalendarPopup(True)
        self.datetime_edit.setDisplayFormat("yyyy-MM-dd HH:mm")
        # 去掉日历左侧多余的周数列, 让日期格子更宽松
        tidy_calendar_popup(self.datetime_edit)
        self.once_row = self._row("执行时间", self.datetime_edit)
        form.addWidget(self.once_row)

        # 星期（每周）
        self.weekday_combo = QComboBox()
        self.weekday_combo.addItems(["周一", "周二", "周三", "周四", "周五", "周六", "周日"])
        self.weekday_row = self._row("星期", self.weekday_combo)
        form.addWidget(self.weekday_row)

        # 每月日期
        self.month_day_spin = QSpinBox()
        self.month_day_spin.setRange(1, 31)
        self.month_day_spin.setValue(1)
        self.month_day_spin.setSuffix(" 号")
        self.month_day_row = self._row("每月日期", self.month_day_spin)
        form.addWidget(self.month_day_row)

        # 时间点（每天/每周/每月可添加多个, 例如 02:00 与 14:30 各备份一次）
        time_row = QWidget()
        time_layout = QHBoxLayout(time_row)
        time_layout.setContentsMargins(0, 0, 0, 0)
        time_layout.setSpacing(8)
        self.time_edit = QTimeEdit(QTime(2, 0))
        self.time_edit.setDisplayFormat("HH:mm")
        self.add_time_btn = QPushButton("添加时间点")
        self.add_time_btn.clicked.connect(self.add_time_point)
        time_layout.addWidget(self.time_edit)
        time_layout.addWidget(self.add_time_btn)
        time_layout.addStretch()
        self.time_row = self._row("执行时间点", time_row)
        form.addWidget(self.time_row)

        self.time_list = QListWidget()
        self.time_list.setFixedHeight(70)
        form.addWidget(self.time_list)

        self.time_ops = QWidget()
        time_ops_layout = QHBoxLayout(self.time_ops)
        time_ops_layout.setContentsMargins(74, 0, 0, 0)
        time_ops_layout.setSpacing(8)
        self.remove_time_btn = QPushButton("移除选中时间点")
        self.remove_time_btn.clicked.connect(self.remove_time_point)
        time_ops_layout.addWidget(self.remove_time_btn)
        time_ops_layout.addStretch()
        form.addWidget(self.time_ops)

        # 状态与通知
        option_row = QWidget()
        option_layout = QHBoxLayout(option_row)
        option_layout.setContentsMargins(74, 0, 0, 0)
        option_layout.setSpacing(16)
        self.enabled_check = QCheckBox("启用任务")
        self.enabled_check.setChecked(True)
        option_layout.addWidget(self.enabled_check)
        self.notify_check = QCheckBox("执行完成后通知")
        self.notify_check.setChecked(True)
        option_layout.addWidget(self.notify_check)
        option_layout.addStretch()
        form.addWidget(option_row)

        self._root_layout.addLayout(form)

        self.schedule_hint = QLabel(
            "提示: 每天/每周/每月可添加多个时间点, 例如 02:00 与 14:30, "
            "任务会在每个时间点各执行一次。")
        self.schedule_hint.setWordWrap(True)
        self.schedule_hint.setStyleSheet("color: #9ca3af; font-size: 11px;")
        self._root_layout.addWidget(self.schedule_hint)
        self._root_layout.addStretch()

        self.add_button_row([
            ("确定", self.validate_and_accept, "primaryBtn", True),
            ("取消", self.reject, "", False),
        ])

        # 默认添加一个 02:00 时间点, 便于直接保存
        self.add_time_point()
        self.on_range_changed()
        self.on_schedule_type_changed()
        self.on_method_changed()

    def _row(self, label_text, widget):
        """构建表单行（标签固定宽度右对齐）

        参数:
            label_text: 标签文本
            widget: 输入控件

        返回:
            QWidget: 行容器
        """
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(FORM_ROW_SPACING)

        label = QLabel(label_text)
        label.setFixedWidth(FORM_LABEL_WIDTH)
        label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        label.setStyleSheet("color: #4b5563;")

        layout.addWidget(label)
        layout.addWidget(widget, 1)
        return row

    # ================= 数据加载 =================
    def load_schemas(self):
        """加载库/Schema 列表（优先使用已连接的客户端）"""
        if self.client is None:
            self._fill_default_schema()
            return

        def _work(progress_cb, message_cb):
            return self.client.list_schemas()

        def _done(result, error):
            if self._closed:
                return
            if error:
                self._fill_default_schema()
                return
            self.schema_combo.blockSignals(True)
            self.schema_combo.clear()
            for name in result:
                self.schema_combo.addItem(name)
            target = self._pending_schema
            if target:
                index = self.schema_combo.findText(target)
                if index >= 0:
                    self.schema_combo.setCurrentIndex(index)
                else:
                    self.schema_combo.setEditText(target)
            self.schema_combo.blockSignals(False)
            self.on_schema_changed()

        self.runner.run(_work, on_done=_done, name="task-list-schemas")

    def _fill_default_schema(self):
        """无客户端或加载失败时, 用连接信息中的库名兜底"""
        default = (self.connection_info.get('database')
                   or self.connection_info.get('sid') or '')
        if default:
            self.schema_combo.setEditText(default)

    def on_schema_changed(self):
        """Schema 切换: 重新加载表列表并刷新默认输出路径"""
        schema = self.schema_combo.currentText().strip()
        if not schema:
            return
        # 文件名基名始终跟随库名; 目录只在用户没手动改过时才刷新默认值
        self.output_row.set_base_name(schema)
        self.auto_fill_output()
        if self.client is None:
            return

        def _work(progress_cb, message_cb):
            return self.client.list_tables(schema)

        def _done(result, error):
            if self._closed:
                return
            self.table_list.blockSignals(True)
            self.table_list.clear()
            if not error:
                for table in result:
                    item = QListWidgetItem(table)
                    item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                    item.setCheckState(Qt.Checked if table in self._pending_tables else Qt.Unchecked)
                    self.table_list.addItem(item)
            self.table_list.blockSignals(False)
            self.update_table_count()

        self.runner.run(_work, on_done=_done, name="task-list-tables")

    # ================= 联动 =================
    def on_range_changed(self):
        """备份范围切换: 指定表时才显示表列表"""
        partial = self.partial_radio.isChecked()
        self.table_list.setVisible(partial)
        self.table_ops.setVisible(partial)
        self.update_table_count()

    def on_select_all(self, checked):
        """全选/取消全选表

        参数:
            checked: 是否勾选
        """
        state = Qt.Checked if checked else Qt.Unchecked
        for i in range(self.table_list.count()):
            self.table_list.item(i).setCheckState(state)
        self.update_table_count()

    def update_table_count(self):
        """更新已勾选表数量"""
        count = len(self.checked_tables())
        self.table_count_label.setText(f"已勾选 {count} 张表" if count else "")

    def checked_tables(self):
        """获取勾选的表名列表

        返回:
            list: 表名列表
        """
        result = []
        for i in range(self.table_list.count()):
            item = self.table_list.item(i)
            if item.checkState() == Qt.Checked:
                result.append(item.text())
        return result

    def on_method_changed(self):
        """备份方式切换: 联动输出目录与扩展名"""
        method = self.method_combo.currentData()
        self.output_row.set_suffix(backup_method_suffix(method))
        self.output_row.set_base_name(self.schema_combo.currentText().strip() or 'backup')
        # 目录用户已选过就保留, 没选过才用该方式的默认目录
        if not self._output_edited or not self.output_row.directory():
            self.output_row.set_directory(self._default_output_dir(method))
        if method == "native":
            self.fill_native_dir()

    def _on_output_edited(self, _text=''):
        """记录用户手动修改了输出路径

        参数:
            _text: 当前文本（未使用, 兼容 textEdited 与 path_picked 两个信号）

        作者: user-lwl
        时间: 2026-11-26 21:59
        """
        self._output_edited = True

    def fill_native_dir(self):
        """按 SQL Server 实例默认备份目录填充 .bak 路径"""
        if self._native_dir:
            self._apply_native_path(self._native_dir)
            return
        if self.client is None or not hasattr(self.client, 'get_default_backup_dir'):
            return

        def _work(progress_cb, message_cb):
            return self.client.get_default_backup_dir()

        def _done(result, error):
            if self._closed or error or not result:
                return
            self._native_dir = result
            self._apply_native_path(self._native_dir)

        self.runner.run(_work, on_done=_done, name="task-mssql-backup-dir")

    def _apply_native_path(self, directory):
        """使用 SQL Server 实例默认备份目录（文件名仍按统一规则生成）

        参数:
            directory: 服务器端目录
        """
        if self._output_edited:
            # 用户已指定目录, 不再用实例默认目录覆盖
            return
        self.output_row.set_base_name(self.schema_combo.currentText().strip() or 'backup')
        self.output_row.set_directory(directory)

    def on_schedule_type_changed(self):
        """计划类型切换: 联动时间控件

        一次性使用完整日期时间; 每天/每周/每月使用多个时间点。
        """
        schedule_type = self.schedule_type_combo.currentData()
        is_once = schedule_type == "once"

        self.once_row.setVisible(is_once)
        self.weekday_row.setVisible(schedule_type == "weekly")
        self.month_day_row.setVisible(schedule_type == "monthly")
        self.time_row.setVisible(not is_once)
        self.time_list.setVisible(not is_once)
        self.time_ops.setVisible(not is_once)

    # ================= 时间点维护 =================
    def add_time_point(self):
        """把当前选择的时间加入时间点列表"""
        text = self.time_edit.time().toString("HH:mm")
        for i in range(self.time_list.count()):
            if self.time_list.item(i).text() == text:
                return
        self.time_list.addItem(text)

    def remove_time_point(self):
        """移除选中的时间点"""
        row = self.time_list.currentRow()
        if row >= 0:
            self.time_list.takeItem(row)

    def get_times(self):
        """获取已配置的时间点

        返回:
            list: 形如 ['02:00', '14:30'] 的时间文本列表
        """
        return [self.time_list.item(i).text() for i in range(self.time_list.count())]

    # ================= 输出路径 =================
    def auto_fill_output(self):
        """按当前库与方式刷新默认输出目录（不覆盖用户手填内容）

        文件名不再预先拼接: 统一由命名规则在任务执行时生成。
        """
        if self._output_edited:
            return

        schema = self.schema_combo.currentText().strip() or 'backup'
        method = self.method_combo.currentData()

        self.output_row.set_base_name(schema)
        self.output_row.set_suffix(backup_method_suffix(method))
        self.output_row.set_directory(self._default_output_dir(method))

    def _default_output_dir(self, method):
        """计算新任务的默认输出目录

        .bak 写在数据库服务器端, 默认用系统数据目录; 其它方式落本机桌面。

        参数:
            method: 备份方式

        返回:
            str: 目录路径

        作者: user-lwl
        时间: 2026-11-27 17:40
        """
        if method == "native":
            return "C:\\ProgramData"
        return str(Path.home() / "Desktop")

    def browse_output(self):
        """选择备份输出目录"""
        if self.method_combo.currentData() == "native":
            warning(self, "路径说明",
                    "SQL Server 原生备份的 .bak 写在数据库服务器端，"
                    "请直接填写服务器上存在且服务账户可写的目录。")
            return
        self.output_row.browse_local()

    # ================= 数据回填 =================
    def load_task_data(self, task_data):
        """回填任务数据（编辑场景）

        参数:
            task_data: 任务配置字典
        """
        self.name_edit.setText(task_data.get('name', ''))
        self.description_edit.setText(task_data.get('description', ''))
        self.enabled_check.setChecked(task_data.get('enabled', True))
        self.notify_check.setChecked(task_data.get('notify', True))

        # 库与表（库列表未加载完时先暂存, 由 load_schemas 完成后设置）
        schema = task_data.get('schema')
        if schema:
            self._pending_schema = schema
            index = self.schema_combo.findText(schema)
            if index >= 0:
                self.schema_combo.setCurrentIndex(index)
            else:
                self.schema_combo.setEditText(schema)

        tables = task_data.get('tables') or []
        self._pending_tables = list(tables)
        if tables:
            self.partial_radio.setChecked(True)
        self.on_range_changed()

        # 备份方式: 只保留当前数据库类型的方式, 旧任务保存的其它方式自动回退
        method = 'dump' if task_data.get('use_data_pump') else task_data.get('method', 'sql')
        index = self.method_combo.findData(method)
        self.method_combo.setCurrentIndex(max(0, index))

        # 输出目录与可选注释: 文件名在任务执行时按规则实时生成
        output_dir = task_data.get('output_dir')
        if not output_dir and task_data.get('backup_file'):
            # 旧任务只存了完整文件路径, 取所在目录继续沿用
            output_dir = str(Path(task_data['backup_file']).parent)

        if index < 0:
            # 旧任务用的是已下线的方式(如通用 SQL 脚本), 目录按新方式的后缀重建
            self._output_edited = False
        elif output_dir:
            # 保留任务里已配置的目录, 不让自动生成逻辑覆盖
            self._output_edited = True
            self.output_row.set_directory(output_dir)
            self.output_row.set_note(task_data.get('file_note') or '')
            # 旧任务没有该字段, 默认带时间戳
            self.output_row.set_timestamp(task_data.get('with_timestamp', True))

        # 执行计划
        self.apply_schedule(task_data.get('schedule', ''))
        self.on_method_changed()
        self.on_schedule_type_changed()

    def apply_schedule(self, schedule):
        """把计划表达式回填到界面

        参数:
            schedule: 计划表达式（once:... / daily_... / weekly_... / monthly_... / 旧 cron）
        """
        text = (schedule or '').strip()
        if not text:
            return

        if text.startswith('once'):
            self.schedule_type_combo.setCurrentIndex(0)
            if ':' in text:
                try:
                    run_date = datetime.datetime.fromisoformat(text.split(':', 1)[1])
                    self.datetime_edit.setDateTime(QDateTime(run_date))
                except Exception:
                    pass
            return

        if text.startswith('daily_'):
            self.schedule_type_combo.setCurrentIndex(1)
            self._set_times(text.split('_', 1)[1])
            return

        if text.startswith('weekly_'):
            self.schedule_type_combo.setCurrentIndex(2)
            parts = text.split('_', 2)
            if len(parts) >= 2 and parts[1].isdigit():
                self.weekday_combo.setCurrentIndex(max(0, int(parts[1]) - 1))
            if len(parts) >= 3:
                self._set_times(parts[2])
            return

        if text.startswith('monthly_'):
            self.schedule_type_combo.setCurrentIndex(3)
            parts = text.split('_', 2)
            if len(parts) >= 2 and parts[1].isdigit():
                self.month_day_spin.setValue(max(1, min(31, int(parts[1]))))
            if len(parts) >= 3:
                self._set_times(parts[2])
            return

        # 旧版本的 cron 表达式: 取「分 时」作为每天的时间点
        parts = text.split()
        if len(parts) == 5 and parts[0].isdigit() and parts[1].isdigit():
            self.schedule_type_combo.setCurrentIndex(1)
            self._set_times(f"{int(parts[1]):02d}{int(parts[0]):02d}")

    def _set_times(self, hhmm_text):
        """把 HHMM,HHMM 文本填入时间点列表

        参数:
            hhmm_text: 形如 0200 或 0200,1430 的文本
        """
        self.time_list.clear()
        for item in str(hhmm_text).split(','):
            item = item.strip()
            if len(item) != 4 or not item.isdigit():
                continue
            self.time_list.addItem(f"{item[:2]}:{item[2:]}")
        if self.time_list.count() == 0:
            self.time_list.addItem("02:00")

    # ================= 校验与收集 =================
    def validate_and_accept(self):
        """校验后关闭对话框"""
        if not self.name_edit.text().strip():
            warning(self, "输入错误", "请输入任务名称")
            return

        if not self.schema_combo.currentText().strip():
            warning(self, "输入错误", "请选择要备份的库/Schema")
            return

        if self.partial_radio.isChecked() and not self.checked_tables():
            warning(self, "输入错误", "请至少勾选一张要备份的表")
            return

        if not self.output_row.directory().strip():
            warning(self, "输入错误", "请选择备份输出目录")
            return

        # 扩展名由备份方式决定, 不再需要用户手填文件名
        method = self.method_combo.currentData()

        # mysqldump 依赖本机 MySQL 客户端工具, 缺失时提前拦下, 避免任务到点才失败
        if method == "mysqldump" and not find_mysqldump():
            warning(self, "缺少工具",
                    "未找到 mysqldump 命令，请安装 MySQL 客户端工具并加入 PATH 后重试。")
            return

        # Oracle 经典 exp: 依赖本机 exp, 文件落在本地, 不需要 SSH
        if method == "exp":
            available, message = oracle_tools.backup_method_available("exp")
            if not available:
                warning(self, "缺少工具",
                        f"{message}\n\n请安装完整 Oracle 客户端（含 exp），"
                        f"或改用数据泵 expdp（远程库需配置 SSH）。")
                return

        # 远程 Oracle: 数据泵 dump 只会落在服务器端, 定时执行需要 SSH 账号取回本地
        if method == "dump" and not is_local_host((self.connection_info or {}).get('host')):
            if ensure_ssh_settings(self, self.connection_info, ConfigManager()) is None:
                warning(self, "需要 SSH 传输",
                        "数据库不在本机时, 定时备份需要 SSH/SFTP 把 dump 取回本地, "
                        "请先配置 SSH 账号（连接属性或此处的设置窗口）。")
                return

        if self.schedule_type_combo.currentData() != "once" and not self.get_times():
            warning(self, "输入错误", "请至少添加一个执行时间点")
            return

        if self.schedule_type_combo.currentData() == "once" \
                and self.datetime_edit.dateTime().toPyDateTime() <= datetime.datetime.now():
            warning(self, "输入错误", "一次性任务的执行时间必须晚于当前时间")
            return

        self.accept()

    def generate_schedule(self):
        """根据界面选择生成计划表达式

        返回:
            str: 计划表达式（无效时返回 None）
        """
        schedule_type = self.schedule_type_combo.currentData()

        if schedule_type == "once":
            run_date = self.datetime_edit.dateTime().toPyDateTime()
            return f"once:{run_date.isoformat(timespec='seconds')}"

        hhmm = ",".join(t.replace(":", "") for t in self.get_times())
        if not hhmm:
            return None

        if schedule_type == "daily":
            return f"daily_{hhmm}"
        if schedule_type == "weekly":
            return f"weekly_{self.weekday_combo.currentIndex() + 1}_{hhmm}"
        if schedule_type == "monthly":
            return f"monthly_{self.month_day_spin.value()}_{hhmm}"
        return None

    def get_task_info(self):
        """收集任务配置

        返回:
            dict: 任务配置字典
        """
        tables = self.checked_tables() if self.partial_radio.isChecked() else []
        method = self.method_combo.currentData()
        output_dir = self.output_row.directory().strip()

        return {
            'id': self.task_data.get('id', ''),
            'name': self.name_edit.text().strip(),
            'description': self.description_edit.text().strip(),
            'schedule': self.generate_schedule(),
            'enabled': self.enabled_check.isChecked(),
            'notify': self.notify_check.isChecked(),
            'connection_info': self.connection_info,
            'schema': self.schema_combo.currentText().strip(),
            'type': 'partial' if tables else 'full',
            'tables': tables or None,
            'method': method,
            'use_data_pump': method == 'dump',
            # 目录对象固定使用 Oracle 自带的 DATA_PUMP_DIR
            'directory': 'DATA_PUMP_DIR',
            # 只保存目录、注释与是否带时间戳, 文件名在每次执行时重新生成
            'output_dir': output_dir,
            'file_note': self.output_row.note(),
            'with_timestamp': self.output_row.timestamp_enabled(),
            # 兼容旧字段: 存一条按当前规则生成的示例路径（执行时会重算）
            'backup_file': self.output_row.build_path() or output_dir,
            'created_time': self.task_data.get('created_time') or datetime.datetime.now().isoformat(),
        }
