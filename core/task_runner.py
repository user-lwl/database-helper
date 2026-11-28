# -*- coding: utf-8 -*-
"""
后台任务执行器
将耗时操作（连接、查询、备份、还原、导出）放到工作线程执行,
结果与进度通过 Qt 信号回到主线程, 避免界面卡死。
作者: user-lwl
时间: 2026-11-22 19:10
"""

import traceback
import threading

from PyQt5.QtCore import QObject, pyqtSignal


class TaskRunner(QObject):
    """后台任务执行器

    回调统一通过 runner 自身的信号排队回主线程。
    由于 runner 一般是窗口/对话框的子对象, 控件销毁时信号连接会自动断开,
    排队中的回调不会再去访问已经释放的界面对象, 避免关闭窗口后崩溃。

    用法:
        runner = TaskRunner(self)
        runner.run(work_func, on_done=lambda result, error: ...)
    """

    # token 用于区分并发任务
    task_done = pyqtSignal(int, object, object)
    task_progress = pyqtSignal(int, int, int, str)
    task_message = pyqtSignal(int, str, str)

    def __init__(self, parent=None):
        """初始化执行器并连接内部信号槽

        参数:
            parent: 父对象（通常为窗口/对话框, 随其销毁而释放）

        作者: user-lwl
        时间: 2026-11-26 10:40
        """
        super().__init__(parent)
        self._threads = []
        self._callbacks = {}
        self._counter = 0

        # 连接到自身方法: 工作线程 emit 时自动排队到本对象所属线程（主线程）
        self.task_done.connect(self._handle_done)
        self.task_progress.connect(self._handle_progress)
        self.task_message.connect(self._handle_message)

    def run(self, work_func, on_done=None, on_progress=None, on_message=None, name=""):
        """在后台线程执行任务

        参数:
            work_func: 工作函数, 接收 (progress_cb, message_cb) 两个参数并返回任意结果
            on_done: 完成回调 (result, error)
            on_progress: 进度回调 (current, total, text)
            on_message: 消息回调 (text, level)
            name: 任务名（仅用于调试/线程名）
        """
        self._counter += 1
        token = self._counter
        self._callbacks[token] = (on_done, on_progress, on_message)

        def _progress(current, total, text=""):
            """工作线程内上报进度（信号排队回主线程）

            参数:
                current: 当前进度
                total: 总进度（不确定时为 0）
                text: 进度说明

            作者: user-lwl
            时间: 2026-11-26 10:40
            """
            try:
                self.task_progress.emit(token, int(current), int(total), str(text))
            except RuntimeError:
                # runner 已随窗口销毁, 丢弃回调
                pass

        def _message(text, level="info"):
            """工作线程内上报日志消息

            参数:
                text: 消息内容
                level: 消息级别（info / success / error）

            作者: user-lwl
            时间: 2026-11-26 10:40
            """
            try:
                self.task_message.emit(token, str(text), str(level))
            except RuntimeError:
                pass

        def _worker():
            """线程入口: 执行工作函数并把结果/异常回传主线程

            作者: user-lwl
            时间: 2026-11-26 10:40
            """
            try:
                result = work_func(_progress, _message)
                self.task_done.emit(token, result, None)
            except Exception as e:
                detail = f"{e}\n{traceback.format_exc(limit=3)}"
                try:
                    self.task_done.emit(token, None, detail)
                except RuntimeError:
                    pass

        thread = threading.Thread(target=_worker, name=name or "task", daemon=True)
        self._threads.append(thread)
        thread.start()
        # 清理已结束线程引用
        self._threads = [t for t in self._threads if t.is_alive()]

    def _handle_done(self, token, result, error):
        """完成信号槽（主线程执行）"""
        callback = self._callbacks.pop(token, None)
        if callback and callback[0]:
            callback[0](result, error)

    def _handle_progress(self, token, current, total, text):
        """进度信号槽（主线程执行）"""
        callback = self._callbacks.get(token)
        if callback and callback[1]:
            callback[1](current, total, text)

    def _handle_message(self, token, text, level):
        """消息信号槽（主线程执行）"""
        callback = self._callbacks.get(token)
        if callback and callback[2]:
            callback[2](text, level)

    def wait_all(self, timeout=0.1):
        """等待所有后台线程结束（用于测试/退出前清理）

        参数:
            timeout: 单线程等待超时秒数
        """
        for thread in list(self._threads):
            try:
                thread.join(timeout)
            except Exception:
                pass
        self._threads = [t for t in self._threads if t.is_alive()]
