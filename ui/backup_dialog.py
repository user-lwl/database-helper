# -*- coding: utf-8 -*-
"""
备份配置对话框
支持整个库或指定表的备份, 方式包括通用 SQL 脚本与 Oracle 数据泵(expdp)。
作者: user-lwl
时间: 2026-11-22 20:00
"""

import os
import datetime
import threading

from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                             QComboBox, QLineEdit, QRadioButton, QButtonGroup,
                             QListWidget, QListWidgetItem, QProgressBar,
                             QTextEdit, QCheckBox)
from PyQt5.QtCore import Qt

from core import oracle_tools
from core.db_client import (DB_ORACLE, DB_MYSQL, DB_SQLSERVER,
                            DB_TYPE_LABELS, backup_method_suffix, create_client)
from core.sql_backup import backup_database, split_sql_statements
from core.dump_log import DumpLogFilter
from core.oracle_dump import (OracleDumpRunner, fetch_remote_export,
                              finish_export, is_local_host, release_stage,
                              stage_for_export, stage_for_remote_export)
from core.remote_transfer import ssh_settings
from core.native_backup import (backup_mysql_dump, backup_sqlserver_native,
                                find_mysqldump)
from core.task_runner import TaskRunner
from config import PROJECT_ROOT
from utils.config_manager import ConfigManager
from ui.dialog_base import StyledDialog
from ui.export_path_row import ExportPathRow
from ui.msgbox import warning, error as show_error, success
from ui.ssh_dialog import ensure_ssh_settings
from ui.widgets import Card, HLine, make_title_label


class BackupDialog(StyledDialog):
    """备份配置对话框

    提供范围选择（整库/指定表）、备份方式与输出配置, 并在后台执行备份。
    """

    def __init__(self, conn_info, client, schema=None, selected_table=None, parent=None,
                 own_connection=False, force_method=None):
        # 「转储 SQL 文件」入口复用本对话框, 标题需要区分
        super().__init__(parent, title="转储 SQL 文件" if force_method == 'sql' else "备份",
                         width=600)
        self.conn_info = conn_info or {}
        # 指定备份方式: 用于「转储 SQL 文件」独立入口, 强制走 .sql 脚本
        self.force_method = force_method

        # 独立连接: 备份窗口的后台任务若与主界面/定时任务共用同一连接,
        # ODBC 会报"连接繁忙导致另一个命令", 因此默认给对话框单独建一条连接
        self._own_client = None
        if own_connection and self.conn_info:
            own = create_client(self.conn_info)
            ok, _message = own.connect()
            if ok:
                self._own_client = own
                client = own

        self.client = client
        self.schema = schema
        self.selected_table = selected_table
        self.runner = TaskRunner(self)
        self.dump_runner = OracleDumpRunner()
        self.db_type = str(conn_info.get('db_type') or DB_ORACLE).lower()
        self.is_oracle = self.db_type == DB_ORACLE
        self.is_mysql = self.db_type == DB_MYSQL
        self.is_mssql = self.db_type == DB_SQLSERVER
        self._running = False
        # 记住用户手动改过的输出路径, 手动改过就不再自动覆盖
        self._output_edited = False
        self.config_manager = ConfigManager()
        # SQL 脚本备份的取消标志（数据泵取消由 dump_runner.cancel 处理）
        self._cancel_event = threading.Event()
        # SQL Server 实例默认备份目录（native 方式下用于填充 .bak 路径）
        self._native_dir = ''

        self.init_ui()
        self.load_schemas()

    def backup_methods(self):
        """按数据库类型与客户端工具给出可用的备份方式

        Oracle: 本机有经典 exp 时优先提供 exp（文件落本机, 不需要 SSH）,
        同时保留 expdp（本机库可直接用, 远程库配 SSH 使用）;
        MySQL 用 mysqldump, SQL Server 用原生备份;「转储 SQL 文件」强制走 .sql。

        返回:
            list: [(显示文字, 方式标识)]

        作者: user-lwl
        时间: 2026-11-27 09:04
        """
        if self.force_method == 'sql':
            return [("SQL 脚本 (.sql)", "sql")]
        return oracle_tools.backup_methods(self.db_type)

    def init_ui(self):
        """初始化对话框布局"""
        db_label = DB_TYPE_LABELS.get(self.conn_info.get('db_type'), 'Oracle')
        header_title = "转储 SQL 文件" if self.force_method == 'sql' else "备份"
        self.add_header(header_title,
                        f"目标连接: {self.conn_info.get('name') or self.conn_info.get('host')}  [{db_label}]")

        layout = QVBoxLayout()
        layout.setSpacing(8)

        # 库/Schema 选择
        schema_row = QWidget()
        schema_layout = QHBoxLayout(schema_row)
        schema_layout.setContentsMargins(0, 0, 0, 0)
        schema_layout.setSpacing(8)
        label = QLabel("库/Schema")
        label.setFixedWidth(64)
        label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        label.setStyleSheet("color: #4b5563;")
        self.schema_combo = QComboBox()
        self.schema_combo.setMinimumWidth(220)
        self.schema_combo.currentIndexChanged.connect(self.on_schema_changed)
        schema_layout.addWidget(label)
        schema_layout.addWidget(self.schema_combo)
        schema_layout.addStretch()
        layout.addWidget(schema_row)

        # 备份范围
        range_row = QWidget()
        range_layout = QHBoxLayout(range_row)
        range_layout.setContentsMargins(0, 0, 0, 0)
        range_layout.setSpacing(14)
        range_label = QLabel("备份范围")
        range_label.setFixedWidth(64)
        range_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        range_label.setStyleSheet("color: #4b5563;")

        self.range_group = QButtonGroup(self)
        self.full_radio = QRadioButton("整个库")
        self.full_radio.setChecked(True)
        self.full_radio.toggled.connect(self.on_range_changed)
        self.partial_radio = QRadioButton("指定表")
        self.partial_radio.toggled.connect(self.on_range_changed)
        self.range_group.addButton(self.full_radio)
        self.range_group.addButton(self.partial_radio)

        range_layout.addWidget(range_label)
        range_layout.addWidget(self.full_radio)
        range_layout.addWidget(self.partial_radio)
        range_layout.addStretch()
        layout.addWidget(range_row)

        # 表列表（仅指定表时显示）
        self.table_list = QListWidget()
        self.table_list.setFixedHeight(140)
        self.table_list.setVisible(False)
        self.table_list.itemChanged.connect(self.update_table_count)
        layout.addWidget(self.table_list)

        self.table_ops = QWidget()
        ops_layout = QHBoxLayout(self.table_ops)
        ops_layout.setContentsMargins(64, 0, 0, 0)
        ops_layout.setSpacing(8)
        self.select_all_check = QCheckBox("全选")
        self.select_all_check.toggled.connect(self.on_select_all)
        ops_layout.addWidget(self.select_all_check)
        self.table_count_label = QLabel("")
        self.table_count_label.setStyleSheet("color: #9ca3af;")
        ops_layout.addWidget(self.table_count_label)
        ops_layout.addStretch()
        self.table_ops.setVisible(False)
        layout.addWidget(self.table_ops)

        # 备份方式
        method_row = QWidget()
        method_layout = QHBoxLayout(method_row)
        method_layout.setContentsMargins(0, 0, 0, 0)
        method_layout.setSpacing(8)
        method_label = QLabel("备份方式")
        method_label.setFixedWidth(64)
        method_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        method_label.setStyleSheet("color: #4b5563;")
        self.method_combo = QComboBox()
        for text, data in self.backup_methods():
            self.method_combo.addItem(text, data)
        self.method_combo.currentIndexChanged.connect(self.on_method_changed)
        # 每种数据库只支持一种备份格式, 没有可选项时禁用下拉, 仅作说明
        self.method_combo.setEnabled(self.method_combo.count() > 1)
        method_layout.addWidget(method_label)
        method_layout.addWidget(self.method_combo)
        method_layout.addStretch()
        layout.addWidget(method_row)

        # Oracle 客户端工具状态: exp/imp 决定能否走"本机 dmp", 允许重新检测
        self.tool_label = None
        if self.db_type == DB_ORACLE and self.force_method != 'sql':
            tool_row = QWidget()
            tool_layout = QHBoxLayout(tool_row)
            tool_layout.setContentsMargins(64, 0, 0, 0)
            tool_layout.setSpacing(8)
            self.tool_label = QLabel(oracle_tools.summarize_tools())
            self.tool_label.setStyleSheet("color: #9ca3af; font-size: 11px;")
            self.tool_label.setWordWrap(True)
            self.refresh_tool_btn = QPushButton("重新检测")
            self.refresh_tool_btn.setFixedWidth(80)
            self.refresh_tool_btn.clicked.connect(self.refresh_tools)
            tool_layout.addWidget(self.tool_label, 1)
            tool_layout.addWidget(self.refresh_tool_btn)
            layout.addWidget(tool_row)

        # 输出目录: 不再让用户填死文件名, 统一按 库名[_时间戳][_注释].扩展名 生成,
        # 避免多次备份写到同一个文件互相覆盖
        self.output_row = ExportPathRow(
            label_text="输出目录", suffix=".dmp", base="backup", parent=self)
        self.output_row.directory_edit.textEdited.connect(self.on_output_edited)
        self.output_row.path_picked.connect(self.on_output_edited)
        self.output_row.browse_handler = self.browse_output
        layout.addWidget(self.output_row)

        # 数据泵执行账号（仅数据泵方式显示）: 写到自定义目录需要 DBA 权限的账号
        self.exec_row = QWidget()
        exec_layout = QHBoxLayout(self.exec_row)
        exec_layout.setContentsMargins(0, 0, 0, 0)
        exec_layout.setSpacing(8)
        exec_label = QLabel("执行用户")
        exec_label.setFixedWidth(64)
        exec_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        exec_label.setStyleSheet("color: #4b5563;")
        self.exec_user_edit = QLineEdit(self.conn_info.get('username') or '')
        self.exec_user_edit.setFixedWidth(150)
        self.exec_user_edit.setToolTip(
            "执行 exp / expdp 的数据库用户, 默认是连接用户;\n"
            "导出其它用户（schema）时需要该账号具备 EXP_FULL_DATABASE 或 DBA 权限")
        self.exec_pwd_edit = QLineEdit(self.conn_info.get('password') or '')
        self.exec_pwd_edit.setEchoMode(QLineEdit.Password)
        self.exec_pwd_edit.setFixedWidth(150)
        self.exec_pwd_edit.setToolTip("执行导出的数据库用户密码")
        exec_layout.addWidget(exec_label)
        exec_layout.addWidget(self.exec_user_edit)
        exec_layout.addWidget(self.exec_pwd_edit)
        exec_layout.addStretch()
        self.exec_row.setVisible(False)
        layout.addWidget(self.exec_row)

        # 数据泵提示（目录对象由程序自动创建, 不再让用户选）
        self.dump_hint = QLabel("提示: 数据泵通过临时目录对象把 dump 直接写到下面选择的路径, "
                                "不需要手工配置目录对象。")
        self.dump_hint.setWordWrap(True)
        self.dump_hint.setStyleSheet("color: #9ca3af; font-size: 9px;")
        self.dump_hint.setVisible(False)
        layout.addWidget(self.dump_hint)

        self._root_layout.addLayout(layout)

        # 执行区
        run_card = Card()
        run_layout = QVBoxLayout(run_card)
        run_layout.setContentsMargins(10, 8, 10, 8)
        run_layout.setSpacing(6)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        run_layout.addWidget(self.progress_bar)

        status_row = QWidget()
        status_layout = QHBoxLayout(status_row)
        status_layout.setContentsMargins(0, 0, 0, 0)
        self.status_label = QLabel("等待开始")
        self.status_label.setStyleSheet("font-weight: bold;")
        status_layout.addWidget(self.status_label)
        status_layout.addStretch()
        self.status_hint = QLabel("")
        self.status_hint.setStyleSheet("color: #9ca3af;")
        status_layout.addWidget(self.status_hint)
        run_layout.addWidget(status_row)

        log_label = make_title_label("执行日志")
        run_layout.addWidget(log_label)
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setProperty("logArea", True)
        self.log_text.setMinimumHeight(90)
        run_layout.addWidget(self.log_text)

        self._root_layout.addWidget(run_card)
        self._root_layout.addStretch()

        # 「转储 SQL 文件」入口复用本对话框, 但产出的是 .sql 脚本而不是备份文件,
        # 主按钮与运行状态必须叫"转储", 避免与"备份"功能混淆
        self.is_dump_sql = self.force_method == 'sql'
        self.action_label = "转储" if self.is_dump_sql else "备份"
        self.start_button_text = f"开始{self.action_label}"
        self.buttons = self.add_button_row([
            (self.start_button_text, self.start_backup, "primaryBtn", True),
            ("取消执行", self.cancel_backup, "", False),
            ("关闭", self.reject, "", False),
        ])
        self.buttons['取消执行'].setEnabled(False)

        # 从树中「备份此表」进入时默认切到指定表模式, 并预先勾选该表
        if self.selected_table:
            self.partial_radio.setChecked(True)
        self.on_range_changed()
        # 按当前方式同步一次界面（Oracle 默认数据泵, 需提前显示目录对象等控件）
        self.on_method_changed()

    # ================= 数据加载 =================
    def load_schemas(self):
        """加载库/Schema 列表"""
        def _work(progress_cb, message_cb):
            return self.client.list_schemas()

        def _done(result, error):
            if self._closed:
                return
            if error:
                self.append_log(f"读取库列表失败: {error}", "error")
                return
            self.schema_combo.blockSignals(True)
            self.schema_combo.clear()
            for name in result:
                self.schema_combo.addItem(name)
            if self.schema and self.schema in result:
                self.schema_combo.setCurrentText(self.schema)
            self.schema_combo.blockSignals(False)
            self.on_schema_changed()

        self.runner.run(_work, on_done=_done, name="list-schemas")

    def on_schema_changed(self):
        """Schema 切换: 加载表列表并刷新默认输出路径"""
        schema = self.schema_combo.currentText()
        if not schema:
            return
        # 文件名基名始终跟随库名; 目录只在用户没手动改过时才刷新默认值
        self.output_row.set_base_name(schema)
        if not self._output_edited:
            self.auto_fill_output()

        def _work(progress_cb, message_cb):
            return self.client.list_tables(schema)

        def _done(result, error):
            if self._closed:
                return
            if error:
                self.append_log(f"读取表列表失败: {error}", "error")
                return
            self.table_list.clear()
            for table in result:
                item = QListWidgetItem(table)
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if table == self.selected_table else Qt.Unchecked)
                self.table_list.addItem(item)
            self.update_table_count()

        self.runner.run(_work, on_done=_done, name="list-tables")

    def on_range_changed(self):
        """备份范围切换: 显示/隐藏表列表"""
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
        count = self.checked_tables()
        self.table_count_label.setText(f"已勾选 {len(count)} 张表" if count else "")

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

    def refresh_tools(self):
        """重新探测本机 Oracle 客户端工具并刷新方式列表

        换机器、装/卸客户端后无需重启程序, 点一下即可重新判定
        能用 exp 还是只能走 expdp(+SSH)。

        作者: user-lwl
        时间: 2026-11-27 09:04
        """
        oracle_tools.refresh_tools()
        if self.tool_label is not None:
            self.tool_label.setText(oracle_tools.summarize_tools())

        current = self.method_combo.currentData()
        self.method_combo.blockSignals(True)
        self.method_combo.clear()
        for text, data in self.backup_methods():
            self.method_combo.addItem(text, data)
        index = self.method_combo.findData(current)
        self.method_combo.setCurrentIndex(max(0, index))
        self.method_combo.setEnabled(self.method_combo.count() > 1)
        self.method_combo.blockSignals(False)
        self.on_method_changed()

    def on_method_changed(self):
        """备份方式切换: 联动执行账号、提示与默认输出目录"""
        method = self.method_combo.currentData()
        self.exec_row.setVisible(method in ("dump", "exp"))
        self.dump_hint.setVisible(method in ("dump", "exp", "native", "mysqldump"))

        # 扩展名与文件名基名都跟随当前方式/库名, 文件名在执行时按规则生成
        self.output_row.set_suffix(backup_method_suffix(method))
        self.output_row.set_base_name(self.schema_combo.currentText() or "backup")

        if method == "exp":
            self.output_row.label.setText("输出目录")
            self.output_row.set_tooltip("")
            self.dump_hint.setText(
                "提示: 经典 exp 在本机执行, dump 直接写本地文件, "
                "不需要目录对象也不需要 SSH, 远程数据库同样可用。")
        elif method == "dump":
            self.output_row.label.setText("输出目录")
            self.output_row.set_tooltip("")
            if is_local_host((self.conn_info or {}).get('host')):
                self.dump_hint.setText(
                    "提示: 数据泵通过临时目录对象把 dump 直接写到下面选择的路径, "
                    "不需要手工配置目录对象。")
            else:
                self.dump_hint.setText(
                    "提示: 数据库不在本机, dump 会先写到服务器 DATA_PUMP_DIR, "
                    "再通过 SSH/SFTP 自动取回到下面选择的本地路径（需在连接属性配置 SSH 账号）。")
        elif method == "native":
            self.output_row.label.setText("备份目录")
            self.output_row.set_tooltip(
                "SQL Server 原生备份的 .bak 写在数据库服务器端, "
                "请填写服务器上存在且服务账户可写的目录")
            self.dump_hint.setText("提示: .bak 写在 SQL Server 服务端。默认放在程序所在目录, "
                                   "若数据库在另一台机器, 请改成服务器上的目录"
                                   "（需数据库服务账户可写）。")
        elif method == "mysqldump":
            self.output_row.label.setText("输出目录")
            self.output_row.set_tooltip("")
            self.dump_hint.setText("提示: 需要本机安装 mysqldump 并加入 PATH；"
                                   "密码通过环境变量传递，不出现在命令行中。")
        else:
            self.output_row.label.setText("输出目录")
            self.output_row.set_tooltip("")
            self.dump_hint.setVisible(False)

        # 换方式只切换扩展名与提示: 目录用户已选过就保留, 没选过才用该方式的默认目录
        if not self._output_edited or not self.output_row.directory():
            self._output_edited = False
            self.output_row.set_directory(self.default_output_dir(method))
        if method == "native":
            # .bak 落在数据库服务器端: 优先用实例默认备份目录
            self.fill_native_dir()

    def on_output_edited(self, _text=''):
        """标记用户已手动修改输出路径

        参数:
            _text: 当前文本（未使用, 兼容 textEdited 与 path_picked 两个信号）

        作者: user-lwl
        时间: 2026-11-24 09:25
        """
        self._output_edited = True

    def default_output_dir(self, method):
        """计算默认输出目录

        优先级: 该连接 + 备份方式上次使用的目录 -> 程序所在目录（exe 同目录）。
        备份文件统一落在程序目录下, 用户需要时可自行改到其它位置, 改过的目录会被记住。

        参数:
            method: 备份方式

        返回:
            str: 目录路径

        作者: user-lwl
        时间: 2026-11-24 09:25
        """
        conn_id = (self.conn_info or {}).get('id')
        saved = self.config_manager.get_backup_output_dir(conn_id, method)
        return saved or str(PROJECT_ROOT)

    def auto_fill_output(self):
        """按当前库与方式刷新默认输出目录（不弹选择框, 不覆盖用户手填内容）

        文件名不再预先拼进输入框: 统一由命名规则在执行时生成, 这里只负责目录。
        """
        if self._output_edited:
            return

        schema = self.schema_combo.currentText() or "backup"
        method = self.method_combo.currentData()

        self.output_row.set_base_name(schema)
        self.output_row.set_suffix(backup_method_suffix(method))
        self.output_row.set_directory(self.default_output_dir(method))

    def fill_native_dir(self):
        """按 SQL Server 实例默认备份目录填充 .bak 路径（后台查询）

        .bak 写在数据库服务器上, 远程部署时用程序目录作为默认值不可用,
        因此优先取实例的 InstanceDefaultBackupPath; 取不到时保留原路径。

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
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
            self._apply_native_path(result)

        self.runner.run(_work, on_done=_done, name="mssql-backup-dir")

    def _apply_native_path(self, directory):
        """使用 SQL Server 实例默认备份目录（文件名仍按统一规则生成）

        参数:
            directory: 数据库服务器端目录

        作者: user-lwl
        时间: 2026-11-27 08:32
        """
        if self._output_edited:
            # 用户已手动改过路径, 不再覆盖
            return
        self.output_row.set_base_name(self.schema_combo.currentText() or "backup")
        self.output_row.set_directory(directory)

    def browse_output(self):
        """浏览按钮: 选择本机输出目录

        SQL Server 原生备份的 .bak 在数据库服务器端, 本地目录选择器选不到,
        因此改为提示用户手工填写服务器目录。
        """
        if self.method_combo.currentData() == "native":
            warning(self, "路径说明",
                    "SQL Server 原生备份的 .bak 文件写在数据库服务器端，"
                    "请直接填写服务器上存在且服务账户可写的目录。")
            return
        self.output_row.browse_local()

    # ================= 执行 =================
    def start_backup(self):
        """校验参数并开始备份"""
        if self._running:
            return

        schema = self.schema_combo.currentText()
        if not schema:
            warning(self, "无法备份", "请选择要备份的库/Schema")
            return

        partial = self.partial_radio.isChecked()
        tables = self.checked_tables() if partial else None
        if partial and not tables:
            warning(self, "无法备份", "请至少勾选一张表")
            return

        # 文件名按 <库名>[_时间戳][_注释].<扩展名> 在本次执行时生成, 这里只校验目录
        directory = self.output_row.directory()
        if not directory:
            if self.method_combo.currentData() == "native":
                warning(self, "无法备份",
                        "请填写数据库服务器端的备份目录, 例如 D:\\Backup")
            else:
                warning(self, "无法备份", "请选择导出文件的保存目录")
            return
        output = self.output_row.build_path()
        if not output:
            warning(self, "无法备份", "请选择导出文件的保存目录")
            return

        method = self.method_combo.currentData()
        if method == "exp":
            available, message = oracle_tools.backup_method_available("exp")
            if not available:
                warning(self, "缺少工具",
                        f"{message}\n\n本机没有经典 exp 时, 可改用数据泵 expdp"
                        f"（远程库需配置 SSH 传输）, 或安装完整 Oracle 客户端。")
                return
            if not self.exec_user_edit.text().strip() or not self.exec_pwd_edit.text():
                warning(self, "无法备份", "请填写执行经典导出的数据库用户和密码")
                return
        if method == "dump":
            if not self.exec_user_edit.text().strip() or not self.exec_pwd_edit.text():
                warning(self, "无法备份", "请填写执行数据泵导出的数据库用户和密码")
                return
            # 数据库不在本机时 dump 只会落在服务器上, 先确保有可用的 SSH 账号取回
            if not is_local_host((self.conn_info or {}).get('host')):
                if ensure_ssh_settings(self, self.conn_info, self.config_manager) is None:
                    warning(self, "需要 SSH 传输",
                            "远程库的 dump 只会生成在数据库服务器上, 未配置 SSH 账号时"
                            "无法自动取回本地, 备份未开始。")
                    return
        if method == "mysqldump" and not find_mysqldump():
            warning(self, "缺少工具",
                    "未找到 mysqldump 命令，请安装 MySQL 客户端工具并加入 PATH 后重试。"
                    "如需导出通用 SQL 脚本，请使用工具栏的『转储 SQL 文件』。")
            return

        # 记住本次使用的目录: 同一连接 + 同一方式下次默认沿用
        self.config_manager.save_backup_output_dir(
            (self.conn_info or {}).get('id'), method, directory)

        self._running = True
        self._cancel_event.clear()
        self.buttons[self.start_button_text].setEnabled(False)
        self.buttons['取消执行'].setEnabled(True)
        self.status_label.setText(f"{self.action_label}进行中...")
        self.progress_bar.setRange(0, 0)
        self.log_text.clear()

        if method == "exp":
            self.run_exp_backup(schema, tables, output)
        elif method == "dump":
            self.run_dump_backup(schema, tables, output)
        elif method == "native":
            self.run_native_backup(schema, output)
        elif method == "mysqldump":
            self.run_mysqldump(schema, tables, output)
        else:
            self.run_sql_backup(schema, tables, output)

    def run_sql_backup(self, schema, tables, output):
        """执行 SQL 脚本备份（后台线程）

        参数:
            schema: 库名/Schema
            tables: 表名列表（None 表示整库）
            output: 输出文件
        """
        def _work(progress_cb, message_cb):
            def _progress(current, total, text):
                progress_cb(current, total, text)
                if text:
                    message_cb(text, "info")

            return backup_database(self.client, schema, tables, output,
                                   progress_cb=_progress,
                                   should_cancel=self._cancel_event.is_set)

        def _progress(current, total, text):
            if self._closed:
                return
            if total > 0:
                self.progress_bar.setRange(0, total)
                self.progress_bar.setValue(current)
            self.status_hint.setText(text)
            # 每张表都记一条日志; 表内"备份表 X (N 行)"的行数回报只更新状态栏,
            # 否则大数据表会刷出大量重复行
            if text and total and current <= total and ' 行)' not in text:
                self.append_log(f"{text} ({current}/{total})", "info")

        def _done(result, error):
            if self._closed:
                return
            self.finish_backup()
            if error:
                self.append_log(error, "error")
                show_error(self, f"{self.action_label}失败", error)
                return
            ok, msg, path = result
            if ok:
                self.append_log(msg, "success")
                self.status_label.setText(f"{self.action_label}完成")
                success(self, f"{self.action_label}完成", msg)
            else:
                self.append_log(msg, "error")
                show_error(self, f"{self.action_label}失败", msg)

        self.runner.run(_work, on_done=_done, on_progress=_progress, name="sql-backup")

    def run_exp_backup(self, schema, tables, output):
        """执行经典 exp 备份（后台线程）

        exp 是客户端工具, 数据经 SQL·Net 拉到本机后写到 output, 全程不需要
        目录对象、不需要 SSH; 远程库同样可用。数据库版本高于客户端时只提示
        风险, 不阻止执行。

        参数:
            schema: 要备份的库/Schema
            tables: 表名列表（None 表示整个用户）
            output: 本地 dmp 保存路径

        作者: user-lwl
        时间: 2026-11-27 09:04
        """
        exec_user = self.exec_user_edit.text().strip()
        conn_info = dict(self.conn_info or {})
        conn_info['username'] = exec_user
        conn_info['password'] = self.exec_pwd_edit.text()

        # 指定表: 用 库名.表名 限定（OWNER 与 TABLES 是互斥的导出模式）
        exp_tables = [f'{schema}.{table}' for table in tables] if tables else None
        exp_owner = None if tables else schema

        self.status_hint.setText("执行 exp 命令")
        self.append_log(f"输出文件: {output}", "info")
        self.append_log(f"执行用户: {exec_user}", "info")

        def _work(progress_cb, message_cb):
            log_filter = DumpLogFilter()

            def _emit(text):
                for level, display in log_filter.feed(text):
                    message_cb(display, level)

            # 版本提示: 11g exp 导 19c 属于逆向组合, 只提示不阻止
            try:
                note = oracle_tools.version_note(
                    'exp', oracle_tools.database_version(self.client))
            except Exception:
                note = ''
            if note:
                message_cb(note, "info")

            self.dump_runner.set_output_callback(_emit)
            self.dump_runner.set_error_callback(_emit)
            message_cb(f"开始导出: {os.path.basename(output)}", "info")
            exit_ok = self.dump_runner.export_exp(
                conn_info, output, exp_tables, exp_owner)
            ok = log_filter.is_success(exit_ok)
            return ok, log_filter.summary_text('export', ok)

        def _done(result, error):
            if self._closed:
                return
            self.finish_backup()
            if error:
                self.append_log(error, "error")
                show_error(self, "备份失败", error)
                return
            ok, msg = result
            self.append_log(msg, "success" if ok else "error")
            self.status_label.setText("备份完成" if ok else "备份失败")
            if ok:
                success(self, "备份完成", msg)
            else:
                show_error(self, "备份失败", msg)

        self.runner.run(_work, on_done=_done, on_message=self.append_log, name="exp-backup")

    def run_dump_backup(self, schema, tables, output):
        """执行 Oracle 数据泵备份（后台线程, 支持取消）

        expdp 只能通过目录对象写文件: 优先自动建临时目录对象指向用户选择的目录,
        dump 直接落到目标位置; 建不了时退化为写 DATA_PUMP_DIR 再取回本地。
        执行账号与要备份的库不同时（如 system 导出业务库）, 自动加 schemas=库名。

        参数:
            schema: 要备份的库/Schema
            tables: 表名列表（None 表示整库）
            output: 本地保存路径

        作者: user-lwl
        时间: 2026-11-24 23:55
        """
        # 执行 expdp 的账号: 默认连接用户, 可改成 system 等有 DBA 权限的账号
        exec_user = self.exec_user_edit.text().strip()
        conn_info = dict(self.conn_info or {})
        conn_info['username'] = exec_user
        conn_info['password'] = self.exec_pwd_edit.text()

        # 执行账号不是库的属主时, 必须用 schemas= 指定导出哪个库;
        # 此时指定表也要写成 库名.表名
        schemas = schema if schema and schema.upper() != exec_user.upper() else None
        if schemas and tables:
            tables = [f'{schemas}.{table}' for table in tables]

        self.status_hint.setText("执行 expdp 命令")
        self.append_log(f"输出文件: {output}", "info")
        self.append_log(f"执行用户: {exec_user}"
                        f"{f', 导出库: {schemas}' if schemas else ''}", "info")

        def _work(progress_cb, message_cb):
            log_filter = DumpLogFilter()

            def _emit(text):
                # expdp 的输出在后台线程触发, 过滤噪音后排队回主线程写日志
                for level, display in log_filter.feed(text):
                    message_cb(display, level)

            # 用执行账号单独建一条连接: 建目录对象需要 DBA 权限,
            # 界面上的连接用户可能只是普通业务账号
            dump_client = create_client(conn_info)
            ok, msg = dump_client.connect()
            if not ok:
                return False, f"连接数据库(执行导出)失败: {msg}"
            local_host = is_local_host(conn_info.get('host'))
            # 远程库: dump 只会落在服务器上, 需要 SFTP 账号把文件搬回本地
            remote_ssh = None if local_host else ssh_settings(conn_info)
            if not local_host and not remote_ssh:
                return False, ('远程库备份需要 SSH/SFTP 传输, 请在连接属性中配置 SSH 账号后重试')
            token = {}
            server_dir = ''

            try:
                if local_host:
                    # 1) 本机: 临时目录对象直接指向输出目录, dump 落到目标位置
                    directory, dump_name, token, err = stage_for_export(
                        dump_client, output, log=lambda text: message_cb(text, 'info'),
                        allow_temp=True)
                else:
                    # 1) 远程: 统一写服务器 DATA_PUMP_DIR, 导出后 SFTP 取回
                    directory, dump_name, server_dir, err = stage_for_remote_export(
                        dump_client, output, log=lambda text: message_cb(text, 'info'))
                if err:
                    release_stage(dump_client, token)
                    return False, err

                self.dump_runner.set_output_callback(_emit)
                self.dump_runner.set_error_callback(_emit)
                message_cb(f"开始导出: dumpfile={dump_name}", "info")
                try:
                    exit_ok = self.dump_runner.backup(conn_info, output, tables,
                                                      directory, dump_name, schemas)
                finally:
                    release_stage(dump_client, token)
                ok = log_filter.is_success(exit_ok)
                if not ok:
                    return False, log_filter.summary_text('export', ok)

                # 2) 确认文件落到用户选择的位置
                if local_host:
                    fetched, message = finish_export(token)
                else:
                    message_cb('导出完成, 开始通过 SFTP 取回本地...', 'info')
                    fetched, message = fetch_remote_export(
                        server_dir, dump_name, output, remote_ssh,
                        log=lambda text: message_cb(text, 'info'))
                message_cb(message, 'info' if fetched else 'error')
                if not fetched:
                    return False, message
                return True, log_filter.summary_text('export', True)
            finally:
                try:
                    dump_client.close()
                except Exception:
                    pass

        def _done(result, error):
            if self._closed:
                return
            self.finish_backup()
            if error:
                self.append_log(error, "error")
                show_error(self, "备份失败", error)
                return
            ok, msg = result
            self.append_log(msg, "success" if ok else "error")
            self.status_label.setText("备份完成" if ok else "备份失败")
            if ok:
                success(self, "备份完成", msg)
            else:
                show_error(self, "备份失败", msg)

        self.runner.run(_work, on_done=_done, on_message=self.append_log, name="dump-backup")

    def run_native_backup(self, database, output):
        """执行 SQL Server 原生备份（后台线程）

        参数:
            database: 数据库名
            output: 数据库服务器端的 .bak 路径
        """
        def _work(progress_cb, message_cb):
            return backup_sqlserver_native(self.client, database, output, progress_cb)

        def _progress(current, total, text):
            self.status_hint.setText(text or "正在执行原生备份")
            self.progress_bar.setRange(0, 0)

        def _done(result, error):
            if self._closed:
                return
            self.finish_backup()
            if error:
                self.append_log(error, "error")
                show_error(self, "备份失败", error)
                return
            ok, msg = result
            self.append_log(msg, "success" if ok else "error")
            self.status_label.setText("备份完成" if ok else "备份失败")
            if ok:
                success(self, "备份完成", msg)
            else:
                show_error(self, "备份失败", msg)

        self.runner.run(_work, on_done=_done, on_progress=_progress, name="native-backup")

    def run_mysqldump(self, database, tables, output):
        """执行 mysqldump 备份（后台线程）

        参数:
            database: 数据库名
            tables: 表名列表（None 表示整库）
            output: 客户端本地 .sql 文件路径
        """
        conn_info = dict(self.conn_info or {})

        def _work(progress_cb, message_cb):
            return backup_mysql_dump(conn_info, database, output, tables)

        def _done(result, error):
            if self._closed:
                return
            self.finish_backup()
            if error:
                self.append_log(error, "error")
                show_error(self, "备份失败", error)
                return
            ok, msg = result
            self.append_log(msg, "success" if ok else "error")
            self.status_label.setText("备份完成" if ok else "备份失败")
            if ok:
                success(self, "备份完成", msg)
            else:
                show_error(self, "备份失败", msg)

        self.runner.run(_work, on_done=_done, name="mysqldump-backup")

    def done(self, result):
        """关闭对话框前先取消正在执行的备份

        参数:
            result: QDialog.Accepted / QDialog.Rejected
        """
        if self._running:
            try:
                self.cancel_backup()
            except Exception:
                pass
        super().done(result)

    def cancel_backup(self):
        """取消正在执行的备份

        SQL 脚本备份通过标志位中止; 数据泵备份通过终止 expdp 进程中止。
        """
        if not self._running:
            return

        self._cancel_event.set()
        self.buttons['取消执行'].setEnabled(False)

        if self.dump_runner.is_running():
            self.dump_runner.cancel()
            self.append_log("已请求终止 expdp 命令, 等待进程退出...", "error")
        else:
            self.append_log(f"已请求取消{self.action_label}, 当前表处理完即停止...", "error")

    def finish_backup(self):
        """恢复执行状态与进度条"""
        self._running = False
        self._cancel_event.clear()
        self.buttons[self.start_button_text].setEnabled(True)
        self.buttons['取消执行'].setEnabled(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)

    def closeEvent(self, event):
        """关闭窗口时释放自建的独立连接

        参数:
            event: 关闭事件
        """
        try:
            self._closed = True
        except Exception:
            pass
        if getattr(self, '_own_client', None) is not None:
            try:
                self._own_client.close()
            except Exception:
                pass
            self._own_client = None
        super().closeEvent(event)

    def append_log(self, text, level="info"):
        """向执行日志追加文本（带颜色, 一条一行）

        用 insertBlock 逐行插入, 避免 <br/> 被文本块合并导致多条日志挤在一行。

        参数:
            text: 日志文本（可含换行）
            level: info/success/error
        """
        if not text:
            return
        color = {"success": "#16a34a", "error": "#dc2626"}.get(level, "#4b5563")
        cursor = self.log_text.textCursor()
        cursor.movePosition(cursor.End)

        for line in str(text).splitlines() or ['']:
            if not (self.log_text.document().isEmpty() and cursor.atStart()):
                cursor.insertBlock()
            escaped = (line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
            cursor.insertHtml(f'<span style="color: {color};">{escaped}</span>')

        self.log_text.setTextCursor(cursor)
        self.log_text.ensureCursorVisible()
