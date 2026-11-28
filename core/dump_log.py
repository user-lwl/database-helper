# -*- coding: utf-8 -*-
"""
Oracle 数据泵/经典导出输出日志的友好化处理

expdp/impdp/imp 的原始输出包含大量"处理对象类型 SCHEMA_EXPORT/..."这类噪音,
直接展示既看不懂又会把真正有用的"导入表 xxx 行"淹没。这里按内容分类:
噪音丢弃, 表/索引行翻译成中文摘要, 错误行原样保留, 并统计表数与行数。

注意 expdp 的明细行经常折行（表名很长时行数会跑到下一行）, 所以对"没有行数的表行"
先挂起, 等下一行的纯数字行数再合并输出。
作者: user-lwl
时间: 2026-11-24 23:55
"""

import re

# 对象类型上下文行: 处理对象类型 SCHEMA_EXPORT/TABLE/TABLE_DATA
OBJECT_TYPE_LINE = re.compile(
    r'^\s*(?:处理对象类型|Processing object type)\s+(?P<type>\S+)', re.I)

# 数据泵对象明细行: . . 导入了 "AAA"."T_DEPT"  5.007 KB  12 行
OBJECT_LINE = re.compile(
    r'^\s*\.\s*\.\s+(?:导入表|导入了|导出表|导出了|imported|exported)\s+'
    r'"(?P<owner>[^"]+)"\s*\.\s*"(?P<name>[^"]+)"(?P<rest>.*)$', re.I)

# 经典 imp/exp 的表明细行: . . 正在导入表  "T_DFDXX"导入了  23 行（没有用户名）
CLASSIC_TABLE_LINE = re.compile(
    r'^\s*\.\s*\.\s*(?:正在导入表|正在导出表|importing table|exporting table)\s+'
    r'"(?P<name>[^"]+)"\s*(?:导入了|导出了|imported|exported)\s*'
    r'(?P<rows>[\d,]*)\s*(?:行|rows)?', re.I)

# 经典 imp/exp 的整体进度行: . 正在将 DEMOUSER 的对象导入到 AAA
CLASSIC_SCHEMA_LINE = re.compile(
    r'^\s*\.\s*(?:正在将|exporting|importing)\s+(?P<from>\S+)\s*的?对象'
    r'(?:导入到|exported to|imported to)\s*(?P<to>\S+)', re.I)

# 明细行末尾的行数: 12 行 / 14 rows
ROWS_LINE = re.compile(r'([\d,]+)\s*(?:行|rows)\s*$', re.I)

# 单独一行的行数（expdp 折行）: "       105 行"
ROWS_ONLY_LINE = re.compile(r'^([\d,]+)\s*(?:行|rows)$', re.I)

# 明细行里的大小: 8.367 KB / 512 bytes
SIZE_LINE = re.compile(r'\d+(?:\.\d+)?\s*(?:KB|MB|GB|bytes|字节)', re.I)

# 真正的错误: Oracle 错误码或明确的中文失败描述
ERROR_LINE = re.compile(
    r'(ORA-\d+|IMP-\d+|EXP-\d+|UDE-\d+|LRM-\d+|SP2-\d+|无法打开|无法执行|错误|失败)', re.I)

# 可以忽略的错误码: 用户/对象已存在等, 不影响导入结果
IGNORABLE_ERRORS = ('ORA-31684', 'ORA-39082', 'ORA-39111')

# 噪音行: 连接横幅、主表信息、作业启动参数（含密码打码后的连接串）
NOISE_LINE = re.compile(
    r'^\s*(?:With the |ORACLE_HOME|已成功加载/卸载了主表|master table|'
    r'启动 "|Starting "|;;;|Copyright|经由常规路径|已经完成 ZHS16|'
    r'Export terminated|Import terminated)', re.I)

# 作业结束行: 作业 "SYSTEM"."SYS_..." 已于 ... 成功完成 / 经典 imp 成功终止导入
# 注意 "已经完成, 但设定有 1 个错误" 也算结束, 是否真成功再看有没有真实错误
JOB_DONE_LINE = re.compile(
    r'作业\s+".*"\s+已经?完成|作业\s+".*"\s+已于|job\s+".*"\s+completed|'
    r'成功终止(?:导入|导出)|successfully (?:completed|terminated)', re.I)


def object_kind(object_type):
    """按对象类型判断当前处理的是表还是索引

    参数:
        object_type: 处理对象类型行的类型串（如 SCHEMA_EXPORT/TABLE/TABLE_DATA）

    返回:
        str: table / index / other

    作者: user-lwl
    时间: 2026-11-24 23:55
    """
    text = str(object_type or '').upper()
    if 'TABLE_DATA' in text or text.endswith('/TABLE'):
        return 'table'
    if 'INDEX' in text:
        return 'index'
    return 'other'


class DumpLogFilter:
    """数据泵日志过滤器

    逐行喂入 expdp/impdb/imp 的输出, 返回需要展示的 (级别, 文本) 列表,
    同时累计表数量、数据行数与错误信息, 供结束时汇总。

    用法:
        log_filter = DumpLogFilter()
        for level, text in log_filter.feed(line):
            append_log(text, level)
    """

    def __init__(self):
        """初始化统计状态

        作者: user-lwl
        时间: 2026-11-26 10:40
        """
        # 当前处理的 处理对象类型（仅用于兜底判断表/索引）
        self._object_type = ''
        # 等待下一行行数的表记录: (动词, 展示名)
        self._pending = None
        self.tables = 0
        self.rows = 0
        self.indexes = 0
        self.errors = []
        # 是否出现"作业成功完成/成功终止导入"这类结束标识
        self.job_done = False

    def feed(self, text):
        """处理一段输出文本（可含多行）

        参数:
            text: 命令输出（可含换行）

        返回:
            list: [(日志级别, 展示文本)], 级别为 info/error

        作者: user-lwl
        时间: 2026-11-24 23:55
        """
        result = []
        for raw in str(text or '').splitlines():
            line = raw.strip()
            if not line:
                continue

            # 1) expdp 折行后的纯行数行, 合并到上一条表记录
            matched = ROWS_ONLY_LINE.match(line)
            if matched and self._pending:
                verb, display = self._pending
                count = self._parse_number(matched.group(1))
                self.rows += count
                result.append(('info', f'{verb}表 {display}  {count:,} 行'))
                self._pending = None
                continue

            # 其它内容先冲刷挂起的表记录（没有行数就只展示表名）
            result.extend(self._flush_pending())

            # 2) 记录对象类型上下文, 本身不展示
            matched = OBJECT_TYPE_LINE.match(line)
            if matched:
                self._object_type = matched.group('type')
                continue

            # 3) 经典 imp/exp: . . 正在导入表 "T_DFDXX"导入了 23 行（无用户名）
            matched = CLASSIC_TABLE_LINE.match(line)
            if matched:
                count = self._parse_number(matched.group('rows'))
                self.tables += 1
                self.rows += count
                verb = '导入' if ('导入' in matched.group(0)
                                  or 'import' in matched.group(0).lower()) else '导出'
                result.append(('info', f'{verb}表 {matched.group("name")}  {count:,} 行'))
                continue

            # 4) 经典 imp/exp 的整体进度: . 正在将 DEMOUSER 的对象导入到 AAA
            matched = CLASSIC_SCHEMA_LINE.match(line)
            if matched:
                result.append(('info', f'用户映射: {matched.group("from")} -> {matched.group("to")}'))
                continue

            # 5) 数据泵明细行
            matched = OBJECT_LINE.match(line)
            if matched:
                result.extend(self._handle_object_line(matched))
                continue

            # 6) 结束标识: 作业成功完成 / 成功终止导入
            if JOB_DONE_LINE.search(line):
                self.job_done = True
                result.append(('info', line))
                continue

            # 7) 错误行原样保留, 同时记入汇总; 用户/对象已存在这类错误可忽略
            if ERROR_LINE.search(line):
                if any(code in line for code in IGNORABLE_ERRORS):
                    continue
                if line not in self.errors and len(self.errors) < 20:
                    self.errors.append(line)
                result.append(('error', line))
                continue

            # 8) 噪音行丢弃
            if NOISE_LINE.match(line):
                continue

            # 9) 其它信息行（连接信息、进度等）原样展示
            result.append(('info', line))
        return result

    def _handle_object_line(self, matched):
        """处理一条数据泵对象明细行

        expdp 明细行可能只有大小没有行数（行数折到下一行）,
        这种情况先挂起, 由下一条纯行数行补全。

        参数:
            matched: OBJECT_LINE 的匹配结果

        返回:
            list: [(级别, 展示文本)]

        作者: user-lwl
        时间: 2026-11-24 23:55
        """
        owner = matched.group('owner')
        name = matched.group('name')
        rest = matched.group('rest') or ''
        raw = matched.group(0).lower()
        verb = '导入' if ('导入' in raw or 'imported' in raw) else '导出'
        display = f'{owner}.{name}'

        # 索引行带"索引"/index 关键字, 单独展示
        if '索引' in raw or 'index' in raw:
            self.indexes += 1
            return [('info', f'{verb}索引 {display}')]

        rows = ROWS_LINE.search(rest)
        if rows:
            count = self._parse_number(rows.group(1))
            self.tables += 1
            self.rows += count
            return [('info', f'{verb}表 {display}  {count:,} 行')]

        # 有大小没有行数: 表数据行, 行数折到了下一行
        if SIZE_LINE.search(rest):
            self.tables += 1
            self._pending = (verb, display)
            return []

        # 既没大小也没行数: 约束/授权/统计信息等, 不展示
        return []

    def _flush_pending(self):
        """输出挂起的表记录（行数在下一行时才有）

        返回:
            list: [(级别, 展示文本)]

        作者: user-lwl
        时间: 2026-11-24 23:55
        """
        if not self._pending:
            return []
        verb, display = self._pending
        self._pending = None
        return [('info', f'{verb}表 {display}')]

    @staticmethod
    def _parse_number(text):
        """把带千分位分隔的数字串转成整数

        参数:
            text: 数字串（如 1,234）

        返回:
            int: 数值, 解析失败返回 0

        作者: user-lwl
        时间: 2026-11-24 23:55
        """
        try:
            return int(str(text).replace(',', '').strip())
        except (TypeError, ValueError):
            return 0

    def is_success(self, exit_ok):
        """结合命令返回码判断本次导入/导出是否真的成功

        imp/impdp 遇到"用户已存在""对象已创建但编译带警告"这类情况会返回非 0,
        但数据其实已经导进去了; 因此以捕获到的错误与结束标识为准。

        参数:
            exit_ok: 命令返回码是否为 0

        返回:
            bool: 是否成功

        作者: user-lwl
        时间: 2026-11-24 23:55
        """
        if self.errors:
            return False
        if exit_ok or self.job_done:
            return True
        # 没有错误也没结束标识: 以是否真的处理到对象为准
        return self.tables > 0

    def summary_text(self, action='import', ok=True):
        """生成一行执行结果摘要

        参数:
            action: import / export
            ok: 命令是否成功

        返回:
            str: 例如 "导入完成，表 12 张，数据 3,456 行"

        作者: user-lwl
        时间: 2026-11-24 23:55
        """
        verb = '导入' if action == 'import' else '导出'
        parts = [f'{verb}完成' if ok else f'{verb}失败']
        if self.tables:
            parts.append(f'表 {self.tables} 张')
        if self.rows:
            parts.append(f'数据 {self.rows:,} 行')
        if not ok and self.errors:
            parts.append(f'错误 {len(self.errors)} 条')
        return '，'.join(parts)
