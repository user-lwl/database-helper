# -*- coding: utf-8 -*-
"""
还原配置对话框
支持 SQL 脚本还原与 Oracle 数据泵(impdp)还原。
作者: user-lwl
时间: 2026-11-22 20:20
"""

import os
import re
import threading
from pathlib import Path

from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                             QComboBox, QLineEdit, QFileDialog, QProgressBar, QTextEdit,
                             QListWidget, QListWidgetItem, QAbstractItemView,
                             QCheckBox)
from PyQt5.QtCore import Qt, QTimer, pyqtSignal

from core import oracle_tools
from core.db_client import DB_MYSQL, DB_ORACLE, DB_SQLSERVER, DB_TYPE_LABELS, create_client
from core.sql_backup import (parse_script_tables, restore_from_script,
                             split_sql_statements)
from core.dump_log import DumpLogFilter
from core.oracle_dump import (OracleDumpRunner, create_schema_user, detect_dump_kind,
                              detect_dump_version, fix_dump_exp_version,
                              has_user_admin_privilege, is_local_host,
                              recreate_schema_user, release_stage,
                              remove_remote_file, stage_for_import,
                              upload_for_remote_import, user_exists)
from core.remote_transfer import ssh_settings
from core.sqlserver_restore import restore_sqlserver_native
from core.task_runner import TaskRunner
from ui.dialog_base import StyledDialog
from ui.msgbox import warning, error as show_error, success, confirm
from ui.ssh_dialog import ensure_ssh_settings
from ui.widgets import Card, make_title_label
from utils.config_manager import ConfigManager


class RestoreDialog(StyledDialog):
    """还原配置对话框

    选择备份文件与还原方式, 后台执行并展示进度与日志。
    """

    # 后台探测执行账号权限后, 回到主线程更新界面
    privilege_checked = pyqtSignal(bool)

    def __init__(self, conn_info, client, schema=None, parent=None, own_connection=False,
                 force_method=None):
        # 「运行 SQL 文件」入口复用本对话框, 标题需要区分
        super().__init__(parent, title="运行 SQL 文件" if force_method == 'sql' else "还原",
                         width=640)
        self.conn_info = conn_info
        # 指定还原方式: 用于「运行 SQL 文件」独立入口, 强制走 .sql 脚本
        self.force_method = force_method
        # 单纯执行 SQL 文件: 不做还原模式/表筛选等额外处理, 按脚本原样执行
        self.is_run_sql = force_method == 'sql'

        # 独立连接: 避免与主界面/定时任务共用同一连接导致"连接繁忙"
        self._own_client = None
        if own_connection and conn_info:
            own = create_client(conn_info)
            ok, _message = own.connect()
            if ok:
                self._own_client = own
                client = own

        self.client = client
        # 默认目标库（从树中选中库/表进入时带过来）
        # 只接受字符串: 误把父窗口当 schema 传入时, 避免后续 QComboBox.findText 崩溃
        self.schema = schema if isinstance(schema, str) else ''
        # 本次还原过程中新建的库, 供主窗口刷新树使用
        self.created_databases = []
        # 用 .bak 覆盖过的数据库名（主窗口据此重新连接）
        self.native_restored = ''
        self.runner = TaskRunner(self)
        self.dump_runner = OracleDumpRunner()
        self.db_type = conn_info.get('db_type') or DB_ORACLE
        self.is_oracle = self.db_type == DB_ORACLE
        self._running = False
        self._statement_count = 0
        # SQL 脚本还原的取消标志（数据泵取消由 dump_runner.cancel 处理）
        self._cancel_event = threading.Event()
        # dump 文件格式: exp（经典导出, 用 imp）/ dp（数据泵, 用 impdp）
        self._dump_kind = 'dp'
        # 执行账号是否有创建/删除用户的权限（决定是否显示"重建目标用户"选项）
        self._can_manage_user = False
        # 权限探测序号: 账号改得快时只认最后一次结果
        self._priv_seq = 0

        # 先接信号再建界面: 界面初始化时就会发起一次权限探测
        self.privilege_checked.connect(self.on_privilege_checked)
        self.init_ui()
        # 打开对话框后立即探测执行账号权限, 决定是否显示"重建目标用户"
        QTimer.singleShot(0, self.check_exec_privilege)

    def restore_methods(self):
        """按数据库类型给出可用的还原方式

        MySQL 用 .sql 脚本, Oracle 用 .dmp 数据泵, SQL Server 用 .bak 原生备份;
        「运行 SQL 文件」入口通过 force_method 强制走 .sql。

        返回:
            list: [(显示文字, 方式标识)]
        """
        if self.force_method == 'sql':
            return [("SQL 脚本 (.sql)", "sql")]
        if self.is_oracle:
            # 具体用 imp 还是 impdp 由文件头自动判定（exp 文件走 imp）
            return [("Oracle 备份文件 (.dmp)", "dump")]
        if self.db_type == DB_SQLSERVER:
            return [("SQL Server 原生备份 (.bak)", "native")]
        return [("SQL 脚本 (.sql)", "sql")]

    def init_ui(self):
        """初始化对话框布局"""
        db_label = DB_TYPE_LABELS.get(self.conn_info.get('db_type'), 'Oracle')
        header_title = "运行 SQL 文件" if self.force_method == 'sql' else "还原"
        self.add_header(header_title,
                        f"目标连接: {self.conn_info.get('name') or self.conn_info.get('host')}  [{db_label}]")

        layout = QVBoxLayout()
        layout.setSpacing(8)

        # 还原方式
        self.method_row = QWidget()
        method_row = self.method_row
        method_layout = QHBoxLayout(method_row)
        method_layout.setContentsMargins(0, 0, 0, 0)
        method_layout.setSpacing(8)
        method_label = QLabel("还原方式")
        method_label.setFixedWidth(64)
        method_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        method_label.setStyleSheet("color: #4b5563;")
        self.method_combo = QComboBox()
        for text, data in self.restore_methods():
            self.method_combo.addItem(text, data)
        self.method_combo.currentIndexChanged.connect(self.on_method_changed)
        # 每种数据库只支持一种还原格式, 没有可选项时禁用下拉, 仅作说明
        self.method_combo.setEnabled(self.method_combo.count() > 1)
        method_layout.addWidget(method_label)
        method_layout.addWidget(self.method_combo)
        method_layout.addStretch()
        layout.addWidget(method_row)

        # 还原到（目标库/Schema）: 可直接下拉选择, 也可手动输入或新建库
        self.target_row = QWidget()
        target_layout = QHBoxLayout(self.target_row)
        target_layout.setContentsMargins(0, 0, 0, 0)
        target_layout.setSpacing(8)
        self.target_label = QLabel("还原到")
        self.target_label.setFixedWidth(64)
        self.target_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.target_label.setStyleSheet("color: #4b5563;")
        self.target_combo = QComboBox()
        self.target_combo.setMinimumWidth(240)
        self.target_combo.setEditable(True)
        self.target_combo.lineEdit().setPlaceholderText("选择或输入目标库名")
        self.target_combo.setInsertPolicy(QComboBox.NoInsert)
        # 新建数据库/用户: MySQL/SQL Server 建库, Oracle 建用户（Schema）
        self.new_db_btn = QPushButton("新建数据库/用户…")
        self.new_db_btn.setToolTip(
            "MySQL / SQL Server 新建数据库；Oracle 新建用户（Schema 与用户绑定）")
        self.new_db_btn.clicked.connect(self.create_target_db_or_user)
        # 两种能力都不支持时才隐藏
        if not (self.client.supports_database_ddl() or self.client.supports_create_user()):
            self.new_db_btn.setVisible(False)
        target_layout.addWidget(self.target_label)
        target_layout.addWidget(self.target_combo, 1)
        target_layout.addWidget(self.new_db_btn)
        layout.addWidget(self.target_row)

        # 还原模式: 覆盖（先删后建） 还是 追加（保留已有表只插数据）
        self.mode_row = QWidget()
        mode_layout = QHBoxLayout(self.mode_row)
        mode_layout.setContentsMargins(0, 0, 0, 0)
        mode_layout.setSpacing(8)
        mode_label = QLabel("还原模式")
        mode_label.setFixedWidth(64)
        mode_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        mode_label.setStyleSheet("color: #4b5563;")
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("覆盖还原 (先删除同名表再重建)", "overwrite")
        self.mode_combo.addItem("追加数据 (保留已有表, 只插入数据)", "append")
        mode_layout.addWidget(mode_label)
        mode_layout.addWidget(self.mode_combo, 1)
        layout.addWidget(self.mode_row)

        # 备份文件
        file_row = QWidget()
        file_layout = QHBoxLayout(file_row)
        file_layout.setContentsMargins(0, 0, 0, 0)
        file_layout.setSpacing(8)
        self.file_label = QLabel("脚本文件")
        self.file_label.setFixedWidth(64)
        self.file_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.file_label.setStyleSheet("color: #4b5563;")
        self.file_edit = QLineEdit()
        self.file_edit.setPlaceholderText("选择要还原的备份文件...")
        self.browse_btn = QPushButton("选择文件")
        self.browse_btn.setObjectName("primaryBtn")
        self.browse_btn.clicked.connect(self.browse_file)
        file_layout.addWidget(self.file_label)
        file_layout.addWidget(self.file_edit, 1)
        file_layout.addWidget(self.browse_btn)
        layout.addWidget(file_row)

        # 修改版本号（仅 Oracle dump 还原时显示）: 勾选后自动识别 dmp 与目标库
        # 版本号回填到两个输入框, 导入时把 exp 文件头版本改为目标库版本,
        # 解决跨版本导入报 IMP-00010 头校验失败的问题
        self.version_row = QWidget()
        version_layout = QHBoxLayout(self.version_row)
        version_layout.setContentsMargins(0, 0, 0, 0)
        version_layout.setSpacing(8)

        self.version_check = QCheckBox("修改版本号")
        self.version_check.setToolTip(
            "勾选后自动识别 dmp 文件版本与目标库版本并填入两个输入框;\n"
            "还原时会把经典 exp 文件头的版本号改为目标库版本生成临时副本再导入,\n"
            "解决 Oracle 版本不兼容导致的导入失败（IMP-00010）。\n"
            "注意: 数据泵 expdp 文件不支持改文件头（选中后此项将被禁用）。")

        self.dmp_version_edit = QLineEdit()
        self.dmp_version_edit.setPlaceholderText("dmp 版本(自动识别)")
        self.dmp_version_edit.setFixedWidth(140)
        self.dmp_version_edit.setEnabled(False)

        self.target_version_edit = QLineEdit()
        self.target_version_edit.setPlaceholderText("目标库版本(自动识别)")
        self.target_version_edit.setFixedWidth(140)
        self.target_version_edit.setEnabled(False)

        version_layout.addSpacing(64)
        version_layout.addWidget(self.version_check)
        version_layout.addWidget(self.dmp_version_edit)
        version_layout.addWidget(self.target_version_edit)
        version_layout.addStretch()
        # 与文件行一起, 只在 dump 还原方式下显示
        self.version_row.setVisible(False)
        layout.addWidget(self.version_row)

        # 勾选状态变化: 联动两个版本输入框的可用性与自动识别
        self.version_check.toggled.connect(self.on_version_fix_toggled)

        # 表筛选: 选中脚本后自动列出表, 可只还原其中几张
        self.table_row = QWidget()
        table_layout = QVBoxLayout(self.table_row)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.setSpacing(4)

        table_head = QHBoxLayout()
        table_head.setContentsMargins(0, 0, 0, 0)
        table_label = QLabel("表筛选")
        table_label.setFixedWidth(64)
        table_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        table_label.setStyleSheet("color: #4b5563;")
        self.table_count_label = QLabel("选择脚本后自动解析")
        self.table_count_label.setStyleSheet("color: #9ca3af;")
        self.select_all_btn = QPushButton("全选")
        self.select_none_btn = QPushButton("全不选")
        self.select_all_btn.clicked.connect(lambda: self.set_all_tables(True))
        self.select_none_btn.clicked.connect(lambda: self.set_all_tables(False))
        table_head.addWidget(table_label)
        table_head.addWidget(self.table_count_label)
        table_head.addStretch()
        table_head.addWidget(self.select_all_btn)
        table_head.addWidget(self.select_none_btn)
        table_layout.addLayout(table_head)

        self.table_list = QListWidget()
        self.table_list.setMaximumHeight(96)
        self.table_list.setSelectionMode(QAbstractItemView.NoSelection)
        table_layout.addWidget(self.table_list)
        layout.addWidget(self.table_row)

        # 数据泵参数（目录对象 + 表存在时动作）
        self.dump_row = QWidget()
        dump_layout = QVBoxLayout(self.dump_row)
        dump_layout.setContentsMargins(0, 0, 0, 0)
        dump_layout.setSpacing(6)

        def _label(text, width=64):
            """构造右对齐的表单标签

            参数:
                text: 标签文字
                width: 固定宽度

            返回:
                QLabel: 标签
            """
            label = QLabel(text)
            label.setFixedWidth(width)
            label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            label.setStyleSheet("color: #4b5563;")
            return label

        # 行1: 执行用户 + 密码（数据泵需要 DBA 权限执行导入）
        dump_row1 = QWidget()
        l1 = QHBoxLayout(dump_row1)
        l1.setContentsMargins(0, 0, 0, 0)
        l1.setSpacing(8)

        self.exec_user_edit = QLineEdit(self.conn_info.get('username') or '')
        self.exec_user_edit.setFixedWidth(150)
        self.exec_user_edit.setToolTip("执行导入的数据库用户, 建议使用 system 等有 DBA 权限的账号")
        self.exec_pwd_edit = QLineEdit(self.conn_info.get('password') or '')
        self.exec_pwd_edit.setEchoMode(QLineEdit.Password)
        self.exec_pwd_edit.setFixedWidth(150)
        self.exec_pwd_edit.setToolTip("执行导入的数据库用户密码")
        # 账号或密码改完后重新判定权限, 决定是否显示"重建目标用户"
        self.exec_user_edit.editingFinished.connect(self.check_exec_privilege)
        self.exec_pwd_edit.editingFinished.connect(self.check_exec_privilege)

        l1.addWidget(_label("执行用户"))
        l1.addWidget(self.exec_user_edit)
        l1.addWidget(self.exec_pwd_edit)
        l1.addStretch()
        dump_layout.addWidget(dump_row1)

        # 行2: DMP 用户名（源用户）+ 导入模式
        dump_row2 = QWidget()
        l2 = QHBoxLayout(dump_row2)
        l2.setContentsMargins(0, 0, 0, 0)
        l2.setSpacing(8)

        self.dmp_user_edit = QLineEdit()
        self.dmp_user_edit.setPlaceholderText("dump 文件中的原用户名（留空表示不重映射）")
        self.dmp_user_edit.setToolTip(
            "数据泵备份里记录了导出时的用户名, 还原到其它用户需要按『原用户:目标用户』重映射")

        self.import_mode_combo = QComboBox()
        self.import_mode_combo.addItem("覆盖导入（先删除同名表再重建）", "replace")
        self.import_mode_combo.addItem("追加导入全部数据", "append")
        self.import_mode_combo.addItem("导入指定表", "tables")
        self.import_mode_combo.currentIndexChanged.connect(self.on_import_mode_changed)

        l2.addWidget(_label("DMP 用户"))
        l2.addWidget(self.dmp_user_edit, 1)
        l2.addWidget(_label("导入模式", 56))
        l2.addWidget(self.import_mode_combo)
        dump_layout.addWidget(dump_row2)

        # 行2.5: 删除并重建目标用户（需要 DBA 权限, 无权限时整行不显示）
        self.recreate_row = QWidget()
        lr = QHBoxLayout(self.recreate_row)
        lr.setContentsMargins(0, 0, 0, 0)
        lr.setSpacing(8)

        self.recreate_check = QCheckBox("还原前删除并重建目标用户（DROP USER ... CASCADE）")
        self.recreate_check.setToolTip(
            "勾选后先 DROP USER 目标用户 CASCADE, 再按默认表空间重建, "
            "然后用 remap_schema 把 dump 中的用户映射过来;\n"
            "重建后的目标用户密码与上面执行用户的密码相同;\n"
            "目标用户下的所有对象会被删除, 请确认可以清空后再勾选。")

        # 密码直接沿用执行用户的密码, 不再单独输入
        self.recreate_hint = QLabel("重建后密码与执行用户相同")
        self.recreate_hint.setStyleSheet("color: #6b7280; font-size: 12px;")

        lr.addWidget(_label(""))
        lr.addWidget(self.recreate_check)
        lr.addWidget(self.recreate_hint)
        lr.addStretch()
        # 默认隐藏, 探测到执行账号有 DBA 权限后才显示
        self.recreate_row.setVisible(False)
        dump_layout.addWidget(self.recreate_row)

        # 行3: 指定表（一行一个）+ 重复表处理同排, 表名框宽度与上方输入框对齐
        self.dmp_tables_row = QWidget()
        l3 = QHBoxLayout(self.dmp_tables_row)
        l3.setContentsMargins(0, 0, 0, 0)
        l3.setSpacing(8)

        self.dmp_tables_edit = QTextEdit()
        self.dmp_tables_edit.setPlaceholderText("要导入的表名, 一行一个（不带用户名）")
        self.dmp_tables_edit.setMaximumHeight(64)

        tables_label = _label("表名", 64)
        tables_label.setAlignment(Qt.AlignRight | Qt.AlignTop)
        l3.addWidget(tables_label)
        l3.addWidget(self.dmp_tables_edit, 1)

        # 重复表处理放在右侧, 与上方"导入模式"同列, 避免表名框撑满整行
        self.dump_action_row = QWidget()
        action_layout = QVBoxLayout(self.dump_action_row)
        action_layout.setContentsMargins(0, 0, 0, 0)
        action_layout.setSpacing(2)
        self.action_combo = QComboBox()
        self.action_combo.addItem("删除表重新创建（REPLACE）", "REPLACE")
        self.action_combo.addItem("追加导入，保留原表数据（APPEND）", "APPEND")
        self.action_combo.addItem("跳过已存在的表（SKIP）", "SKIP")
        action_label = _label("重复表", 56)
        action_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        action_layout.addWidget(action_label)
        action_layout.addWidget(self.action_combo)
        action_layout.addStretch()
        self.dump_action_row.setFixedWidth(max(180, self.import_mode_combo.sizeHint().width()))
        l3.addWidget(self.dump_action_row)

        self.dmp_tables_row.setVisible(False)
        dump_layout.addWidget(self.dmp_tables_row)

        self.dump_row.setVisible(False)
        layout.addWidget(self.dump_row)

        # 提示
        self.hint_label = QLabel("提示: 脚本中的表会还原到上面选择的目标库，脚本内原有的库前缀会被替换。")
        self.hint_label.setWordWrap(True)
        self.hint_label.setStyleSheet("color: #9ca3af; font-size: 9px;")
        layout.addWidget(self.hint_label)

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

        run_layout.addWidget(make_title_label("执行日志"))
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setProperty("logArea", True)
        self.log_text.setMinimumHeight(90)
        run_layout.addWidget(self.log_text)

        self._root_layout.addWidget(run_card)
        self._root_layout.addStretch()

        # 运行 SQL 文件时主按钮叫"开始执行", 与还原区分
        start_text = "开始执行" if self.is_run_sql else "开始还原"
        self.buttons = self.add_button_row([
            (start_text, self.start_restore, "primaryBtn", True),
            ("取消执行", self.cancel_restore, "", False),
            ("关闭", self.reject, "", False),
        ])
        self.buttons['取消执行'].setEnabled(False)
        self.start_btn = self.buttons[start_text]

        # 选择脚本后自动解析里面的表
        self.file_edit.textChanged.connect(self.load_script_tables)
        # 文件变化时联动: 判定 exp/expdp 格式, 控制修改版本号选项与版本识别
        self.file_edit.textChanged.connect(self.on_file_changed_for_version)

        # 按当前方式同步一次界面（Oracle 默认就是数据泵, 需要提前切换控件状态）
        self.on_method_changed()

        # 加载可选的目标库列表
        self.load_schemas()

    # ================= 目标库 =================
    def load_schemas(self):
        """加载目标库/Schema 列表（后台）"""
        def _work(progress_cb, message_cb):
            return self.client.list_schemas()

        def _done(result, error):
            if self._closed:
                return
            if error or not result:
                return
            self.target_combo.blockSignals(True)
            self.target_combo.clear()
            for name in result:
                self.target_combo.addItem(name)
            if self.method_combo.currentData() == "dump" and not self.schema:
                # 数据泵默认按 dump 中的原用户导入: 只有树中未选具体库时目标用户才留空
                self.target_combo.setCurrentIndex(-1)
                self.target_combo.clearEditText()
            elif self.schema and self.schema in result:
                # 树中选中了具体库: 自动填入目标库/目标用户
                self.target_combo.setCurrentText(self.schema)
            elif not self.target_combo.currentText():
                self.target_combo.setCurrentIndex(0)
            self.target_combo.blockSignals(False)

        self.runner.run(_work, on_done=_done, name="restore-schemas")

    def create_target_db_or_user(self):
        """按数据库类型新建目标库或用户

        MySQL / SQL Server: 新建数据库（MySQL 可选字符集与排序规则）;
        Oracle: Schema 与用户绑定, 改为新建用户。

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        if self.client.supports_database_ddl():
            self.create_target_database()
        elif self.client.supports_create_user():
            self.create_target_user()
        else:
            warning(self, "不支持新建",
                    "当前数据库不支持在界面中新建数据库或用户。")

    def create_target_database(self):
        """新建目标数据库并自动选中

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        if not self.client.supports_database_ddl():
            warning(self, "不支持新建数据库",
                    "当前数据库不支持在界面中新建数据库。")
            return

        from ui.create_database_dialog import CreateDatabaseDialog
        dialog = CreateDatabaseDialog(self.client, self.conn_info, self)
        if dialog.exec_() != dialog.Accepted:
            return

        name = dialog.created_database
        self.created_databases.append(name)
        if self.target_combo.findText(name) < 0:
            self.target_combo.addItem(name)
        self.target_combo.setCurrentText(name)
        self.append_log(f"已创建目标数据库: {name}", "success")
        self.status_label.setText(f"目标库已就绪: {name}")

    def create_target_user(self):
        """新建目标用户（Oracle）并自动选中

        Oracle 的 Schema 与用户绑定, 新建用户即新建一个可导入的 Schema。

        作者: user-lwl
        时间: 2026-11-26 10:20
        """
        from ui.create_user_dialog import CreateUserDialog
        dialog = CreateUserDialog(self.client, self.conn_info, self)
        if dialog.exec_() != dialog.Accepted:
            return

        name = dialog.created_user
        self.created_databases.append(name)
        if self.target_combo.findText(name) < 0:
            self.target_combo.addItem(name)
        self.target_combo.setCurrentText(name)
        self.append_log(f"已创建目标用户: {name}", "success")
        self.status_label.setText(f"目标用户已就绪: {name}")

    def load_script_tables(self):
        """解析脚本包含的表, 供用户勾选要还原的表"""
        # 运行 SQL 文件不做表筛选, 无需解析
        if self.method_combo.currentData() != 'sql' or self.is_run_sql:
            return

        path = self.file_edit.text().strip()
        if not path or not os.path.isfile(path):
            return

        try:
            with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                script = f.read()
        except OSError as e:
            self.append_log(f"读取脚本失败: {e}", "error")
            return

        names = parse_script_tables(script)
        self.table_list.clear()
        for name in names:
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked)
            self.table_list.addItem(item)

        self.table_count_label.setText(
            f"共 {len(names)} 张表" if names else "脚本中没有表标记, 将整体还原")

    def set_all_tables(self, checked):
        """全选/全不选表

        参数:
            checked: True 全选, False 全不选
        """
        state = Qt.Checked if checked else Qt.Unchecked
        for index in range(self.table_list.count()):
            self.table_list.item(index).setCheckState(state)

    def selected_tables(self):
        """读取勾选的表名

        返回:
            list: 勾选的表名; 未解析或全选时返回 None（表示不过滤）
        """
        total = self.table_list.count()
        if total == 0:
            return None
        checked = [self.table_list.item(i).text() for i in range(total)
                   if self.table_list.item(i).checkState() == Qt.Checked]
        if len(checked) == total:
            return None
        return checked

    def on_method_changed(self):
        """还原方式切换: 联动文件类型、目标库与数据泵参数"""
        method = self.method_combo.currentData()
        is_dump = method == "dump"
        is_native = method == "native"

        self.dump_row.setVisible(is_dump)
        # 修改版本号选项只对 Oracle dump 还原有意义
        self.version_row.setVisible(is_dump)
        # 数据泵模式下目标库下拉用于把 dump 中的原用户重映射到目标用户, 因此始终显示
        self.target_row.setVisible(True)
        # 运行 SQL 文件只做"选库 + 选文件 + 执行", 不提供还原方式/模式/表筛选
        show_script_options = method == "sql" and not self.is_run_sql
        self.method_row.setVisible(not self.is_run_sql)
        self.mode_row.setVisible(show_script_options)
        self.table_row.setVisible(show_script_options)

        if is_dump:
            self.target_label.setText("目标用户")
            self.target_combo.lineEdit().setPlaceholderText("留空表示导入到 dump 中的原用户")
            if self.schema:
                # 树中选中了具体库: 默认导入到该库对应的用户
                self.target_combo.setCurrentText(self.schema)
            else:
                # 未选中库时默认不做用户重映射, 清掉残留的目标用户
                self.target_combo.setCurrentIndex(-1)
                self.target_combo.clearEditText()
            self.file_label.setText("dump 文件")
            self.file_edit.setPlaceholderText("选择要还原的 dump 文件...")
            if is_local_host((self.conn_info or {}).get('host')):
                self.hint_label.setText(
                    "提示: 程序会自动识别格式——经典 exp 文件用 imp 直接读本机文件, "
                    "数据泵文件自动放到服务器 DATA_PUMP_DIR 后用 impdp 导入；"
                    "不填目标用户时按 dump 中的原用户导入。")
            else:
                self.hint_label.setText(
                    "提示: 经典 exp 文件由 imp 直接读本机文件, 不需要 SSH; "
                    "数据泵 expdp 文件需要 SSH/SFTP 上传到服务器 DATA_PUMP_DIR, "
                    "导入完成后自动清理（SSH 在连接属性中配置）。")
        elif is_native:
            self.target_label.setText("还原到")
            self.target_combo.lineEdit().setPlaceholderText("选择或输入目标库名")
            self.file_label.setText(".bak 文件")
            self.file_edit.setPlaceholderText("输入数据库服务器端的 .bak 完整路径...")
            self.hint_label.setText(
                "提示: .bak 需位于 SQL Server 服务器端，请直接填写服务器路径"
                "（本地文件对话框选不到）；还原会用备份内容整体覆盖目标库"
                "（含结构），目标库已存在时会先断开其连接。")
        elif self.is_run_sql:
            self.target_label.setText("目标库")
            self.target_combo.lineEdit().setPlaceholderText("选择或输入要执行脚本的库")
            self.file_label.setText("SQL 文件")
            self.file_edit.setPlaceholderText("选择要执行的 SQL 文件...")
            self.hint_label.setText(
                "提示: 将按脚本内容原样执行；脚本中的库前缀会替换为所选目标库。")
        else:
            self.target_label.setText("还原到")
            self.target_combo.lineEdit().setPlaceholderText("选择或输入目标库名")
            self.file_label.setText("脚本文件")
            self.file_edit.setPlaceholderText("选择要还原的备份文件...")
            self.hint_label.setText(
                "提示: 脚本中的表会还原到上面选择的目标库（脚本内原有的库前缀会被替换）。")

        if not is_dump:
            # 从数据泵切回时恢复成树中带过来的目标库
            if self.schema and self.target_combo.findText(self.schema) >= 0:
                self.target_combo.setCurrentText(self.schema)
            elif not self.target_combo.currentText().strip():
                index = self.target_combo.findText(self.schema) if self.schema else -1
                self.target_combo.setCurrentIndex(index if index >= 0 else 0)

        self.file_edit.clear()
        self.table_list.clear()
        self.table_count_label.setText("选择脚本后自动解析")

        # 数据泵模式下按执行账号权限决定是否显示"重建目标用户"
        self.update_recreate_row_visibility()
        if is_dump:
            self.check_exec_privilege()

    def on_import_mode_changed(self):
        """导入模式切换: 联动指定表输入与重复表处理

        "导入指定表"由用户自选表名并决定重复表动作;
        "覆盖导入/追加导入"的重复表动作已由模式本身确定。
        """
        mode = self.import_mode_combo.currentData()
        is_tables = mode == 'tables'

        self.dmp_tables_row.setVisible(is_tables)
        self.dump_action_row.setVisible(is_tables)

        # 模式本身已确定重复表动作, 同步到"重复表"下拉, 避免两个控件显示不一致
        if mode == 'replace':
            self.action_combo.setCurrentIndex(self.action_combo.findData("REPLACE"))
        elif mode == 'append':
            self.action_combo.setCurrentIndex(self.action_combo.findData("APPEND"))

    def on_version_fix_toggled(self, checked):
        """勾选"修改版本号"后联动两个版本输入框, 并后台识别版本号

        参数:
            checked: 是否勾选

        作者: user-lwl
        时间: 2026-11-28 09:30
        """
        self.dmp_version_edit.setEnabled(checked)
        self.target_version_edit.setEnabled(checked)
        if not checked:
            return

        # 没选文件时提示先选文件; 选了文件则后台识别 dmp 版本
        file_path = self.file_edit.text().strip()
        if not file_path or not os.path.isfile(file_path):
            self.append_log("勾选了修改版本号, 但尚未选择有效的 dump 文件, "
                            "请先选择文件后再自动识别版本。", "error")
            return
        self.detect_versions(file_path)

    def on_file_changed_for_version(self):
        """选择的 dump 文件变化后联动"修改版本号"选项

        经典 exp 文件才支持改文件头版本号; 选中数据泵 expdp 文件时
        其版本号嵌在二进制结构里, 改动会损坏文件, 因此直接禁用勾选框。

        作者: user-lwl
        时间: 2026-11-28 10:50
        """
        file_path = self.file_edit.text().strip()
        if not file_path or not os.path.isfile(file_path):
            # 无有效文件: 恢复可选状态
            self.version_check.setEnabled(True)
            return

        dump_kind = detect_dump_kind(file_path)
        if dump_kind == 'dp':
            # 数据泵文件: 禁用勾选并说明原因
            self.version_check.setEnabled(False)
            self.version_check.setChecked(False)
            self.dmp_version_edit.setEnabled(False)
            self.target_version_edit.setEnabled(False)
            return

        # 经典 exp 文件: 允许勾选
        self.version_check.setEnabled(True)
        if self.version_check.isChecked():
            self.detect_versions(file_path)

    def detect_versions(self, file_path):
        """后台识别 dump 文件版本与目标库版本并回填输入框

        dmp 版本读文件头; 目标库版本查询 v$version。
        识别失败时输入框留空, 用户可手工填写。

        参数:
            file_path: dump 文件路径

        作者: user-lwl
        时间: 2026-11-28 09:30
        """
        def _work(progress_cb, message_cb):
            dump_version = detect_dump_version(file_path)
            target_version = ''
            try:
                ok, result = self.client.execute_sql(
                    "select banner from v$version where rownum = 1")
                if ok and result.get('rows'):
                    # banner 形如 "Oracle Database 11g Enterprise Edition Release 11.2.0.4.0 - 64bit ..."
                    match = re.search(r'Release\s+(\d+\.\d+(?:\.\d+)*)', str(result['rows'][0][0]))
                    if match:
                        target_version = match.group(1)
            except Exception:
                pass
            return dump_version, target_version

        def _done(result, error):
            if self._closed:
                return
            if error or not result:
                self.append_log(f"自动识别版本号失败: {error or '无结果'}", "error")
                return
            dump_version, target_version = result
            if dump_version:
                self.dmp_version_edit.setText(dump_version)
            else:
                self.append_log("未能从文件头识别 dmp 版本号, 请手工填写", "info")
            if target_version:
                self.target_version_edit.setText(target_version)
            else:
                self.append_log("未能查询目标库版本号, 请手工填写", "info")

        self.runner.run(_work, on_done=_done, name="detect-dump-version")

    def check_exec_privilege(self):
        """后台探测执行账号是否有创建/删除用户的权限

        数据泵参数里的执行账号可能从连接用户改成了 system,
        因此每次账号/密码变化后重新判定, 无权限时隐藏"重建目标用户"选项。

        作者: user-lwl
        时间: 2026-11-25 00:20
        """
        if not self.is_oracle or self.force_method == 'sql':
            return
        if self.method_combo.currentData() != 'dump' or self._running:
            return
        username = self.exec_user_edit.text().strip()
        password = self.exec_pwd_edit.text()
        if not username or not password:
            self.on_privilege_checked(False)
            return

        conn_info = dict(self.conn_info or {})
        conn_info['username'] = username
        conn_info['password'] = password

        def _work():
            probe = None
            try:
                probe = create_client(conn_info)
                ok, _msg = probe.connect()
                if not ok:
                    return False
                return has_user_admin_privilege(probe)
            except Exception:
                return False
            finally:
                if probe is not None:
                    try:
                        probe.close()
                    except Exception:
                        pass

        self._priv_seq += 1
        seq = self._priv_seq

        def _run():
            allowed = bool(_work())
            # 期间用户又改了账号, 本次结果作废
            if seq != self._priv_seq:
                return
            # 对话框可能已关闭或销毁, 此时发信号会访问已释放的 C++ 对象
            if getattr(self, '_closed', False):
                return
            try:
                from PyQt5 import sip
                if sip.isdeleted(self):
                    return
            except Exception:
                pass
            self.privilege_checked.emit(allowed)

        threading.Thread(target=_run, daemon=True).start()

    def on_privilege_checked(self, can_manage):
        """权限探测结果回到界面: 决定是否显示"重建目标用户"选项

        参数:
            can_manage: 执行账号是否有 DBA 权限

        作者: user-lwl
        时间: 2026-11-25 00:20
        """
        self._can_manage_user = bool(can_manage)
        self.update_recreate_row_visibility()

    def update_recreate_row_visibility(self):
        """按"当前是否数据泵还原 + 执行账号有 DBA 权限"显示重建用户选项

        作者: user-lwl
        时间: 2026-11-25 00:20
        """
        if not hasattr(self, 'recreate_row'):
            return
        is_dump = self.method_combo.currentData() == 'dump'
        visible = bool(is_dump and self._can_manage_user and self.is_oracle)
        self.recreate_row.setVisible(visible)
        if not visible and self.recreate_check.isChecked():
            # 隐藏时不能保留勾选, 否则会执行用户看不到的危险操作
            self.recreate_check.setChecked(False)

    def browse_file(self):
        """选择备份文件"""
        method = self.method_combo.currentData()
        if method == "native":
            # .bak 在数据库服务器上, 本地文件对话框选不到, 只能手填服务器路径
            warning(self, "路径说明",
                    "SQL Server 原生备份的 .bak 位于数据库服务器端，本地文件对话框无法选择。\n"
                    "请直接在上方输入服务器上的完整路径，例如 D:\\Backup\\库名.bak。")
            return
        if method == "dump":
            filter_text = "Oracle Dump (*.dmp)"
        elif method == "native":
            filter_text = "SQL Server 备份 (*.bak)"
        else:
            filter_text = "SQL 脚本 (*.sql)"
        dialog_title = "选择 SQL 文件" if method == "sql" and self.is_run_sql else "选择备份文件"
        file_path, _ = QFileDialog.getOpenFileName(
            self, dialog_title, str(Path.home() / "Desktop"), filter_text)
        if file_path:
            self.file_edit.setText(file_path)
            # SQL 脚本可预先统计语句数, 提升进度展示效果
            if method == "sql":
                try:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        self._statement_count = len(split_sql_statements(f.read()))
                    self.hint_label.setText(
                        f"提示: 脚本共 {self._statement_count} 条语句，将按顺序执行。")
                except Exception:
                    self._statement_count = 0

    def start_restore(self):
        """校验参数后开始还原"""
        if self._running:
            return

        method = self.method_combo.currentData()
        is_dump = method == "dump"
        is_native = method == "native"

        file_path = self.file_edit.text().strip()
        # .bak 是数据库服务器端路径, 本机可能根本访问不到, 不做本地存在性校验;
        # 脚本与 dump 是本地文件（远程库的 dump 也要先在本机选中再上传）
        needs_local_file = not is_native
        if not file_path or (needs_local_file and not os.path.exists(file_path)):
            if is_native:
                warning(self, "无法还原",
                        "请填写 SQL Server 服务器端的 .bak 文件路径, 例如 D:\\Backup\\库名.bak")
            else:
                warning(self, "无法执行" if self.is_run_sql else "无法还原",
                        "请选择有效的 SQL 文件" if self.is_run_sql else "请选择有效的备份文件")
            return
        target_schema = ''
        mode = 'overwrite'
        tables = None

        if not is_dump:
            target_schema = self.target_combo.currentText().strip()
            if not target_schema:
                warning(self, "无法执行" if self.is_run_sql else "无法还原",
                        "请选择或输入要执行脚本的库" if self.is_run_sql
                        else "请选择或输入要还原到的目标库")
                return

            if is_native:
                if not file_path.lower().endswith('.bak'):
                    warning(self, "无法还原", "请选择 .bak 备份文件")
                    return
                if not confirm(self, "确认还原",
                               f"将用 .bak 整体覆盖数据库『{target_schema}』\n"
                               f"该库原有数据会被替换, 且无法恢复。\n\n确定继续吗？"):
                    return
            elif self.is_run_sql:
                # 单纯执行: 按脚本原样跑, 不需要还原模式与表筛选
                if not confirm(self, "确认执行",
                               f"将在『{target_schema}』执行脚本\n"
                               f"{os.path.basename(file_path)}\n\n确定继续吗？"):
                    return
            else:
                mode = self.mode_combo.currentData() or 'overwrite'
                tables = self.selected_tables()
                if tables is not None and not tables:
                    warning(self, "无法还原", "请至少勾选一张要还原的表")
                    return

                table_text = f"表: {len(tables)} 张" if tables else "表: 全部"
                mode_text = "覆盖(先删后建)" if mode == 'overwrite' else "追加(保留已有表)"
                if not confirm(self, "确认还原",
                               f"将把备份还原到『{target_schema}』\n"
                               f"模式: {mode_text}   {table_text}\n\n确定继续吗？"):
                    return

        if is_dump:
            if not self.exec_user_edit.text().strip() or not self.exec_pwd_edit.text():
                warning(self, "无法还原", "请填写执行数据泵导入的数据库用户和密码")
                return
            # 经典 exp 文件只能用 imp 导入, 数据泵文件用 impdp, 这里先判断格式
            dump_kind = detect_dump_kind(file_path)
            # 本机没有对应工具时提前拦下, 避免 impdp 读到 exp 文件才失败
            tool_name, tool_ok, tool_msg = oracle_tools.restore_tool_for(dump_kind)
            if not tool_ok:
                warning(self, "缺少工具", tool_msg)
                return
            self.append_log(
                f"备份格式: {'经典 exp（用 imp 导入）' if dump_kind == 'exp' else '数据泵 expdp（用 impdp 导入）'}"
                f"  |  工具: {tool_name} {oracle_tools.tool_version(tool_name)}", "info")

            # 远程库 + 数据泵文件: impdp 只能读服务器端文件, 需要 SSH 把本地 dump 上传;
            # 经典 exp 文件由 imp 直接读本地路径, 不需要上传
            if dump_kind != 'exp' and not is_local_host((self.conn_info or {}).get('host')):
                if ensure_ssh_settings(self, self.conn_info, ConfigManager()) is None:
                    warning(self, "需要 SSH 传输",
                            "数据库不在本机时, 数据泵 dump 需要先通过 SSH/SFTP 上传到服务器, "
                            "未配置 SSH 账号, 还原未开始。\n"
                            "提示: 用经典 exp 生成的 dmp 可直接在本机用 imp 导入, 不需要 SSH。")
                    return
            dmp_user = self.dmp_user_edit.text().strip()
            if dump_kind == 'exp' and not dmp_user:
                warning(self, "无法还原",
                        "该文件是经典 exp 导出的备份, 必须填写『DMP 用户』"
                        "（即备份时的原用户名）才能导入")
                return

            target_user = self.target_combo.currentText().strip() or "dump 中的原用户"
            tool_text = "imp（经典 exp 备份）" if dump_kind == 'exp' else "impdp（数据泵备份）"
            confirm_text = (f"将用 {tool_text} 导入 dump 文件『{os.path.basename(file_path)}』\n"
                            f"导入到: {target_user}\n")
            if dump_kind == 'exp':
                confirm_text += ("说明: 经典 imp 不会重建已存在的表, 数据会追加导入;\n"
                                 "建议勾选下面的『还原前重建目标用户』保证导入干净。\n")
            if self.version_check.isChecked() and dump_kind == 'exp':
                confirm_text += ("已勾选『修改版本号』: 源文件不会被改动, 会先把 exp 文件头\n"
                                 "版本改为目标库版本 "
                                 f"{self.target_version_edit.text().strip()} 生成临时副本\n"
                                 "（放在程序 log 文件夹下）, 用副本导入后自动删除。\n")
            if self.recreate_row.isVisible() and self.recreate_check.isChecked():
                confirm_text += "重建后的目标用户密码与执行用户密码相同。\n"
            if self.recreate_check.isChecked():
                # 删用户不可恢复, 确认框里单独强调
                confirm_text += (f"\n注意: 将先删除目标用户『{target_user}』及其所有对象"
                                 f"（DROP USER ... CASCADE）后重建, 该操作无法恢复!\n")
            confirm_text += "该操作会修改目标用户下的对象, 且无法撤销。\n\n确定继续吗？"
            if not confirm(self, "确认还原", confirm_text):
                return
            self._dump_kind = dump_kind

        self._running = True
        self._cancel_event.clear()
        self.start_btn.setEnabled(False)
        self.buttons['取消执行'].setEnabled(True)
        self.status_label.setText("执行进行中..." if self.is_run_sql else "还原进行中...")
        self.progress_bar.setRange(0, 0)
        self.log_text.clear()

        if is_dump:
            self.run_dump_restore(file_path)
        elif is_native:
            self.append_log(f"目标库: {target_schema}", "info")
            self.append_log("还原方式: SQL Server 原生备份 (.bak)", "info")
            self.run_native_restore(file_path, target_schema)
        else:
            self.append_log(f"目标库: {target_schema}", "info")
            if self.is_run_sql:
                # 单纯运行脚本: 按脚本原样执行, 不存在"覆盖/追加"的还原模式
                self.append_log(f"执行脚本: {os.path.basename(file_path)}", "info")
            else:
                self.append_log(f"还原模式: {'覆盖' if mode == 'overwrite' else '追加'}"
                                f"{'' if tables is None else f', 表 {len(tables)} 张'}", "info")
            self.run_sql_restore(file_path, target_schema, mode, tables)

    def run_native_restore(self, file_path, target_schema):
        """用 .bak 还原 SQL Server 数据库（后台线程）

        参数:
            file_path: .bak 路径（服务器端）
            target_schema: 目标数据库名
        """
        def _work(progress_cb, message_cb):
            return restore_sqlserver_native(
                self.client, target_schema, file_path,
                progress_cb=lambda cur, total, text: progress_cb(cur, total, text))

        def _progress(current, total, text):
            if total > 0:
                self.progress_bar.setRange(0, total)
                self.progress_bar.setValue(current)
            self.status_hint.setText(f"{text} {current}/{total}")

        def _done(result, error):
            self.finish_restore()
            if error:
                self.append_log(error, "error")
                show_error(self, "还原失败", error)
                return
            ok, msg = result
            self.append_log(msg, "success" if ok else "error")
            if ok:
                self.native_restored = target_schema
                self.status_label.setText("还原完成")
                success(self, "还原完成", msg)
            else:
                self.status_label.setText("还原失败")
                show_error(self, "还原失败", msg)

        self.runner.run(_work, on_done=_done, on_progress=_progress, name="native-restore")

    def run_sql_restore(self, file_path, target_schema=None, mode='overwrite', tables=None):
        """执行 SQL 脚本还原（后台线程）

        参数:
            file_path: 脚本路径
            target_schema: 目标库/Schema（None 表示按脚本原样执行）
            mode: overwrite/append
            tables: 只还原这些表（None 表示全部）
        """
        def _work(progress_cb, message_cb):
            return restore_from_script(
                self.client, file_path,
                progress_cb=lambda cur, total, text: progress_cb(cur, total, text),
                should_cancel=self._cancel_event.is_set,
                target_schema=target_schema,
                mode=mode,
                tables=tables)

        def _progress(current, total, text):
            if total > 0:
                self.progress_bar.setRange(0, total)
                self.progress_bar.setValue(current)
            self.status_hint.setText(f"{text} {current}/{total}")

        def _done(result, error):
            self.finish_restore()
            done_text = "执行完成" if self.is_run_sql else "还原完成"
            fail_text = "执行失败" if self.is_run_sql else "还原失败"
            if error:
                self.append_log(error, "error")
                show_error(self, fail_text, error)
                return
            ok, msg = result
            self.append_log(msg, "success" if ok else "error")
            if ok:
                self.status_label.setText(done_text)
                success(self, done_text, msg)
            else:
                self.status_label.setText(fail_text)
                show_error(self, fail_text, msg)

        self.runner.run(_work, on_done=_done, on_progress=_progress, name="sql-restore")

    def dump_restore_args(self):
        """收集数据泵还原参数

        返回:
            dict: 含 action/tables/remap_schema/recreate_user/conn_info;
                  参数不合法时返回 None（已提示用户）
        """
        # 数据泵统一使用 Oracle 自带的 DATA_PUMP_DIR, 不再让用户选目录对象
        # 执行 impdp 的账号: 默认取连接信息, 允许改成 system 等有权限的用户
        exec_user = self.exec_user_edit.text().strip()
        exec_pwd = self.exec_pwd_edit.text()
        if not exec_user or not exec_pwd:
            warning(self, "参数不完整", "请填写执行数据泵导入的数据库用户和密码")
            return None

        # 导入模式决定重复表动作; 只有"导入指定表"才由用户单独选择
        mode = self.import_mode_combo.currentData() or 'replace'
        if mode == 'replace':
            action = "REPLACE"
        elif mode == 'append':
            action = "APPEND"
        else:
            action = self.action_combo.currentData() or "REPLACE"

        tables = None
        if mode == 'tables':
            tables = [line.strip() for line in self.dmp_tables_edit.toPlainText().splitlines()
                      if line.strip()]
            if not tables:
                warning(self, "参数不完整", "导入模式为「导入指定表」时请填写至少一个表名")
                return None

        # dump 中的原用户 != 目标用户时做 schema 重映射
        dmp_user = self.dmp_user_edit.text().strip()
        target_user = self.target_combo.currentText().strip()
        remap_schema = None
        if dmp_user and target_user and dmp_user.upper() != target_user.upper():
            remap_schema = f"{dmp_user}:{target_user}"

        # 还原前删除并重建目标用户: 必须先确定目标用户, 否则不知道删谁
        # 该选项只在执行账号具备 DBA 权限时显示, 隐藏状态下的勾选一律忽略
        # 重建后的密码直接沿用执行用户的密码, 不再单独输入
        recreate_user = None
        if self.recreate_check.isChecked() and self.recreate_row.isVisible():
            if not target_user:
                warning(self, "参数不完整",
                        "勾选「删除并重建目标用户」时必须填写目标用户")
                return None
            if target_user.upper() == exec_user.upper():
                warning(self, "参数不完整",
                        "目标用户与执行导入的用户不能相同, 否则删除用户会失败")
                return None
            recreate_user = {'username': target_user, 'password': exec_pwd}

        # 修改版本号: 勾选后必须提供目标库版本, dmp 版本仅用于展示与校验;
        # 数据泵 expdp 文件不支持改头, 界面上勾选框已禁用, 这里兜底拦下
        fix_version = ''
        if self.version_check.isChecked():
            if self._dump_kind == 'dp' or (
                    file_kind := detect_dump_kind(self.file_edit.text().strip())) == 'dp':
                warning(self, "不支持该操作",
                        "数据泵 expdp 文件不支持修改文件头版本号（会损坏文件）。\n"
                        "跨版本导入请在源库导出时加 VERSION=目标版本 参数。")
                return None
            fix_version = self.target_version_edit.text().strip()
            if not fix_version:
                warning(self, "参数不完整",
                        "勾选「修改版本号」时必须填写目标库版本号, "
                        "如 11.2.0.4")
                return None
            dmp_version = self.dmp_version_edit.text().strip()
            if dmp_version:
                self.append_log(f"文件版本: {dmp_version}  ->  目标库版本: {fix_version}", "info")

        conn_info = dict(self.conn_info)
        conn_info['username'] = exec_user
        conn_info['password'] = exec_pwd

        return {
            'action': action,
            'tables': tables,
            'remap_schema': remap_schema,
            'recreate_user': recreate_user,
            'dmp_user': dmp_user,
            'target_user': target_user,
            # 目标用户不存在时自动创建, 密码同样沿用执行用户密码
            'new_pwd': exec_pwd,
            # 目标库版本号（勾选"修改版本号"时非空）
            'fix_version': fix_version,
            'conn_info': conn_info,
        }

    def run_dump_restore(self, file_path):
        """执行 Oracle dump 还原（后台线程, 支持取消）

        按文件格式自动选择工具:
            经典 exp 导出文件 -> imp（客户端直接读本地文件, 不需要目录对象）
            数据泵 expdp 文件 -> impdp（自动建临时目录对象指向 dump 所在目录）
        导入过程中的原始输出经 DumpLogFilter 转成"导入表 xxx 行"的中文摘要。

        参数:
            file_path: 本地 dump 文件路径

        作者: user-lwl
        时间: 2026-11-24 23:55
        """
        args = self.dump_restore_args()
        if args is None:
            self.finish_restore()
            return

        action = args['action']
        tables = args['tables']
        remap_schema = args['remap_schema']
        recreate_user = args['recreate_user']
        dmp_user = args['dmp_user']
        target_user = args['target_user']
        new_pwd = args['new_pwd']
        fix_version = args['fix_version']
        conn_info = args['conn_info']
        dump_kind = self._dump_kind
        # 本机/远程决定 dump 怎么交给 impdp: 本机建目录对象, 远程先 SFTP 上传
        local_host = is_local_host(conn_info.get('host'))
        remote_ssh = None if local_host else ssh_settings(conn_info)

        self.status_hint.setText("准备 dump 文件")
        self.append_log(f"dump 文件: {file_path}", "info")
        self.append_log("备份格式: 经典 exp（用 imp 导入）" if dump_kind == 'exp'
                        else "备份格式: 数据泵 expdp（用 impdp 导入）", "info")
        if remap_schema:
            self.append_log(f"用户映射: {remap_schema}", "info")
        if tables:
            self.append_log(f"指定表: {len(tables)} 张", "info")
        if recreate_user:
            self.append_log(f"还原前重建用户: {recreate_user['username'].upper()}", "info")
        if fix_version and dump_kind != 'exp':
            # 双保险: 界面上 expdp 时勾选框已禁用, 正常流程不会到这里
            self.append_log(
                f"提示: 数据泵 expdp 文件不支持修改文件头版本号（会损坏文件）。\n"
                f"若导入报 ORA-39142 版本不兼容, 请在源库导出时加 VERSION={fix_version} 参数。",
                "info")

        def _work(progress_cb, message_cb):
            log_filter = DumpLogFilter()

            def _emit(text):
                # imp/impdp 的输出在后台线程触发, 经过滤器分类后排队回主线程
                for level, display in log_filter.feed(text):
                    message_cb(display, level)

            def _cancelled():
                """还原是否已被用户取消（各步骤间检查, 随时可中止）"""
                return self._cancel_event.is_set()

            # 勾选了"修改版本号"且是经典 exp 文件: 先生成改过版本头的临时副本,
            # 用副本导入, 原文件保持不动; 导入结束后删除副本
            import_file = file_path
            version_copy = ''
            if _cancelled():
                return False, '还原已取消'
            if fix_version and dump_kind == 'exp':
                version_copy, err = fix_dump_exp_version(
                    file_path, fix_version,
                    log=lambda text: message_cb(text, "info"))
                if err:
                    return False, f"修改文件头版本号失败: {err}"
                import_file = version_copy

            if _cancelled():
                return False, '还原已取消'

            # 用执行账号单独建一条连接: 建目录对象、重建用户都需要 DBA 权限,
            # 而界面上的连接用户可能只是普通业务账号
            dba_client = create_client(conn_info)
            ok, msg = dba_client.connect()
            if not ok:
                return False, f"连接数据库(执行导入)失败: {msg}"
            try:
                # 1) 需要时先删除并重建目标用户
                if recreate_user:
                    if _cancelled():
                        return False, '还原已取消'
                    message_cb(f"开始重建目标用户 {recreate_user['username'].upper()} ...", "info")
                    ok, msg = recreate_schema_user(
                        dba_client, recreate_user['username'], recreate_user['password'],
                        log=lambda text: message_cb(text, "info"))
                    if not ok:
                        return False, msg
                elif target_user and not user_exists(dba_client, target_user):
                    if _cancelled():
                        return False, '还原已取消'
                    # 目标用户不存在时 imp/impdp 会报 ORA-01918, 有权限就按执行用户密码自动建
                    message_cb(f"目标用户 {target_user} 不存在, 自动创建 ...", "info")
                    ok, msg = create_schema_user(dba_client, target_user, new_pwd,
                                                 log=lambda text: message_cb(text, "info"))
                    if not ok:
                        return False, msg

                if _cancelled():
                    return False, '还原已取消'

                self.dump_runner.set_output_callback(_emit)
                self.dump_runner.set_error_callback(_emit)

                # 2) 经典 exp: imp 直接读本地文件, 完全没有目录对象的事
                if dump_kind == 'exp':
                    message_cb(f"开始导入: {os.path.basename(import_file)}", "info")
                    exit_ok = self.dump_runner.import_exp(
                        conn_info, import_file, dmp_user or None,
                        target_user or None, tables)
                    ok = log_filter.is_success(exit_ok)
                    return ok, log_filter.summary_text('import', ok)

                # 3) 数据泵: 本机直接用 dump 所在目录建临时目录对象;
                #    远程库本机路径对服务器不可见, 先通过 SFTP 上传到 DATA_PUMP_DIR
                if _cancelled():
                    return False, '还原已取消'
                token = {}
                remote_path = ''
                if local_host:
                    directory, dump_name, token, err = stage_for_import(
                        dba_client, file_path, log=lambda text: message_cb(text, "info"),
                        allow_temp=True)
                else:
                    message_cb('远程库: 开始通过 SFTP 上传 dump 到服务器...', "info")
                    directory, dump_name, remote_path, err = upload_for_remote_import(
                        dba_client, file_path, remote_ssh,
                        log=lambda text: message_cb(text, "info"))
                if err:
                    release_stage(dba_client, token)
                    return False, err
                if token.get('warn'):
                    message_cb(token['warn'], "info")

                message_cb(f"开始导入: dumpfile={dump_name}", "info")
                try:
                    exit_ok = self.dump_runner.restore(conn_info, file_path, tables, directory,
                                                       action, remap_schema, dump_name)
                finally:
                    # 删掉临时目录对象与临时副本, 不污染数据库和磁盘
                    release_stage(dba_client, token)
                    if remote_path:
                        remove_remote_file(remote_ssh, remote_path,
                                           log=lambda text: message_cb(text, "info"))
                ok = log_filter.is_success(exit_ok)
                return ok, log_filter.summary_text('import', ok)
            finally:
                try:
                    dba_client.close()
                except Exception:
                    pass
                # 删除改版本号的临时副本（原文件不受影响）
                if version_copy and version_copy != file_path:
                    try:
                        os.remove(version_copy)
                        message_cb(f"已清理临时文件: {os.path.basename(version_copy)}", "info")
                    except OSError:
                        pass

        def _done(result, error):
            self.finish_restore()
            if error:
                self.append_log(error, "error")
                show_error(self, "还原失败", error)
                return
            ok, msg = result
            self.append_log(msg, "success" if ok else "error")
            self.status_label.setText("还原完成" if ok else "还原失败")
            if ok:
                success(self, "还原完成", msg)
            else:
                show_error(self, "还原失败", msg)

        self.runner.run(_work, on_done=_done, on_message=self.append_log, name="dump-restore")

    def cancel_restore(self):
        """取消正在执行的还原

        SQL 脚本还原通过标志位中止; 数据泵还原通过终止 impdp 进程中止。
        取消请求发出后按钮保持可用, 直到任务真正结束（finish_restore）才置灰,
        避免请求未生效时按钮被锁死、取消"无反应"。
        """
        if not self._running:
            return

        self._cancel_event.set()

        if self.dump_runner.is_running():
            self.dump_runner.cancel()
            self.append_log("已请求终止 impdp 命令, 等待进程退出...", "error")
        else:
            self.append_log("已请求取消还原, 当前步骤结束后即停止...", "error")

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

    def finish_restore(self):
        """恢复执行状态"""
        self._running = False
        self._cancel_event.clear()
        self.start_btn.setEnabled(True)
        self.buttons['取消执行'].setEnabled(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)

    def append_log(self, text, level="info"):
        """向执行日志追加文本（带颜色, 一条一行）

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
