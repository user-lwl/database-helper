# -*- coding: utf-8 -*-
"""
备份管理器（早期实现）
封装 Oracle 连接、备份命令执行与备份历史记录, 供旧版备份页调用。
作者: user-lwl
时间: 2026-11-26 10:40
"""

from typing import List, Optional, Callable, Dict
from pathlib import Path
from datetime import datetime
from core.oracle_manager import OracleManager
from core.command_executor import CommandExecutor
from utils.logger import Logger
from utils.config_manager import ConfigManager


class BackupManager:
    """备份流程编排: 连接数据库、执行 exp/expdp、记录历史"""

    def __init__(self):
        """初始化各子组件与当前备份状态"""
        self.oracle_manager = OracleManager()
        self.command_executor = CommandExecutor()
        self.logger = Logger()
        self.config_manager = ConfigManager()
        self.current_backup_info = None

    def set_output_callback(self, callback: Callable[[str], None]):
        """注册命令标准输出回调

        参数:
            callback: 收到一行输出时调用
        """
        self.command_executor.set_output_callback(callback)

    def set_error_callback(self, callback: Callable[[str], None]):
        """注册命令错误输出回调

        参数:
            callback: 收到一行错误输出时调用
        """
        self.command_executor.set_error_callback(callback)

    def set_completion_callback(self, callback: Callable[[bool, str], None]):
        """注册命令结束回调

        参数:
            callback: 结束时调用, 入参为 (是否成功, 提示信息)
        """
        self.command_executor.set_completion_callback(callback)

    def connect_to_database(self, connection_info: Dict) -> tuple[bool, str]:
        """按连接信息建立数据库连接

        参数:
            connection_info: 含 host/port/sid/username/password 的字典

        返回:
            tuple: (是否成功, 提示信息)
        """
        host = connection_info["host"]
        port = connection_info["port"]
        sid = connection_info["sid"]
        username = connection_info["username"]
        password = connection_info["password"]

        return self.oracle_manager.connect(host, port, sid, username, password)

    def disconnect_database(self):
        """断开当前数据库连接"""
        self.oracle_manager.disconnect()

    def get_available_tables(self, schema: Optional[str] = None) -> tuple[bool, List[str], str]:
        """获取可备份的表列表

        参数:
            schema: 指定 Schema, 为空表示当前用户

        返回:
            tuple: (是否成功, 表名列表, 提示信息)
        """
        return self.oracle_manager.get_tables(schema)

    def get_table_info(self, table_name: str, schema: Optional[str] = None) -> tuple[bool, Dict, str]:
        """获取单表信息（行数、字段）

        参数:
            table_name: 表名
            schema: 所属 Schema

        返回:
            tuple: (是否成功, 表信息字典, 提示信息)
        """
        return self.oracle_manager.get_table_info(table_name, schema)
    
    def perform_backup(self, connection_info: Dict, backup_file: str,
                     tables: Optional[List[str]] = None,
                     use_data_pump: bool = True,
                     directory: str = "DATA_PUMP_DIR") -> tuple[bool, str]:
        """执行一次备份并记录历史

        参数:
            connection_info: 连接信息
            backup_file: 备份文件路径
            tables: 表名列表, None 表示整库
            use_data_pump: True 走 expdp, False 走 exp
            directory: 数据泵使用的目录对象名

        返回:
            tuple: (是否成功, 提示信息)
        """
        try:
            self.current_backup_info = {
                "connection_info": connection_info,
                "backup_file": backup_file,
                "tables": tables,
                "use_data_pump": use_data_pump,
                "directory": directory,
                "start_time": datetime.now().isoformat(),
                "status": "in_progress"
            }
            
            backup_path = Path(backup_file)
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            
            if use_data_pump:
                success = self.command_executor.execute_backup_command(
                    connection_info, backup_file, tables, directory
                )
            else:
                success = self.command_executor.execute_exp_command(
                    connection_info, backup_file, tables
                )
            
            if success:
                self.current_backup_info["status"] = "completed"
                self.current_backup_info["end_time"] = datetime.now().isoformat()
                self.current_backup_info["log_file"] = self.command_executor.get_log_file_path()
                
                self.logger.log_operation("BACKUP", f"Backup completed: {backup_file}")
                
                backup_record = {
                    "id": f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
                    "file": backup_file,
                    "tables": tables,
                    "connection_id": connection_info.get("id", "unknown"),
                    "timestamp": datetime.now().isoformat(),
                    "type": "full" if not tables else "partial",
                    "size": backup_path.stat().st_size if backup_path.exists() else 0,
                    "log_file": self.current_backup_info["log_file"]
                }
                
                self._save_backup_record(backup_record)
                
                return True, "备份完成"
            else:
                self.current_backup_info["status"] = "failed"
                self.current_backup_info["end_time"] = datetime.now().isoformat()
                self.current_backup_info["error"] = "备份命令执行失败"
                
                self.logger.log_operation("BACKUP", f"Backup failed: {backup_file}", "ERROR")
                
                return False, "备份失败"
        
        except Exception as e:
            error_message = f"备份过程异常: {str(e)}"
            self.logger.log_operation("BACKUP", error_message, "ERROR")
            
            if self.current_backup_info:
                self.current_backup_info["status"] = "failed"
                self.current_backup_info["end_time"] = datetime.now().isoformat()
                self.current_backup_info["error"] = str(e)
            
            return False, error_message
    
    def _save_backup_record(self, backup_record: Dict):
        """把一条备份记录写入配置（超出上限时截断）

        参数:
            backup_record: 备份记录字典
        """
        try:
            config = self.config_manager.config
            if "backup_history" not in config:
                config["backup_history"] = []
            
            config["backup_history"].insert(0, backup_record)
            
            max_history = config.get("settings", {}).get("max_backup_history", 100)
            if len(config["backup_history"]) > max_history:
                config["backup_history"] = config["backup_history"][:max_history]
            
            self.config_manager._save_config()
        
        except Exception as e:
            self.logger.log_operation("BACKUP", f"Failed to save backup record: {str(e)}", "ERROR")
    
    def get_backup_history(self, limit: int = 50) -> List[Dict]:
        """读取备份历史（按时间倒序, 最多 limit 条）

        参数:
            limit: 最多返回条数

        返回:
            list: 备份记录列表
        """
        try:
            config = self.config_manager.config
            backup_history = config.get("backup_history", [])
            return backup_history[:limit]
        except Exception as e:
            self.logger.log_operation("BACKUP", f"Failed to get backup history: {str(e)}", "ERROR")
            return []
    
    def cancel_backup(self) -> bool:
        """取消正在执行的备份

        返回:
            bool: 成功发起取消返回 True
        """
        if self.command_executor.is_command_running():
            success = self.command_executor.cancel()
            
            if success and self.current_backup_info:
                self.current_backup_info["status"] = "cancelled"
                self.current_backup_info["end_time"] = datetime.now().isoformat()
                
                self.logger.log_operation("BACKUP", "Backup cancelled by user")
            
            return success
        return False
    
    def is_backup_running(self) -> bool:
        """判断当前是否有备份命令在执行

        返回:
            bool: 正在执行返回 True
        """
        return self.command_executor.is_command_running()

    def get_current_backup_info(self) -> Optional[Dict]:
        """获取本次备份的上下文信息

        返回:
            dict: 备份信息, 未开始时返回 None
        """
        return self.current_backup_info

    def validate_backup_file(self, backup_file: str) -> tuple[bool, str]:
        """校验备份文件路径（后缀、目录可创建、是否已是目录）

        参数:
            backup_file: 备份文件路径

        返回:
            tuple: (是否有效, 提示信息)
        """
        try:
            path = Path(backup_file)
            
            if not path.suffix.lower() in ['.dmp', '.exp', '.bak']:
                return False, "备份文件格式不支持，请使用 .dmp, .exp 或 .bak 格式"
            
            parent_dir = path.parent
            if not parent_dir.exists():
                try:
                    parent_dir.mkdir(parents=True, exist_ok=True)
                except Exception as e:
                    return False, f"无法创建备份目录: {str(e)}"
            
            if path.exists():
                try:
                    if path.is_file():
                        return True, "文件已存在，将被覆盖"
                    else:
                        return False, "指定路径是一个目录，不是文件"
                except Exception:
                    return False, "无法访问指定路径"
            
            return True, "备份文件路径有效"
        
        except Exception as e:
            return False, f"验证备份文件路径失败: {str(e)}"
    
    def get_backup_size(self, backup_file: str) -> tuple[bool, int, str]:
        """获取备份文件大小

        参数:
            backup_file: 备份文件路径

        返回:
            tuple: (是否成功, 字节数, 人类可读大小)
        """
        try:
            path = Path(backup_file)
            
            if not path.exists():
                return False, 0, "备份文件不存在"
            
            if not path.is_file():
                return False, 0, "指定路径不是文件"
            
            size = path.stat().st_size
            size_mb = size / (1024 * 1024)
            
            return True, size, f"{size_mb:.2f} MB"
        
        except Exception as e:
            return False, 0, f"获取文件大小失败: {str(e)}"
    
    def delete_backup_file(self, backup_file: str) -> tuple[bool, str]:
        """删除指定的备份文件

        参数:
            backup_file: 备份文件路径

        返回:
            tuple: (是否成功, 提示信息)

        作者: user-lwl
        时间: 2026-11-26 10:40
        """
        try:
            path = Path(backup_file)
            
            if not path.exists():
                return False, "备份文件不存在"
            
            path.unlink()
            
            self.logger.log_operation("BACKUP", f"Backup file deleted: {backup_file}")
            
            return True, "备份文件已删除"
        
        except Exception as e:
            error_message = f"删除备份文件失败: {str(e)}"
            self.logger.log_operation("BACKUP", error_message, "ERROR")
            return False, error_message
    
    def get_backup_statistics(self) -> Dict:
        """统计备份历史（总数、整库/部分备份数、总大小、成功率）

        返回:
            dict: 统计结果, 字段包括 total_backups、full_backups、partial_backups、
                  total_size_mb、successful_backups、success_rate; 异常时返回空字典

        作者: user-lwl
        时间: 2026-11-26 10:40
        """
        try:
            backup_history = self.get_backup_history()
            
            total_backups = len(backup_history)
            full_backups = sum(1 for b in backup_history if b.get("type") == "full")
            partial_backups = sum(1 for b in backup_history if b.get("type") == "partial")
            
            total_size = sum(b.get("size", 0) for b in backup_history)
            total_size_mb = total_size / (1024 * 1024)
            
            successful_backups = sum(1 for b in backup_history if b.get("status") != "failed")
            
            return {
                "total_backups": total_backups,
                "full_backups": full_backups,
                "partial_backups": partial_backups,
                "total_size_mb": round(total_size_mb, 2),
                "successful_backups": successful_backups,
                "success_rate": round(successful_backups / total_backups * 100, 2) if total_backups > 0 else 0
            }
        
        except Exception as e:
            self.logger.log_operation("BACKUP", f"Failed to get backup statistics: {str(e)}", "ERROR")
            return {}
    
    def cleanup_old_backups(self, days: int = 30) -> tuple[int, str]:
        """清理超过指定天数的备份文件, 并同步更新备份历史

        参数:
            days: 保留天数, 早于该天数的备份文件会被删除

        返回:
            tuple: (删除的文件数量, 提示信息)

        作者: user-lwl
        时间: 2026-11-26 10:40
        """
        try:
            from datetime import timedelta
            
            cutoff_date = datetime.now() - timedelta(days=days)
            backup_history = self.get_backup_history()
            
            deleted_count = 0
            updated_history = []
            
            for backup in backup_history:
                backup_date = datetime.fromisoformat(backup["timestamp"])
                
                if backup_date < cutoff_date:
                    backup_file = backup["file"]
                    try:
                        if Path(backup_file).exists():
                            Path(backup_file).unlink()
                            deleted_count += 1
                    except Exception as e:
                        self.logger.log_operation("BACKUP", f"Failed to delete old backup {backup_file}: {str(e)}", "ERROR")
                else:
                    updated_history.append(backup)
            
            self.config_manager.config["backup_history"] = updated_history
            self.config_manager._save_config()
            
            message = f"清理完成，删除了 {deleted_count} 个超过 {days} 天的备份文件"
            self.logger.log_operation("BACKUP", message)
            
            return deleted_count, message
        
        except Exception as e:
            error_message = f"清理旧备份失败: {str(e)}"
            self.logger.log_operation("BACKUP", error_message, "ERROR")
            return 0, error_message