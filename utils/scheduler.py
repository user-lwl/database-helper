# -*- coding: utf-8 -*-
"""
定时任务调度模块
基于 APScheduler 的后台调度器, 支持一次性 / 每天 / 每周 / 每月 / 自定义 Cron 五种计划,
并把任务执行结果写回配置, 供任务列表展示最近一次执行情况。
作者: user-lwl
时间: 2026-11-22 21:40
"""

from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger

from utils.logger import Logger
from utils.config_manager import ConfigManager


class TaskScheduler:
    """定时任务调度器（单例）

    计划表达式约定（由 TaskDialog.generate_schedule 生成）:
        once                 一次性执行（约 5 秒后）
        once:2026-11-22T22:00:00   一次性执行（指定时间）
        daily_HHMM           每天 HH:MM
        weekly_N_HHMM        每周第 N 天（1=周一）HH:MM
        monthly_D_HHMM       每月 D 号 HH:MM
        0 2 * * *            标准 5 段 cron
    """

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return

        self.scheduler = BackgroundScheduler()
        self.logger = Logger()
        self.config_manager = ConfigManager()
        self.callback = None
        # {task_id: {'last_run_time','last_status','last_message'}}
        self._run_status = {}
        self._initialized = True

    # ================= 生命周期 =================
    def start(self):
        """启动调度器"""
        if not self.scheduler.running:
            self.scheduler.start()
            self.logger.get_logger().info("Task scheduler started")

    def shutdown(self):
        """停止调度器"""
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
            self.logger.get_logger().info("Task scheduler stopped")

    def is_running(self):
        """调度器是否已启动

        返回:
            bool: 是否运行中
        """
        return bool(self.scheduler.running)

    def set_callback(self, callback):
        """设置任务执行回调

        参数:
            callback: 接收任务配置字典的回调函数
        """
        self.callback = callback

    def load_tasks(self):
        """把配置中已启用且尚未注册的任务加载到调度器

        返回:
            int: 成功注册的任务数量
        """
        count = 0
        for task in self.config_manager.get_backup_tasks():
            if not task.get('enabled', True):
                continue
            # 计划缺少备份目标等关键信息时跳过, 避免启动即报错
            # 新任务只保存输出目录（文件名执行时生成）, 旧任务保存完整文件路径
            if not task.get('output_dir') and not task.get('backup_file'):
                continue
            ok, _ = self.add_task(task)
            if ok:
                count += 1
        return count

    # ================= 任务管理 =================
    def add_task(self, task_info):
        """新增或更新调度任务

        参数:
            task_info: 任务配置字典（需包含 id / schedule / name）

        返回:
            tuple: (是否成功, 提示信息)
        """
        task_id = task_info.get("id")
        if not task_id:
            return False, "任务缺少 ID"

        try:
            trigger = self.build_trigger(task_info.get("schedule", ""))
        except Exception as e:
            self.logger.log_operation(
                "SCHEDULER", f"任务 '{task_info.get('name', task_id)}' 计划解析失败: {e}", "ERROR")
            return False, f"计划表达式无效: {e}"

        try:
            self.scheduler.add_job(
                self._execute_task,
                trigger=trigger,
                id=task_id,
                args=[task_info],
                name=task_info.get("name", task_id),
                replace_existing=True,
                misfire_grace_time=300,
            )
            self.logger.log_operation(
                "SCHEDULER", f"Task added: {task_info.get('name', task_id)}")
            return True, "任务已启用"
        except Exception as e:
            self.logger.log_operation(
                "SCHEDULER", f"Failed to add task: {e}", "ERROR")
            return False, f"注册任务失败: {e}"

    def build_trigger(self, schedule):
        """把计划表达式转换为 APScheduler 触发器

        参数:
            schedule: 计划表达式（见类注释）

        返回:
            Trigger: APScheduler 触发器实例
        """
        text = (schedule or "").strip()
        if not text:
            raise ValueError("计划表达式为空")

        if text == "once":
            return DateTrigger(run_date=datetime.now() + timedelta(seconds=5))

        if text.startswith("once:"):
            run_date = datetime.fromisoformat(text.split(":", 1)[1])
            # 时间已过的一次性任务永远不会触发, 直接给出原因,
            # 否则点"启动"看不出任何反应
            if run_date <= datetime.now():
                raise ValueError(
                    f"执行时间已过（{run_date.strftime('%Y-%m-%d %H:%M')}）, "
                    f"请编辑任务重新设置执行时间")
            return DateTrigger(run_date=run_date)

        if text.startswith("daily_"):
            times = self._parse_hhmm_list(text.split("_", 1)[1])
            return self._combine_triggers(
                [CronTrigger(hour=hour, minute=minute) for hour, minute in times])

        if text.startswith("weekly_"):
            _, weekday, hhmm = text.split("_", 2)
            # APScheduler 中 0=周一, 而界面用 1=周一
            day_of_week = int(weekday) - 1
            return self._combine_triggers(
                [CronTrigger(day_of_week=day_of_week, hour=hour, minute=minute)
                 for hour, minute in self._parse_hhmm_list(hhmm)])

        if text.startswith("monthly_"):
            _, day, hhmm = text.split("_", 2)
            return self._combine_triggers(
                [CronTrigger(day=int(day), hour=hour, minute=minute)
                 for hour, minute in self._parse_hhmm_list(hhmm)])

        return self._parse_cron_expression(text)

    @staticmethod
    def _combine_triggers(triggers):
        """把多个时间点合并为一个触发器

        参数:
            triggers: CronTrigger 列表

        返回:
            Trigger: 单个时间点时直接返回, 多个时返回 OrTrigger
        """
        if not triggers:
            raise ValueError("没有可用的执行时间")
        if len(triggers) == 1:
            return triggers[0]
        from apscheduler.triggers.combining import OrTrigger
        return OrTrigger(triggers)

    @staticmethod
    def _parse_hhmm_list(text):
        """解析逗号分隔的多个 HHMM 时间点

        参数:
            text: 形如 0200 或 0200,1430

        返回:
            list: [(小时, 分钟), ...]
        """
        result = []
        for item in str(text).split(","):
            item = item.strip()
            if item:
                result.append(TaskScheduler._parse_hhmm(item))
        if not result:
            raise ValueError(f"时间格式应为 HHMM: {text}")
        return result

    @staticmethod
    def _parse_hhmm(hhmm):
        """解析 HHMM 文本（前两位为时, 后两位为分）

        参数:
            hhmm: 四位数字文本, 如 "0230" 表示 02:30

        返回:
            tuple: (小时, 分钟)
        """
        digits = str(hhmm).strip()
        if len(digits) != 4 or not digits.isdigit():
            raise ValueError(f"时间格式应为 HHMM: {hhmm}")
        hour = int(digits[:2])
        minute = int(digits[2:])
        if hour > 23 or minute > 59:
            raise ValueError(f"时间超出范围: {hhmm}")
        return hour, minute

    @staticmethod
    def _parse_cron_expression(cron_expression):
        """解析标准 5 段 cron 表达式

        参数:
            cron_expression: 分 时 日 月 周

        返回:
            CronTrigger: 触发器
        """
        parts = cron_expression.split()
        if len(parts) != 5:
            raise ValueError("cron 表达式需为 5 段: 分 时 日 月 周")

        minute, hour, day, month, day_of_week = parts
        return CronTrigger(
            minute=minute,
            hour=hour,
            day=day,
            month=month,
            day_of_week=day_of_week,
        )

    def _execute_task(self, task_info):
        """调度触发时执行任务（后台线程）

        参数:
            task_info: 任务配置字典
        """
        task_id = task_info.get("id")
        task_name = task_info.get("name", task_id)
        self.logger.log_operation("SCHEDULER", f"Executing task: {task_name}")

        status = "success"
        message = "执行完成"
        if self.callback:
            try:
                self.callback(task_info)
            except Exception as e:
                status = "failed"
                message = str(e)
                self.logger.log_operation(
                    "SCHEDULER", f"Task execution failed: {e}", "ERROR")

        self.record_run_status(
            task_id, datetime.now().strftime('%Y-%m-%d %H:%M:%S'), status, message)

    def record_run_status(self, task_id, last_run_time, last_status, last_message=''):
        """记录一次执行结果（内存状态 + 配置文件）

        调度触发与手动"立即执行"共用同一份记录: 只写配置文件时, 内存里的
        旧状态会在查询时覆盖新值, 导致任务列表显示上一次的结果。

        参数:
            task_id: 任务 ID
            last_run_time: 执行时间
            last_status: success / failed
            last_message: 说明文本

        作者: user-lwl
        时间: 2026-11-27 11:50
        """
        self._run_status[task_id] = {
            'last_run_time': last_run_time,
            'last_status': last_status,
            'last_message': last_message,
        }
        try:
            self.config_manager.update_backup_task_status(
                task_id,
                last_run_time=last_run_time,
                last_status=last_status,
                last_message=last_message,
            )
        except Exception:
            # 状态回写失败不影响任务本身
            pass

    def has_task(self, task_id):
        """判断任务是否已注册到调度器

        参数:
            task_id: 任务 ID

        返回:
            bool: 已注册返回 True
        """
        try:
            return self.scheduler.get_job(task_id) is not None
        except Exception:
            return False

    def remove_task(self, task_id):
        """移除调度任务

        一次性任务执行后会被 APScheduler 自动移除, 因此"任务不存在"
        按正常情况处理, 避免界面上删除任务时出现无意义的错误日志。

        参数:
            task_id: 任务 ID

        返回:
            bool: 是否成功
        """
        job = self.scheduler.get_job(task_id)
        if job is None:
            self._run_status.pop(task_id, None)
            return True

        try:
            self.scheduler.remove_job(task_id)
            self._run_status.pop(task_id, None)
            self.logger.log_operation("SCHEDULER", f"Task removed: {task_id}")
            return True
        except Exception as e:
            self.logger.log_operation("SCHEDULER", f"Failed to remove task: {e}", "ERROR")
            return False

    def pause_task(self, task_id):
        """暂停任务

        参数:
            task_id: 任务 ID

        返回:
            bool: 是否成功
        """
        try:
            self.scheduler.pause_job(task_id)
            self.logger.log_operation("SCHEDULER", f"Task paused: {task_id}")
            return True
        except Exception as e:
            self.logger.log_operation("SCHEDULER", f"Failed to pause task: {e}", "ERROR")
            return False

    def resume_task(self, task_id):
        """恢复任务

        参数:
            task_id: 任务 ID

        返回:
            bool: 是否成功
        """
        try:
            self.scheduler.resume_job(task_id)
            self.logger.log_operation("SCHEDULER", f"Task resumed: {task_id}")
            return True
        except Exception as e:
            self.logger.log_operation("SCHEDULER", f"Failed to resume task: {e}", "ERROR")
            return False

    # ================= 状态查询 =================
    def get_task_status(self, task_id):
        """查询单个任务状态

        参数:
            task_id: 任务 ID

        返回:
            dict: {'id','name','status','next_run_time','last_run_time','last_status','last_message'}
                  status 取值: active / paused / inactive
        """
        info = {
            "id": task_id,
            "name": "",
            "status": "inactive",
            "next_run_time": None,
        }
        info.update(self._run_status.get(task_id, {}))

        try:
            job = self.scheduler.get_job(task_id)
        except Exception:
            job = None

        if job is not None:
            info["name"] = job.name
            if getattr(job, "next_run_time", None):
                info["status"] = "active"
                info["next_run_time"] = job.next_run_time.strftime('%Y-%m-%d %H:%M:%S')
            elif self.scheduler.running:
                info["status"] = "paused"

        return info

    def get_all_tasks_status(self):
        """查询全部已注册任务状态

        返回:
            list: 任务状态字典列表
        """
        tasks = []
        try:
            jobs = self.scheduler.get_jobs()
        except Exception:
            jobs = []

        for job in jobs:
            item = self.get_task_status(job.id)
            item["name"] = job.name
            tasks.append(item)
        return tasks
