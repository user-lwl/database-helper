# -*- coding: utf-8 -*-
"""
配置管理模块
负责连接配置（Oracle / MySQL / SQL Server）的加密存储与读取、设置项管理。
作者: user-lwl
时间: 2026-11-22 19:15
"""

import json
import time
from pathlib import Path

from cryptography.fernet import Fernet

from config import get_config_file
from core.db_client import DB_TYPE_LABELS, DEFAULT_PORTS, DB_ORACLE


class ConfigManager:
    """配置管理器（单例）

    密码使用 Fernet 对称加密后存储; 对外读取时自动解密。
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

        self.config_file = Path(get_config_file())
        self.config = self._load_config()
        self._key = self._get_or_create_key()
        self._cipher = Fernet(self._key)
        self._initialized = True

    # ================= 基础读写 =================
    def _get_or_create_key(self):
        """获取或生成加密密钥文件

        返回:
            bytes: Fernet 密钥
        """
        key_file = self.config_file.parent / ".key"

        if key_file.exists():
            try:
                with open(key_file, 'rb') as f:
                    return f.read()
            except Exception:
                pass

        key = Fernet.generate_key()
        try:
            with open(key_file, 'wb') as f:
                f.write(key)
        except Exception:
            pass
        return key

    def _load_config(self):
        """加载配置文件（不存在或损坏时返回默认配置）

        返回:
            dict: 配置字典
        """
        if self.config_file.exists():
            try:
                with open(self.config_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                data.setdefault("connections", [])
                data.setdefault("recent_connections", [])
                data.setdefault("settings", {})
                return data
            except Exception:
                return self._get_default_config()
        return self._get_default_config()

    def _get_default_config(self):
        """生成默认配置

        返回:
            dict: 默认配置字典
        """
        return {
            "connections": [],
            "recent_connections": [],
            "backup_tasks": [],
            "settings": {
                "default_export_dir": str(Path.home() / "Desktop"),
                "page_size": 200,
                "max_log_files": 30,
            }
        }

    def _save_config(self):
        """将配置写回文件"""
        try:
            with open(self.config_file, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    # ================= 密码加解密 =================
    def encrypt_password(self, password):
        """加密密码

        参数:
            password: 明文密码

        返回:
            str: Base64 编码的密文
        """
        if not password:
            return ""
        encrypted = self._cipher.encrypt(password.encode())
        import base64
        return base64.b64encode(encrypted).decode()

    def decrypt_password(self, encrypted_password):
        """解密密码（失败返回空串）

        参数:
            encrypted_password: 密文

        返回:
            str: 明文密码
        """
        if not encrypted_password:
            return ""
        try:
            import base64
            encrypted = base64.b64decode(encrypted_password.encode())
            decrypted = self._cipher.decrypt(encrypted)
            return decrypted.decode()
        except Exception:
            return ""

    # ================= 连接管理 =================
    def save_connection(self, connection_info):
        """保存连接配置（不修改传入字典, 返回带 id 的副本）

        参数:
            connection_info: 连接信息字典

        返回:
            dict: 保存后的连接信息（密码为明文）
        """
        item = dict(connection_info)
        item['db_type'] = item.get('db_type') or DB_ORACLE
        item['port'] = int(item.get('port') or DEFAULT_PORTS.get(item['db_type'], 1521))
        item['id'] = self._generate_connection_id(item)
        item['updated_time'] = time.strftime('%Y-%m-%d %H:%M:%S')

        # 存储时加密密码（不污染调用方数据）
        stored = dict(item)
        stored['password'] = self.encrypt_password(item.get('password', ''))
        # SSH 密码同样加密存储: 远程 Oracle 备份/还原需要通过 SFTP 搬运 dump
        stored['ssh_password'] = self.encrypt_password(item.get('ssh_password', ''))

        existing_index = -1
        for i, conn in enumerate(self.config["connections"]):
            if conn.get("id") == item['id']:
                existing_index = i
                break

        if existing_index >= 0:
            self.config["connections"][existing_index] = stored
        else:
            self.config["connections"].append(stored)

        self._update_recent_connections(item['id'])
        self._save_config()
        return item

    def _generate_connection_id(self, connection_info):
        """生成连接唯一 ID（类型 + 主机 + 端口 + 库名 + 用户名）

        参数:
            connection_info: 连接信息字典

        返回:
            str: 连接 ID
        """
        db_type = connection_info.get('db_type') or DB_ORACLE
        db_name = connection_info.get('sid') or connection_info.get('database') or ""
        return (f"{db_type}_{connection_info.get('host', '')}_"
                f"{connection_info.get('port', '')}_{db_name}_{connection_info.get('username', '')}")

    def _update_recent_connections(self, connection_id):
        """更新最近使用连接列表

        参数:
            connection_id: 连接 ID
        """
        recent = [cid for cid in self.config.get("recent_connections", []) if cid != connection_id]
        recent.insert(0, connection_id)
        self.config["recent_connections"] = recent[:10]

    def get_connections(self):
        """获取全部连接（密码自动解密, 按最近使用排序）

        返回:
            list: 连接信息列表
        """
        result = []
        recent = self.config.get("recent_connections", [])

        for conn in self.config.get("connections", []):
            item = dict(conn)
            item['password'] = self.decrypt_password(conn.get('password', ''))
            item['ssh_password'] = self.decrypt_password(conn.get('ssh_password', ''))
            item.setdefault('db_type', DB_ORACLE)
            result.append(item)

        # 最近使用的排前面
        order = {cid: idx for idx, cid in enumerate(recent)}
        result.sort(key=lambda c: order.get(c.get('id'), 999))
        return result

    def get_connection(self, connection_id):
        """按 ID 获取单个连接（密码解密）

        参数:
            connection_id: 连接 ID

        返回:
            dict: 连接信息（不存在返回 None）
        """
        for conn in self.config.get("connections", []):
            if conn.get("id") == connection_id:
                item = dict(conn)
                item['password'] = self.decrypt_password(conn.get('password', ''))
                item['ssh_password'] = self.decrypt_password(conn.get('ssh_password', ''))
                item.setdefault('db_type', DB_ORACLE)
                return item
        return None

    def delete_connection(self, connection_id):
        """删除连接配置

        参数:
            connection_id: 连接 ID
        """
        self.config["connections"] = [
            c for c in self.config.get("connections", []) if c.get("id") != connection_id]
        self.config["recent_connections"] = [
            cid for cid in self.config.get("recent_connections", []) if cid != connection_id]
        self._save_config()

    def get_recent_connections(self):
        """获取最近的连接列表

        返回:
            list: 连接信息列表
        """
        recent = []
        for conn_id in self.config.get("recent_connections", []):
            conn = self.get_connection(conn_id)
            if conn:
                recent.append(conn)
        return recent

    # ================= 定时备份任务 =================
    def get_backup_tasks(self):
        """获取全部定时备份任务

        历史版本新建任务时可能把 id 存成空串, 这里统一补齐并回写,
        否则调度器会因"任务缺少 ID"拒绝注册, 表现为任务无法启动。

        返回:
            list: 任务配置列表（副本，避免外部直接修改内部数据）
        """
        tasks = self.config.get("backup_tasks", [])
        repaired = False
        for task in tasks:
            if not task.get("id"):
                task["id"] = self._generate_task_id()
                repaired = True
        if repaired:
            self._save_config()
        return [dict(task) for task in tasks]

    def get_backup_task(self, task_id):
        """按 ID 获取定时备份任务

        参数:
            task_id: 任务 ID

        返回:
            dict: 任务配置（不存在返回 None）
        """
        for task in self.config.get("backup_tasks", []):
            if task.get("id") == task_id:
                return dict(task)
        return None

    def save_backup_task(self, task_info):
        """保存或更新定时备份任务

        参数:
            task_info: 任务配置字典（无 id 时自动生成）

        返回:
            dict: 保存后的任务配置
        """
        item = dict(task_info)
        if not item.get("id"):
            item["id"] = self._generate_task_id()

        item["updated_time"] = time.strftime('%Y-%m-%d %H:%M:%S')

        tasks = self.config.setdefault("backup_tasks", [])
        for index, task in enumerate(tasks):
            if task.get("id") == item["id"]:
                tasks[index] = item
                break
        else:
            tasks.append(item)

        self._save_config()
        return item

    def delete_backup_task(self, task_id):
        """删除定时备份任务

        参数:
            task_id: 任务 ID
        """
        self.config["backup_tasks"] = [
            task for task in self.config.get("backup_tasks", [])
            if task.get("id") != task_id
        ]
        self._save_config()

    def update_backup_task_status(self, task_id, last_run_time=None, last_status=None,
                                  last_message=None, next_run_time=None):
        """更新任务的执行状态（用于任务列表展示）

        参数:
            task_id: 任务 ID
            last_run_time: 最近一次执行时间
            last_status: 最近一次执行结果（success / failed）
            last_message: 最近一次执行信息
            next_run_time: 下次执行时间
        """
        for task in self.config.get("backup_tasks", []):
            if task.get("id") != task_id:
                continue
            if last_run_time is not None:
                task["last_run_time"] = last_run_time
            if last_status is not None:
                task["last_status"] = last_status
            if last_message is not None:
                task["last_message"] = last_message
            if next_run_time is not None:
                task["next_run_time"] = next_run_time
            self._save_config()
            return

    def _generate_task_id(self):
        """生成定时任务唯一 ID

        返回:
            str: 形如 task_20261122_213015_1a2b 的任务 ID
        """
        import uuid
        return f"task_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"

    # ================= 设置项 =================
    def update_settings(self, settings):
        """更新设置项

        参数:
            settings: 待更新设置字典
        """
        self.config.setdefault("settings", {}).update(settings)
        self._save_config()

    def save_setting(self, key, value):
        """保存单个设置项（不覆盖其它设置）

        参数:
            key: 设置键名
            value: 设置值

        作者: user-lwl
        时间: 2026-11-27 13:40
        """
        self.config.setdefault("settings", {})[key] = value
        self._save_config()

    def get_settings(self):
        """获取设置项

        返回:
            dict: 设置字典
        """
        return self.config.get("settings", {})

    def get_backup_output_dir(self, conn_id, method):
        """获取某连接 + 备份方式上次使用的输出目录

        参数:
            conn_id: 连接 ID
            method: 备份方式（sql / dump / mysqldump / native）

        返回:
            str: 目录路径（未记录过返回空串）

        作者: user-lwl
        时间: 2026-11-24 09:20
        """
        dirs = self.get_settings().get('backup_output_dirs') or {}
        return str(dirs.get(f"{conn_id or ''}|{method or ''}", '') or '')

    def save_backup_output_dir(self, conn_id, method, directory):
        """记住某连接 + 备份方式使用的输出目录, 下次打开备份窗口时沿用

        参数:
            conn_id: 连接 ID
            method: 备份方式
            directory: 目录路径

        作者: user-lwl
        时间: 2026-11-24 09:20
        """
        if not directory:
            return
        dirs = dict(self.get_settings().get('backup_output_dirs') or {})
        dirs[f"{conn_id or ''}|{method or ''}"] = directory
        self.update_settings({'backup_output_dirs': dirs})

    def get_page_size(self):
        """获取表数据分页大小

        返回:
            int: 每页行数
        """
        try:
            size = int(self.get_settings().get("page_size", 200))
            return max(20, min(2000, size))
        except Exception:
            return 200

    def get_connection_label(self, conn):
        """生成连接在树/标题中的展示文本

        参数:
            conn: 连接信息字典

        返回:
            str: 展示文本
        """
        db_type = conn.get('db_type') or DB_ORACLE
        label = DB_TYPE_LABELS.get(db_type, db_type)
        name = conn.get('name') or f"{conn.get('username', '')}@{conn.get('host', '')}"
        return f"{name}  [{label}]"
