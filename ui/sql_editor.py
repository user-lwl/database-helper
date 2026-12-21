# -*- coding: utf-8 -*-
"""
SQL 编辑器组件: 等宽字体 + 语法高亮 + 关键字/表名自动补全

输入字母或下划线时弹出候选（关键字与当前库的表名）,
支持上下键选择、回车或 Tab 插入、Esc 关闭。
作者: user-lwl
时间: 2026-11-24 13:10
"""

import re

from PyQt5.QtCore import QPoint, QStringListModel, Qt
from PyQt5.QtGui import (QColor, QFont, QFontDatabase, QSyntaxHighlighter,
                         QTextCharFormat, QTextCursor)
from PyQt5.QtWidgets import QCompleter, QPlainTextEdit

# 常用 SQL 关键字（三种数据库通用的部分 + 常见方言词）
SQL_KEYWORDS = [
    "SELECT", "FROM", "WHERE", "AND", "OR", "NOT", "NULL", "IS", "IN", "LIKE",
    "BETWEEN", "EXISTS", "ORDER", "BY", "GROUP", "HAVING", "ASC", "DESC",
    "INSERT", "INTO", "VALUES", "UPDATE", "SET", "DELETE", "TRUNCATE",
    "CREATE", "ALTER", "DROP", "TABLE", "VIEW", "INDEX", "SEQUENCE", "TRIGGER",
    "PROCEDURE", "FUNCTION", "PACKAGE", "DATABASE", "SCHEMA", "USER", "TABLESPACE",
    "PRIMARY", "KEY", "FOREIGN", "REFERENCES", "UNIQUE", "CONSTRAINT", "DEFAULT",
    "CHECK", "CASCADE", "RESTRICT", "ADD", "COLUMN", "MODIFY", "RENAME", "COMMENT",
    "JOIN", "LEFT", "RIGHT", "INNER", "OUTER", "FULL", "CROSS", "ON", "USING",
    "UNION", "ALL", "DISTINCT", "AS", "CASE", "WHEN", "THEN", "ELSE", "END",
    "CAST", "CONVERT", "COALESCE", "IFNULL", "NVL", "DECODE", "SUBSTR", "SUBSTRING",
    "TRIM", "UPPER", "LOWER", "LENGTH", "REPLACE", "ROUND", "TRUNC", "TO_CHAR",
    "TO_DATE", "TO_NUMBER", "SYSDATE", "NOW", "CURRENT_DATE", "CURRENT_TIMESTAMP",
    "COUNT", "SUM", "AVG", "MIN", "MAX", "ROW_NUMBER", "RANK", "DENSE_RANK",
    "OVER", "PARTITION", "LIMIT", "OFFSET", "TOP", "FETCH", "NEXT", "ROWS", "ONLY",
    "BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT", "DECLARE", "CURSOR", "LOOP",
    "IF", "ELSIF", "WHILE", "FOR", "RETURN", "EXCEPTION", "RAISE", "EXECUTE",
    "IMMEDIATE", "GRANT", "REVOKE", "EXPLAIN", "ANALYZE", "VACUUM", "PRAGMA",
    "USE", "SHOW", "DESCRIBE", "DESC", "EXEC", "WITH", "RECURSIVE", "MERGE",
    "MATCHED", "OUTPUT", "NOLOCK", "IDENTITY", "AUTO_INCREMENT", "ENGINE",
    "CHARSET", "COLLATE", "IFNULL", "ISNULL", "GETDATE", "DATEADD", "DATEDIFF",
]

# 语法高亮配色
COLOR_KEYWORD = QColor("#1d4ed8")
COLOR_FUNCTION = QColor("#0f766e")
COLOR_STRING = QColor("#b45309")
COLOR_NUMBER = QColor("#b91c1c")
COLOR_COMMENT = QColor("#6b7280")
COLOR_IDENTIFIER = QColor("#7c3aed")


def sql_font(point_size=12):
    """挑选一个显示效果较好的等宽字体

    参数:
        point_size: 字号

    返回:
        QFont: 等宽字体
    """
    available = set(QFontDatabase().families())
    for name in ("Cascadia Mono", "JetBrains Mono", "Consolas", "Source Code Pro",
                 "DejaVu Sans Mono", "Courier New"):
        if name in available:
            font = QFont(name, point_size)
            font.setStyleHint(QFont.Monospace)
            font.setFixedPitch(True)
            return font

    font = QFontDatabase.systemFont(QFontDatabase.FixedFont)
    font.setPointSize(point_size)
    return font


class SqlHighlighter(QSyntaxHighlighter):
    """SQL 语法高亮"""

    def __init__(self, document):
        super().__init__(document)

        keyword_format = QTextCharFormat()
        keyword_format.setForeground(COLOR_KEYWORD)
        keyword_format.setFontWeight(QFont.Bold)

        function_format = QTextCharFormat()
        function_format.setForeground(COLOR_FUNCTION)

        string_format = QTextCharFormat()
        string_format.setForeground(COLOR_STRING)

        number_format = QTextCharFormat()
        number_format.setForeground(COLOR_NUMBER)

        comment_format = QTextCharFormat()
        comment_format.setForeground(COLOR_COMMENT)
        comment_format.setFontItalic(True)

        identifier_format = QTextCharFormat()
        identifier_format.setForeground(COLOR_IDENTIFIER)

        functions = ("COUNT", "SUM", "AVG", "MIN", "MAX", "NVL", "IFNULL", "COALESCE",
                     "DECODE", "SUBSTR", "SUBSTRING", "TRIM", "UPPER", "LOWER",
                     "LENGTH", "REPLACE", "ROUND", "TRUNC", "TO_CHAR", "TO_DATE",
                     "TO_NUMBER", "SYSDATE", "NOW", "GETDATE", "ROW_NUMBER", "RANK")

        self.rules = []
        # 关键字（整词匹配, 忽略大小写）
        self.rules.append((re.compile(r"\b(" + "|".join(SQL_KEYWORDS) + r")\b",
                                     re.IGNORECASE), keyword_format))
        # 函数名
        self.rules.append((re.compile(r"\b(" + "|".join(functions) + r")\b(?=\s*\()",
                                      re.IGNORECASE), function_format))
        # 字符串（单引号, 支持 '' 转义）
        self.rules.append((re.compile(r"'([^']|'')*'"), string_format))
        # 数字
        self.rules.append((re.compile(r"\b\d+(\.\d+)?\b"), number_format))
        # 双引号/反引号/方括号标识符
        self.rules.append((re.compile(r'"[^"]*"|`[^`]*`|\[[^\]]*\]'), identifier_format))
        # 注释
        self.rules.append((re.compile(r"--[^\n]*"), comment_format))
        self.rules.append((re.compile(r"#[^\n]*"), comment_format))

    def highlightBlock(self, text):
        """对一行文本应用高亮

        参数:
            text: 行文本
        """
        for pattern, fmt in self.rules:
            for match in pattern.finditer(text):
                start, end = match.span()
                self.setFormat(start, end - start, fmt)


class SqlEditor(QPlainTextEdit):
    """带自动补全的 SQL 编辑器"""

    PREFIX_PATTERN = re.compile(r"[\w.$#]*$")

    def __init__(self, parent=None):
        super().__init__(parent)
        # 对象名必须在这里设置: 全局样式表按 #sqlEditor 应用等宽字体,
        # 控件一旦完成首次样式计算再改对象名不会重新匹配, 仍会沿用比例字体
        self.setObjectName("sqlEditor")
        self.setFont(sql_font(12))
        self.setTabStopDistance(self.fontMetrics().width(' ') * 4)
        # Tab 宽度是否已按实际生效字体校正过（QSS 会覆盖 setFont 的字号）
        self._tab_fixed = False

        self._tables = []
        self._model = QStringListModel(self._build_words(), self)
        self.completer = QCompleter(self._model, self)
        self.completer.setWidget(self)
        self.completer.setCompletionMode(QCompleter.PopupCompletion)
        self.completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.completer.setMaxVisibleItems(12)
        self.completer.activated[str].connect(self.insert_completion)

        self.highlighter = SqlHighlighter(self.document())

    def _build_words(self):
        """候选词: 关键字在前, 表名在后（去重保序）

        返回:
            list: 候选词列表
        """
        words = []
        seen = set()
        for word in list(SQL_KEYWORDS) + list(self._tables):
            if word and word not in seen:
                seen.add(word)
                words.append(word)
        return words

    def set_tables(self, tables):
        """更新表名候选

        参数:
            tables: 当前库的表名列表
        """
        names = [str(t) for t in (tables or []) if str(t).strip()]
        if names == self._tables:
            return
        self._tables = names
        self._model.setStringList(self._build_words())

    def word_prefix(self):
        """光标所在位置的单词前缀

        返回:
            str: 前缀
        """
        text = self.toPlainText()
        position = self.textCursor().position()
        line_start = text.rfind('\n', 0, position) + 1
        segment = text[line_start:position]
        match = self.PREFIX_PATTERN.search(segment)
        return match.group(0) if match else ''

    def insert_completion(self, text):
        """用候选词替换当前前缀

        参数:
            text: 选中的候选词
        """
        if not text:
            return
        prefix = self.word_prefix()
        cursor = self.textCursor()
        if prefix:
            cursor.movePosition(QTextCursor.Left, QTextCursor.KeepAnchor, len(prefix))
        cursor.insertText(text)
        self.setTextCursor(cursor)
        self.completer.popup().hide()

    def _show_completions(self):
        """根据当前前缀弹出候选列表"""
        prefix = self.word_prefix()
        if not prefix:
            self.completer.popup().hide()
            return

        self.completer.setCompletionPrefix(prefix)
        if self.completer.completionCount() == 0:
            self.completer.popup().hide()
            return

        popup = self.completer.popup()
        popup.setCurrentIndex(self.completer.completionModel().index(0, 0))

        # cursorRect() 返回的是视口坐标, 而 QCompleter.complete() 按编辑器控件坐标
        # 定位弹框; 不换算会让弹框向上偏移一个视口内边距, 压住当前输入行文字
        rect = self.cursorRect()
        offset = self.viewport().mapTo(self, QPoint(0, 0))
        rect.moveTopLeft(rect.topLeft() + offset + QPoint(0, 2))
        width = popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width() + 24
        rect.setWidth(max(width, 160))
        self.completer.complete(rect)

    def showEvent(self, event):
        """首次显示时按实际生效字体校正 Tab 宽度

        全局样式表会覆盖 setFont 的字号, 构造时算出的 Tab 宽度与实际渲染的
        字体不一致; 这里在控件真正显示后按当前字体重算, 保证 Tab 仍等于 4 个空格。

        参数:
            event: 显示事件
        """
        super().showEvent(event)
        if not self._tab_fixed:
            self._tab_fixed = True
            self.setTabStopDistance(self.fontMetrics().width(' ') * 4)

    def keyPressEvent(self, event):
        """按键处理: 弹窗可见时接管回车/上下键

        参数:
            event: 按键事件
        """
        popup = self.completer.popup()
        if popup.isVisible():
            if event.key() in (Qt.Key_Enter, Qt.Key_Return, Qt.Key_Tab):
                index = popup.currentIndex()
                text = index.data() if index.isValid() else self.completer.currentCompletion()
                self.insert_completion(text)
                return
            if event.key() == Qt.Key_Escape:
                popup.hide()
                return

        super().keyPressEvent(event)

        # 只在字母/数字/下划线/点后触发补全, 避免空格处反复弹窗
        if event.text() and (event.text().isalnum() or event.text() in '_.$#'):
            self._show_completions()
        elif not event.text():
            popup.hide()
