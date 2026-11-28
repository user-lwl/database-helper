# -*- coding: utf-8 -*-
"""
日志工具
统一创建按天滚动的文件日志与操作日志, 供备份、还原、定时任务记录执行过程与结果。
作者: user-lwl
时间: 2026-11-26 10:40
"""

import logging
import os
from datetime import datetime
from pathlib import Path
from config import get_log_dir


class Logger:
    """日志管理器（单例）

    同一进程内复用已创建的 logger, 避免重复挂载 handler 导致日志重复输出。
    """

    _instance = None
    _loggers = {}

    def __new__(cls):
        """单例构造: 保证全局只有一个 Logger 实例

        返回:
            Logger: 进程内唯一实例
        """
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def get_logger(self, name="oracle_helper"):
        """获取（首次调用时创建）指定名称的 logger

        日志写入 log 目录下按天命名的文件, 同时输出到控制台（打包后无控制台则忽略）。

        参数:
            name: logger 名称, 也是日志文件名前缀

        返回:
            logging.Logger: 配置好文件与控制台 handler 的 logger
        """
        if name not in self._loggers:
            logger = logging.getLogger(name)
            logger.setLevel(logging.DEBUG)

            log_dir = Path(get_log_dir())
            log_dir.mkdir(exist_ok=True)

            log_file = log_dir / f"{name}_{datetime.now().strftime('%Y%m%d')}.log"

            file_handler = logging.FileHandler(log_file, encoding='utf-8')
            file_handler.setLevel(logging.DEBUG)

            console_handler = logging.StreamHandler()
            console_handler.setLevel(logging.INFO)

            formatter = logging.Formatter(
                '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
                datefmt='%Y-%m-%d %H:%M:%S'
            )

            file_handler.setFormatter(formatter)
            console_handler.setFormatter(formatter)

            logger.addHandler(file_handler)
            logger.addHandler(console_handler)

            self._loggers[name] = logger

        return self._loggers[name]

    def log_operation(self, operation_type, details, status="INFO"):
        """记录一条操作日志

        参数:
            operation_type: 操作类型标识（如 BACKUP / RESTORE / SCHEDULER）
            details: 具体内容
            status: 级别, INFO / WARNING / ERROR
        """
        logger = self.get_logger("operations")
        log_message = f"[{operation_type}] {details}"

        if status == "ERROR":
            logger.error(log_message)
        elif status == "WARNING":
            logger.warning(log_message)
        else:
            logger.info(log_message)

    def get_operation_logs(self, operation_type=None, date=None):
        """读取操作日志行

        参数:
            operation_type: 只返回该类型的日志, 为空返回全部
            date: 指定日期（YYYYMMDD）, 为空则合并全部日期文件

        返回:
            list: 匹配到的日志行文本
        """
        log_dir = Path(get_log_dir())
        logs = []

        if date:
            log_pattern = f"operations_{date}.log"
        else:
            log_pattern = "operations_*.log"

        for log_file in log_dir.glob(log_pattern):
            with open(log_file, 'r', encoding='utf-8') as f:
                for line in f:
                    if operation_type is None or f"[{operation_type}]" in line:
                        logs.append(line.strip())

        return logs
