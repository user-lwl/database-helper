# -*- coding: utf-8 -*-
"""
新建查询标签页（SQL 编辑与结果展示）
提供 SQL 编辑、执行全部/执行选中、结果展示, 以及显式的事务提交与回滚:
UPDATE / DELETE / INSERT 不会自动提交, 由用户决定提交还是回滚。
作者: user-lwl
时间: 2026-11-23 12:05
"""

import datetime

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QBrush, QColor, QFont, QStandardItem, QStandardItemModel
from PyQt5.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView,
                             QLabel, QMessageBox, QPlainTextEdit, QPushButton,
                             QShortcut, QSplitter, QStackedWidget, QTableView,
                             QVBoxLayout, QWidget)

from core.db_client import create_client
from core.query_edit import (build_locked_query, build_update_statement, coerce_value,
                             execute_update, extract_keys, parse_single_table)
from core.task_runner import TaskRunner
from ui.msgbox import error as show_error
from ui.msgbox import success, warning
from ui.sql_editor import SqlEditor

# 单次查询最多加载的行数, 避免大表把内存撑爆
MAX_RESULT_ROWS = 5000


def split_sql(text):
    """按分号拆分 SQL 语句（忽略字符串、注释中的分号）

    参数:
        text: 原始 SQL 文本

    返回:
        list: 语句列表（已去掉首尾空白与空语句）
    """
    statements = []
    buffer = []
    quote = None
    index = 0
    length = len(text)

    while index < length:
        char = text[index]
        next_char = text[index + 1] if index + 1 < length else ''

        if quote:
            buffer.append(char)
            if char == quote:
                # SQL 中用两个相同引号表示转义
                if next_char == quote:
                    buffer.append(next_char)
                    index += 2
                    continue
                quote = None
            index += 1
            continue

        if char == '-' and next_char == '-':
            while index < length and text[index] != '\n':
                index += 1
            buffer.append('\n')
            continue

        if char == '/' and next_char == '*':
            index += 2
            while index + 1 < length and not (text[index] == '*' and text[index + 1] == '/'):
                index += 1
            index += 2
            continue

        if char in ("'", '"', '`'):
            quote = char
            buffer.append(char)
            index += 1
            continue

        if char == ';':
            statement = ''.join(buffer).strip()
            if statement:
                statements.append(statement)
            buffer = []
            index += 1
            continue

        buffer.append(char)
        index += 1

    statement = ''.join(buffer).strip()
    if statement:
        statements.append(statement)
    return statements


class QueryTab(QWidget):
    """SQL 查询标签页

    参数:
        conn_id: 连接 ID
        conn_info: 连接配置（用于新建独立连接, 事务与表浏览互不影响）
        default_schema: 默认库/Schema
        title: 连接显示名
        parent: 父窗口
    """

    def __init__(self, conn_id, conn_info, default_schema='', title='', parent=None):
        super().__init__(parent)
        self.conn_id = conn_id
        self.conn_info = conn_info or {}
        self.default_schema = default_schema or ''
        self.conn_title = title or ''
        self.db_type = str(self.conn_info.get('db_type') or '').lower()

        self.client = None
        self.runner = TaskRunner(self)
        self.dirty = False
        self._dirty_count = 0
        self._running = False

        # 结果集编辑状态: 默认只读, 点「修改数据」锁定行后才可改
        self._last_sql = ''            # 当前结果对应的查询语句
        self._edit_plan = None         # 锁定查询计划（含定位列与表名）
        self._edit_mode = False        # 是否已解锁编辑（行已加锁）
        self._row_keys = []            # 每行的定位值（ROWID 或主键）
        self._pending_edits = {}       # {(行号, 列号): (列名, 新值, 原值)}
        self._row_snapshot = []        # 每行原始值, 表无主键时用于整行定位
        self._result_columns = []      # 结果集列名
        self._suppress_edits = False   # 填充表格期间抑制 itemChanged

        self._build_ui()
        self._init_connection()

    # ================= 界面 =================
    def _build_ui(self):
        """初始化界面"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        bar = QWidget()
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(0, 0, 0, 0)
        bar_layout.setSpacing(6)

        self.conn_label = QLabel(self.conn_title or self.conn_id)
        self.conn_label.setStyleSheet("color: #4b5563; font-weight: bold;")
        bar_layout.addWidget(self.conn_label)

        bar_layout.addWidget(QLabel("库:"))
        self.schema_combo = QComboBox()
        self.schema_combo.setMinimumWidth(160)
        if self.default_schema:
            self.schema_combo.addItem(self.default_schema)
        self.schema_combo.activated.connect(self._on_schema_changed)
        bar_layout.addWidget(self.schema_combo)

        self.run_btn = QPushButton("执行 (F5)")
        self.run_btn.setObjectName("primaryBtn")
        self.run_btn.clicked.connect(lambda: self.run_sql(False))
        bar_layout.addWidget(self.run_btn)

        self.run_selection_btn = QPushButton("执行选中 (F6)")
        self.run_selection_btn.setToolTip("只执行编辑器中选中的 SQL（快捷键 F6）")
        self.run_selection_btn.clicked.connect(lambda: self.run_sql(True))
        bar_layout.addWidget(self.run_selection_btn)

        self.commit_btn = QPushButton("提交")
        self.commit_btn.setObjectName("commitBtn")
        self.commit_btn.setToolTip("提交当前事务（有未提交修改时按钮变为绿色高亮）")
        self.commit_btn.clicked.connect(self.commit_transaction)
        self.commit_btn.setEnabled(False)
        bar_layout.addWidget(self.commit_btn)

        self.rollback_btn = QPushButton("回滚")
        self.rollback_btn.setObjectName("rollbackBtn")
        self.rollback_btn.setToolTip("回滚当前事务并丢弃未提交的修改（有未提交修改时按钮变为红色高亮）")
        self.rollback_btn.clicked.connect(self.rollback_transaction)
        self.rollback_btn.setEnabled(False)
        bar_layout.addWidget(self.rollback_btn)

        # 锁定行交互: 默认结果只读, 点这里解锁并锁定行
        self.edit_btn = QPushButton("修改数据")
        self.edit_btn.setToolTip("锁住当前单表查询的结果行, 解锁后可直接修改单元格;\n"
                                 "提交或退出修改时释放行锁。多表/聚合查询不支持。")
        self.edit_btn.clicked.connect(self.toggle_edit_mode)
        self.edit_btn.setEnabled(False)
        bar_layout.addWidget(self.edit_btn)

        bar_layout.addStretch(1)

        self.state_label = QLabel("事务: 无未提交修改")
        self.state_label.setStyleSheet("color: #6b7280;")
        bar_layout.addWidget(self.state_label)

        layout.addWidget(bar)

        splitter = QSplitter(Qt.Vertical)

        self.editor = SqlEditor()
        self.editor.setObjectName("sqlEditor")
        self.editor.setPlaceholderText(
            "在此输入 SQL, F5 执行全部, F6 或 Ctrl+Enter 执行选中;\n"
            "输入字母会弹出关键字与表名提示, 上下键选择、回车插入。\n"
            "结果默认只读: 单表查询可点「修改数据」锁定行后直接改单元格;\n"
            "UPDATE / DELETE / INSERT 执行后不会自动提交, 请使用「提交」或「回滚」。")

        # 快捷键: F5 执行全部, F6 / Ctrl+Enter 执行选中
        QShortcut("F5", self, activated=lambda: self.run_sql(False))
        QShortcut("F6", self, activated=lambda: self.run_sql(True))
        QShortcut("Ctrl+Return", self, activated=lambda: self.run_sql(True))
        QShortcut("Ctrl+Enter", self, activated=lambda: self.run_sql(True))

        splitter.addWidget(self.editor)

        # 结果区: 不再拆成「结果 / 消息」两个页签
        # 执行成功且有结果集 -> 直接显示数据; 失败或无结果集 -> 同一区域显示消息,
        # 状态标签给出结论, 免得用户来回切换页签才知道 SQL 到底执行成功没有
        result_panel = QWidget()
        result_layout = QVBoxLayout(result_panel)
        result_layout.setContentsMargins(0, 0, 0, 0)
        result_layout.setSpacing(4)

        self.result_status = QLabel("尚未执行 SQL")
        self.result_status.setStyleSheet("color: #6b7280; padding-left: 4px;")
        result_layout.addWidget(self.result_status)

        self.result_stack = QStackedWidget()

        self.result_model = QStandardItemModel(self)
        self.result_view = QTableView()
        self.result_view.setModel(self.result_model)
        self.result_view.setAlternatingRowColors(True)
        self.result_view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.result_view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.result_view.verticalHeader().setVisible(False)
        # 默认只读: 必须点「修改数据」锁定行之后才允许改, 避免改了不生效
        self.result_view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.result_model.itemChanged.connect(self._on_item_changed)
        self.result_stack.addWidget(self.result_view)

        self.message_view = QPlainTextEdit()
        self.message_view.setReadOnly(True)
        self.message_view.setProperty("logArea", True)
        self.result_stack.addWidget(self.message_view)

        # 默认显示消息页: 未执行时给出操作提示, 不占空白表格
        self.message_view.setPlainText("在此输入 SQL, 按 F5 执行；执行结果与报错都会显示在这个区域。")
        self.result_stack.setCurrentWidget(self.message_view)

        result_layout.addWidget(self.result_stack, 1)

        splitter.addWidget(result_panel)
        splitter.setSizes([260, 380])
        layout.addWidget(splitter, 1)

    # ================= 连接 =================
    def _init_connection(self):
        """建立查询专用的独立连接（事务与表浏览互不影响）"""
        try:
            self.client = create_client(self.conn_info)
        except Exception as e:
            self._log_message(f"创建连接失败: {e}")
            return

        ok, message = self.client.connect()
        if not ok:
            self._log_message(message)
            self.client = None
            return

        self._log_message(f"已建立查询连接: {message}")
        self._load_schemas()

    def _load_schemas(self):
        """加载库列表并选中默认库"""
        if self.client is None:
            return
        try:
            schemas = self.client.list_schemas() or []
        except Exception:
            schemas = []

        self.schema_combo.blockSignals(True)
        current = self.schema_combo.currentText() or self.default_schema
        self.schema_combo.clear()
        for name in schemas:
            self.schema_combo.addItem(name)

        target = current if current in schemas else (schemas[0] if schemas else '')
        if target:
            index = self.schema_combo.findText(target)
            if index >= 0:
                self.schema_combo.setCurrentIndex(index)
        self.schema_combo.blockSignals(False)

        # 新建的查询连接仍停留在登录用户的默认库/Schema,
        # 必须显式切换一次; 否则界面上写着某个库, 实际执行
        # select * from 表名 时却找不到对象（Oracle 报 ORA-00942）
        if target:
            self._switch_schema(target)

    def _on_schema_changed(self, _index):
        """切换当前库/Schema"""
        schema = self.schema_combo.currentText().strip()
        if not schema or self.client is None:
            return
        if self.dirty:
            self.schema_combo.blockSignals(True)
            self._load_schemas()
            self.schema_combo.blockSignals(False)
            warning(self, "存在未提交事务", "请先提交或回滚当前事务, 再切换库。")
            return
        # 切库会丢弃当前结果, 先退出编辑释放行锁
        if self._edit_mode:
            self._exit_edit_mode(reload_result=False)
        self._switch_schema(schema)

    def _switch_schema(self, schema):
        """执行切换库的语句

        参数:
            schema: 目标库/Schema
        """
        if not schema or self.client is None:
            return
        if self.db_type == 'oracle':
            sql = f"ALTER SESSION SET CURRENT_SCHEMA = {self.client.quote(schema)}"
        elif self.db_type == 'sqlserver':
            sql = f"USE {self.client.quote(schema)}"
        else:
            sql = f"USE {self.client.quote(schema)}"
        ok, payload = self.client.execute_sql(sql)
        if not ok:
            self._log_message(f"切换库 {schema} 失败: {payload}")
            return

        # 切换后刷新补全用的表名, 输入表名前缀即可提示
        self._load_tables_for_completion(schema)

    def _load_tables_for_completion(self, schema):
        """后台加载当前库的表名, 供编辑器自动补全

        参数:
            schema: 库名/Schema
        """
        if not schema or self.client is None:
            return

        def _work(progress_cb, message_cb):
            return self.client.list_tables(schema)

        def _done(result, error):
            if error or not result:
                return
            self.editor.set_tables(result)

        self.runner.run(_work, on_done=_done, name="query-completion-tables")

    # ================= 执行 =================
    def run_sql(self, only_selection=False):
        """执行 SQL（全部或选中部分）

        参数:
            only_selection: True 时只执行选中文本
        """
        if self._running:
            return
        if self.client is None:
            warning(self, "未连接", "查询连接尚未建立, 请关闭标签后重试。")
            return

        # 重新执行前先退出编辑模式, 释放上一次 FOR UPDATE 持有的行锁
        if self._edit_mode:
            if self.dirty:
                warning(self, "存在未提交修改", "请先提交或回滚当前修改, 再执行新的 SQL。")
                return
            self._exit_edit_mode(reload_result=False)

        if only_selection:
            text = self.editor.textCursor().selection().toPlainText()
            if not text.strip():
                warning(self, "未选中内容", "请先在编辑器中选中要执行的 SQL。")
                return
        else:
            text = self.editor.toPlainText()

        statements = split_sql(text)
        if not statements:
            warning(self, "SQL 为空", "请输入要执行的 SQL 语句。")
            return

        self._set_running(True)
        # 立即给出"正在执行"反馈: 大表查询时结果区不会长时间空白无响应
        self._set_status(f"正在执行 {len(statements)} 条语句...", "#2563eb")
        self.result_stack.setCurrentWidget(self.message_view)
        self.message_view.setPlainText("")
        self._log_message(f"开始执行 {len(statements)} 条语句")

        def _work(progress_cb, message_cb):
            results = []
            for index, statement in enumerate(statements, 1):
                started = datetime.datetime.now()
                ok, payload = self.client.execute_sql(statement)
                elapsed = (datetime.datetime.now() - started).total_seconds()
                results.append({
                    'index': index,
                    'sql': statement,
                    'ok': ok,
                    'payload': payload,
                    'elapsed': elapsed,
                })
                if not ok:
                    break
            return results

        def _done(results, err):
            self._set_running(False)
            if err:
                show_error(self, "执行失败", str(err))
                return
            self._render_results(results)

        self.runner.run(_work, on_done=_done, name='query-run')

    def _render_results(self, results):
        """渲染执行结果

        结论统一输出到结果区: 有结果集就直接显示数据表格, 失败或无结果集则在
        同一区域显示消息文本, 用户无需在"结果/消息"两个页签之间来回切换。

        参数:
            results: [{'index','sql','ok','payload','elapsed'}, ...]
        """
        last_select = None
        last_select_sql = ''
        dml_count = 0
        failed = False
        messages = []

        for item in results:
            payload = item['payload']
            if not item['ok']:
                failed = True
                messages.append(
                    f"[{item['index']}] 执行失败 ({item['elapsed']:.3f}s): {payload}")
                messages.append(f"SQL: {item['sql'][:300]}")
                break

            if payload['is_select']:
                last_select = payload
                last_select_sql = item['sql']
                messages.append(
                    f"[{item['index']}] 查询成功: 返回 {payload['rowcount']} 行 "
                    f"({item['elapsed']:.3f}s)")
            else:
                dml_count += 1
                messages.append(
                    f"[{item['index']}] 执行成功: 影响 {payload['rowcount']} 行 "
                    f"({item['elapsed']:.3f}s)")

        if failed:
            messages.append("执行已中断, 请检查 SQL 后重试")

        # 每次执行重写本次消息, 保证报错信息就在眼前
        self.message_view.setPlainText("")
        for line in messages:
            self._log_message(line)

        if last_select is not None:
            self._last_sql = last_select_sql
            self._fill_result(last_select)
            self._refresh_edit_ability()
            rows = last_select['rowcount']
            self._set_status(f"查询成功：返回 {rows} 行", "#16a34a")
            self.result_stack.setCurrentWidget(self.result_view)
        elif failed:
            self._reset_edit_state()
            self._set_status("执行失败", "#dc2626")
            self.result_stack.setCurrentWidget(self.message_view)
        else:
            # 没有结果集(纯 DML)时上一轮的可编辑状态必须失效
            self._reset_edit_state()
            self._set_status(f"执行成功：影响 {dml_count} 条语句", "#2563eb")
            self.result_stack.setCurrentWidget(self.message_view)

        if dml_count:
            self.dirty = True
            self._dirty_count += dml_count
            self._update_state()

    def _set_status(self, text, color):
        """更新结果区顶部的状态文字

        参数:
            text: 状态文字
            color: 文字颜色
        """
        stamp = datetime.datetime.now().strftime('%H:%M:%S')
        self.result_status.setText(f"{stamp}  {text}")
        self.result_status.setStyleSheet(
            f"color: {color}; font-weight: bold; padding-left: 4px;")

    def _fill_result(self, payload, hide_columns=None):
        """把查询结果填入结果表

        参数:
            payload: execute_sql 返回的结果字典
            hide_columns: 需要隐藏的列名（进入编辑后多出来的定位列）
        """
        columns = payload['columns']
        rows = payload['rows'][:MAX_RESULT_ROWS]

        # 填充期间模型会发 itemChanged, 全部抑制掉
        self._suppress_edits = True
        self._pending_edits.clear()
        self._result_columns = [str(name) for name in columns]
        self._row_snapshot = [list(row) for row in rows]
        self.result_model.clear()
        self.result_model.setHorizontalHeaderLabels(columns)
        for row in rows:
            items = []
            for value in row:
                text = '' if value is None else str(value)
                item = QStandardItem(text)
                # 原值留着, 提交时按原类型转换, 避免数字/日期写回类型错乱
                item.setData(value, Qt.UserRole)
                items.append(item)
            self.result_model.appendRow(items)
        self._suppress_edits = False

        hidden = {str(name).upper() for name in (hide_columns or [])}
        for index, name in enumerate(columns):
            self.result_view.setColumnHidden(index, str(name).upper() in hidden)

        if len(payload['rows']) > MAX_RESULT_ROWS:
            self._log_message(
                f"结果超过 {MAX_RESULT_ROWS} 行, 仅显示前 {MAX_RESULT_ROWS} 行")

    def _set_running(self, running):
        """切换执行中状态

        参数:
            running: 是否正在执行
        """
        self._running = running
        self.run_btn.setEnabled(not running)
        self.run_selection_btn.setEnabled(not running)
        self._update_state()

    # ================= 结果集编辑 =================
    def _reset_edit_state(self):
        """清空结果集编辑状态（无结果集时调用）"""
        self._last_sql = ''
        self._edit_plan = None
        self._edit_mode = False
        self._row_keys = []
        self.result_view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._update_state()

    def _refresh_edit_ability(self):
        """判断当前结果能否解锁编辑（只有单表查询才可以）"""
        self._edit_plan = None
        self._edit_mode = False
        self._row_keys = []
        self.result_view.setEditTriggers(QAbstractItemView.NoEditTriggers)

        plan = parse_single_table(self._last_sql)
        if plan is not None and self.client is not None:
            schema = self.schema_combo.currentText().strip()
            try:
                self._edit_plan = build_locked_query(self.client, plan, schema)
            except Exception as e:
                # 主键查询失败（权限/连接）不能让整个结果渲染崩掉, 退化为只读
                self._edit_plan = None
                self._log_message(f"判断结果集可编辑性失败: {e}")

        if self._edit_plan is not None:
            if self._edit_plan.get('use_all_columns'):
                self.edit_btn.setToolTip(
                    "该表没有主键: 点击后锁定结果行并可修改, 提交时按整行原始值匹配定位。\n"
                    "存在完全相同的重复行时可能一起被更新, 请谨慎操作。")
            else:
                self.edit_btn.setToolTip(
                    "点击后锁定当前单表查询的结果行, 之后可直接修改单元格;\n"
                    "提交或退出修改时释放行锁。")
        else:
            self.edit_btn.setToolTip(
                "当前结果不支持直接修改: 只支持单表查询（不含 join / 聚合 / 子查询）。")
        self._update_state()

    def toggle_edit_mode(self):
        """切换编辑模式: 解锁并锁行 / 退出并释放锁"""
        if self._edit_mode:
            self._exit_edit_mode(reload_result=True)
        else:
            self._enter_edit_mode()

    def _enter_edit_mode(self):
        """执行带定位列的锁定查询, 解锁单元格编辑"""
        if self._edit_plan is None or self.client is None or self._running:
            return
        if self.dirty:
            warning(self, "存在未提交修改", "请先提交或回滚当前修改, 再解锁编辑。")
            return

        locked_sql = self._edit_plan['sql']
        self._set_running(True)
        self._set_status("正在锁定结果行...", "#2563eb")

        def _work(progress_cb, message_cb):
            return self.client.execute_sql(locked_sql)

        def _done(result, error):
            self._set_running(False)
            if error:
                show_error(self, "无法进入修改", str(error))
                return
            ok, payload = result
            if not ok:
                show_error(self, "无法进入修改", f"锁定查询失败: {payload}")
                self._set_status("锁定失败", "#dc2626")
                return

            use_all = bool(self._edit_plan.get('use_all_columns'))
            keys = extract_keys(payload, self._edit_plan['key_aliases'])
            if keys is None:
                show_error(self, "无法进入修改", "结果中缺少定位列, 无法定位到具体行。")
                return

            rows = payload.get('rows', [])
            if not use_all and len(keys) != len(rows):
                show_error(self, "无法进入修改", "定位信息与结果行数不一致, 请重新查询后再试。")
                return

            self._row_keys = keys
            self._edit_mode = True
            self._fill_result(payload, hide_columns=self._edit_plan['key_aliases'])
            self.result_view.setEditTriggers(
                QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)

            if use_all:
                # 无主键: 用整行原始值定位, 重复行可能一起被更新
                self._set_status(f"表无主键, 已按整行定位并锁定 {len(rows)} 行", "#b45309")
                self._log_message(
                    f"该表没有主键, 已锁定 {len(rows)} 行; 提交时按整行原始值匹配定位, 请谨慎修改")
            else:
                self._set_status(f"已锁定 {len(rows)} 行, 双击单元格即可修改", "#b45309")
                self._log_message(f"已解锁编辑并锁定 {len(rows)} 行, 提交或退出修改后释放锁")
            self._update_state()

        self.runner.run(_work, on_done=_done, name='query-lock')

    def _exit_edit_mode(self, reload_result=True):
        """退出编辑模式并释放行锁

        参数:
            reload_result: 是否重新执行原查询刷新结果
        """
        if not self._edit_mode:
            return
        if self._pending_edits:
            warning(self, "存在未提交修改", "请先提交或回滚, 再退出修改。")
            return

        self._edit_mode = False
        self._row_keys = []
        self._clear_edit_marks()
        self.result_view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        if self.client is not None:
            # rollback 用于释放 FOR UPDATE 持有的行锁
            self.client.rollback()
        self._log_message("已退出修改模式, 行锁已释放")
        self._update_state()
        if reload_result:
            self._reload_result()

    def _reload_result(self):
        """重新执行最后一次查询, 刷新结果区"""
        sql = self._last_sql
        if not sql or self.client is None or self._running:
            return

        def _work(progress_cb, message_cb):
            return self.client.execute_sql(sql)

        def _done(result, error):
            if error:
                return
            ok, payload = result
            if not ok or not payload.get('is_select'):
                return
            self._fill_result(payload)
            self._refresh_edit_ability()
            self._set_status(f"查询成功：返回 {payload['rowcount']} 行", "#16a34a")
            self.result_stack.setCurrentWidget(self.result_view)

        self.runner.run(_work, on_done=_done, name='query-reload')

    def _on_item_changed(self, item):
        """单元格修改: 记录待提交变更并高亮

        参数:
            item: 被修改的表格项
        """
        if self._suppress_edits or not self._edit_mode:
            return

        row = item.row()
        column = item.column()
        if column < 0 or column >= len(self._result_columns):
            return

        column_name = self._result_columns[column]
        original = item.data(Qt.UserRole)
        value = coerce_value(item.text(), original)

        # setBackground 也会触发 itemChanged, 这里防重入
        self._suppress_edits = True
        try:
            if value == original:
                # 改回原值等于没改, 直接撤销这条待提交记录
                self._pending_edits.pop((row, column), None)
                item.setBackground(QBrush())
            else:
                self._pending_edits[(row, column)] = (column_name, value, original)
                item.setBackground(QColor('#fef3c7'))
        finally:
            self._suppress_edits = False

        self.dirty = bool(self._pending_edits)
        self._dirty_count = len(self._pending_edits)
        self._update_state()

    def _clear_edit_marks(self):
        """清除单元格高亮与待提交记录"""
        self._suppress_edits = True
        for (row, column) in list(self._pending_edits.keys()):
            item = self.result_model.item(row, column)
            if item is not None:
                item.setBackground(QBrush())
        self._suppress_edits = False
        self._pending_edits.clear()

    def _apply_pending_edits(self):
        """把表格改动写成 UPDATE（只执行不提交）

        返回:
            tuple: (是否成功, 提示信息)
        """
        plan = self._edit_plan
        if not plan or not self._pending_edits:
            return True, ''

        # 同一行的多个单元格合并成一条 UPDATE
        rows = {}
        for (row, _column), (column_name, value, _old) in self._pending_edits.items():
            rows.setdefault(row, {})[column_name] = value

        affected_total = 0
        for row, changes in sorted(rows.items()):
            if plan.get('use_all_columns'):
                # 无主键: 用整行原始值做 WHERE, NULL 也能正确匹配
                if row >= len(self._row_snapshot):
                    return False, f"第 {row + 1} 行缺少原始数据, 请重新查询后再改"
                sql, params = build_update_statement(
                    self.client, plan['schema'], plan['table'], [], [], changes,
                    where_columns=list(self._result_columns),
                    where_values=list(self._row_snapshot[row]),
                    schema_quoted=plan.get('schema_quoted', False),
                    table_quoted=plan.get('table_quoted', False))
            else:
                if row >= len(self._row_keys):
                    return False, f"第 {row + 1} 行缺少定位信息, 请重新查询后再改"
                sql, params = build_update_statement(
                    self.client, plan['schema'], plan['table'],
                    plan['key_columns'], self._row_keys[row], changes,
                    schema_quoted=plan.get('schema_quoted', False),
                    table_quoted=plan.get('table_quoted', False))
            ok, result = execute_update(self.client, sql, params)
            if not ok:
                return False, f"第 {row + 1} 行更新失败: {result}"
            if isinstance(result, int):
                affected_total += result
        return True, f"已执行 {len(rows)} 条 UPDATE, 影响 {affected_total} 行"

    # ================= 事务 =================
    def _state_text(self):
        """事务状态文字"""
        if self._edit_mode:
            if self._edit_plan and self._edit_plan.get('use_all_columns'):
                return f"表无主键, 已按整行锁定 {len(self._row_snapshot)} 行"
            return f"已锁定 {len(self._row_keys)} 行, 可直接修改"
        if self.dirty:
            return f"事务: {self._dirty_count} 条未提交"
        return "事务: 无未提交修改"

    def _update_state(self):
        """刷新事务状态与按钮"""
        busy = self._running
        if busy:
            self.state_label.setText("正在执行...")
        else:
            self.state_label.setText(self._state_text())

        if self.dirty or self._edit_mode:
            self.state_label.setStyleSheet("color: #b45309; font-weight: bold;")
        else:
            self.state_label.setStyleSheet("color: #6b7280;")

        self.commit_btn.setEnabled(self.dirty and not busy)
        self.rollback_btn.setEnabled(self.dirty and not busy)
        # 有未提交改动时必须先提交/回滚, 才允许切换编辑模式
        can_toggle = not busy and not self.dirty
        self.edit_btn.setEnabled(
            can_toggle and (self._edit_mode or self._edit_plan is not None))
        self.edit_btn.setText("退出修改" if self._edit_mode else "修改数据")

    def commit_transaction(self):
        """提交当前事务（含表格里改过的单元格）"""
        if self.client is None:
            return

        # 先把单元格改动落成 UPDATE, 再统一提交
        if self._pending_edits:
            ok, message = self._apply_pending_edits()
            if not ok:
                show_error(self, "提交失败", message)
                return
            self._log_message(message)

        ok, message = self.client.commit()
        if not ok:
            show_error(self, "提交失败", message)
            return

        had_edit = self._edit_mode
        self._clear_edit_marks()
        self.dirty = False
        self._dirty_count = 0
        if had_edit:
            self._edit_mode = False
            self._row_keys = []
            self.result_view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._update_state()
        self._log_message(message)
        success(self, "提交成功", message)
        if had_edit:
            self._reload_result()

    def rollback_transaction(self):
        """回滚当前事务并丢弃表格改动"""
        if self.client is None:
            return
        self._clear_edit_marks()
        ok, message = self.client.rollback()
        if not ok:
            show_error(self, "回滚失败", message)
            return

        had_edit = self._edit_mode
        self.dirty = False
        self._dirty_count = 0
        if had_edit:
            self._edit_mode = False
            self._row_keys = []
            self.result_view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._update_state()
        self._log_message(message)
        if had_edit:
            self._reload_result()

    # ================= 关闭 =================
    def close_check(self):
        """关闭标签前检查未提交事务

        返回:
            bool: True 允许关闭, False 取消关闭
        """
        if not self.dirty:
            return True

        box = QMessageBox(self)
        box.setWindowTitle("未提交的事务")
        box.setIcon(QMessageBox.Warning)
        box.setText(f"当前查询还有 {self._dirty_count} 条未提交的修改，如何处理？")
        commit_btn = box.addButton("提交", QMessageBox.AcceptRole)
        rollback_btn = box.addButton("回滚", QMessageBox.DestructiveRole)
        box.addButton("取消", QMessageBox.RejectRole)
        box.exec_()

        clicked = box.clickedButton()
        if clicked is commit_btn:
            if self.client is None:
                show_error(self, "提交失败", "连接已断开")
                return False
            # 关闭前同样要把单元格改动落成 UPDATE
            if self._pending_edits:
                ok, message = self._apply_pending_edits()
                if not ok:
                    show_error(self, "提交失败", message)
                    return False
                self._log_message(message)
            ok, message = self.client.commit()
            if not ok:
                show_error(self, "提交失败", message)
                return False
            self._log_message(message)
            return True
        if clicked is rollback_btn:
            if self.client is not None:
                self.client.rollback()
            return True
        return False

    def cleanup(self):
        """关闭标签时断开查询连接"""
        if self.client is not None:
            try:
                self.client.close()
            except Exception:
                pass
            self.client = None

    # ================= 日志 =================
    def _log_message(self, text):
        """向消息面板追加一行

        参数:
            text: 文本内容
        """
        stamp = datetime.datetime.now().strftime('%H:%M:%S')
        self.message_view.appendPlainText(f"{stamp}  {text}")
