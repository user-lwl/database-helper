from typing import List, Optional, Callable, Dict
from pathlib import Path
from datetime import datetime
from core.oracle_manager import OracleManager
from core.command_executor import CommandExecutor
from utils.logger import Logger
from utils.config_manager import ConfigManager

class RestoreManager:
    def __init__(self):
        self.oracle_manager = OracleManager()
        self.command_executor = CommandExecutor()
        self.logger = Logger()
        self.config_manager = ConfigManager()
        self.current_restore_info = None
    
    def set_output_callback(self, callback: Callable[[str], None]):
        self.command_executor.set_output_callback(callback)
    
    def set_error_callback(self, callback: Callable[[str], None]):
        self.command_executor.set_error_callback(callback)
    
    def set_completion_callback(self, callback: Callable[[bool, str], None]):
        self.command_executor.set_completion_callback(callback)
    
    def connect_to_database(self, connection_info: Dict) -> tuple[bool, str]:
        host = connection_info["host"]
        port = connection_info["port"]
        sid = connection_info["sid"]
        username = connection_info["username"]
        password = connection_info["password"]
        
        return self.oracle_manager.connect(host, port, sid, username, password)
    
    def disconnect_database(self):
        self.oracle_manager.disconnect()
    
    def get_available_tables(self, schema: Optional[str] = None) -> tuple[bool, List[str], str]:
        return self.oracle_manager.get_tables(schema)
    
    def validate_restore_file(self, restore_file: str) -> tuple[bool, str]:
        try:
            path = Path(restore_file)
            
            if not path.exists():
                return False, "还原文件不存在"
            
            if not path.is_file():
                return False, "指定路径不是文件"
            
            if path.suffix.lower() not in ['.dmp', '.exp', '.bak']:
                return False, "不支持的文件格式，请使用 .dmp, .exp 或 .bak 文件"
            
            if path.stat().st_size == 0:
                return False, "还原文件为空"
            
            return True, "还原文件有效"
        
        except Exception as e:
            return False, f"验证还原文件失败: {str(e)}"
    
    def get_restore_file_info(self, restore_file: str) -> tuple[bool, Dict, str]:
        try:
            path = Path(restore_file)
            
            if not path.exists():
                return False, {}, "还原文件不存在"
            
            file_info = {
                "name": path.name,
                "path": str(path.absolute()),
                "size": path.stat().st_size,
                "size_mb": round(path.stat().st_size / (1024 * 1024), 2),
                "created_time": datetime.fromtimestamp(path.stat().st_ctime).isoformat(),
                "modified_time": datetime.fromtimestamp(path.stat().st_mtime).isoformat(),
                "extension": path.suffix.lower()
            }
            
            return True, file_info, "获取文件信息成功"
        
        except Exception as e:
            return False, {}, f"获取文件信息失败: {str(e)}"
    
    def perform_restore(self, connection_info: Dict, restore_file: str,
                       tables: Optional[List[str]] = None,
                       use_data_pump: bool = True,
                       directory: str = "DATA_PUMP_DIR",
                       table_exists_action: str = "REPLACE") -> tuple[bool, str]:
        try:
            validation_result, validation_message = self.validate_restore_file(restore_file)
            if not validation_result:
                return False, validation_message
            
            self.current_restore_info = {
                "connection_info": connection_info,
                "restore_file": restore_file,
                "tables": tables,
                "use_data_pump": use_data_pump,
                "directory": directory,
                "table_exists_action": table_exists_action,
                "start_time": datetime.now().isoformat(),
                "status": "in_progress"
            }
            
            if use_data_pump:
                success = self.command_executor.execute_restore_command(
                    connection_info, restore_file, tables, directory, table_exists_action
                )
            else:
                success = self.command_executor.execute_imp_command(
                    connection_info, restore_file, tables, ignore_errors=(table_exists_action == "REPLACE")
                )
            
            if success:
                self.current_restore_info["status"] = "completed"
                self.current_restore_info["end_time"] = datetime.now().isoformat()
                self.current_restore_info["log_file"] = self.command_executor.get_log_file_path()
                
                self.logger.log_operation("RESTORE", f"Restore completed: {restore_file}")
                
                restore_record = {
                    "id": f"restore_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
                    "file": restore_file,
                    "tables": tables,
                    "connection_id": connection_info.get("id", "unknown"),
                    "timestamp": datetime.now().isoformat(),
                    "type": "full" if not tables else "partial",
                    "table_exists_action": table_exists_action,
                    "log_file": self.current_restore_info["log_file"]
                }
                
                self._save_restore_record(restore_record)
                
                return True, "还原完成"
            else:
                self.current_restore_info["status"] = "failed"
                self.current_restore_info["end_time"] = datetime.now().isoformat()
                self.current_restore_info["error"] = "还原命令执行失败"
                
                self.logger.log_operation("RESTORE", f"Restore failed: {restore_file}", "ERROR")
                
                return False, "还原失败"
        
        except Exception as e:
            error_message = f"还原过程异常: {str(e)}"
            self.logger.log_operation("RESTORE", error_message, "ERROR")
            
            if self.current_restore_info:
                self.current_restore_info["status"] = "failed"
                self.current_restore_info["end_time"] = datetime.now().isoformat()
                self.current_restore_info["error"] = str(e)
            
            return False, error_message
    
    def _save_restore_record(self, restore_record: Dict):
        try:
            config = self.config_manager.config
            if "restore_history" not in config:
                config["restore_history"] = []
            
            config["restore_history"].insert(0, restore_record)
            
            max_history = config.get("settings", {}).get("max_restore_history", 100)
            if len(config["restore_history"]) > max_history:
                config["restore_history"] = config["restore_history"][:max_history]
            
            self.config_manager._save_config()
        
        except Exception as e:
            self.logger.log_operation("RESTORE", f"Failed to save restore record: {str(e)}", "ERROR")
    
    def get_restore_history(self, limit: int = 50) -> List[Dict]:
        try:
            config = self.config_manager.config
            restore_history = config.get("restore_history", [])
            return restore_history[:limit]
        except Exception as e:
            self.logger.log_operation("RESTORE", f"Failed to get restore history: {str(e)}", "ERROR")
            return []
    
    def cancel_restore(self) -> bool:
        if self.command_executor.is_command_running():
            success = self.command_executor.cancel()
            
            if success and self.current_restore_info:
                self.current_restore_info["status"] = "cancelled"
                self.current_restore_info["end_time"] = datetime.now().isoformat()
                
                self.logger.log_operation("RESTORE", "Restore cancelled by user")
            
            return success
        return False
    
    def is_restore_running(self) -> bool:
        return self.command_executor.is_command_running()
    
    def get_current_restore_info(self) -> Optional[Dict]:
        return self.current_restore_info
    
    def preview_restore(self, connection_info: Dict, restore_file: str,
                       use_data_pump: bool = True) -> tuple[bool, List[str], str]:
        try:
            validation_result, validation_message = self.validate_restore_file(restore_file)
            if not validation_result:
                return False, [], validation_message
            
            if use_data_pump:
                command = f'impdp "{connection_info["username"]}/{connection_info["password"]}@{connection_info["host"]}:{connection_info["port"]}/{connection_info["sid"]}" directory=DATA_PUMP_DIR dumpfile={Path(restore_file).name} sqlfile=preview.sql'
            else:
                command = f'imp "{connection_info["username"]}/{connection_info["password"]}@{connection_info["host"]}:{connection_info["port"]}/{connection_info["sid"]}" file={restore_file} show=y'
            
            self.logger.log_operation("RESTORE", f"Preview restore: {restore_file}")
            
            return True, [], "预览功能需要手动执行命令查看详细内容"
        
        except Exception as e:
            error_message = f"预览还原失败: {str(e)}"
            self.logger.log_operation("RESTORE", error_message, "ERROR")
            return False, [], error_message
    
    def check_table_exists(self, table_name: str, schema: Optional[str] = None) -> tuple[bool, bool, str]:
        if not self.oracle_manager.is_connected():
            return False, False, "数据库未连接"
        
        try:
            cursor = self.oracle_manager.connection.cursor()
            
            if schema:
                query = """
                    SELECT COUNT(*) 
                    FROM all_tables 
                    WHERE owner = :schema AND table_name = :table_name
                """
                cursor.execute(query, {"schema": schema.upper(), "table_name": table_name.upper()})
            else:
                query = """
                    SELECT COUNT(*) 
                    FROM user_tables 
                    WHERE table_name = :table_name
                """
                cursor.execute(query, {"table_name": table_name.upper()})
            
            count = cursor.fetchone()[0]
            cursor.close()
            
            exists = count > 0
            return True, exists, "检查表存在性成功"
        
        except Exception as e:
            error_message = f"检查表存在性失败: {str(e)}"
            self.logger.log_operation("RESTORE", error_message, "ERROR")
            return False, False, error_message
    
    def get_restore_statistics(self) -> Dict:
        try:
            restore_history = self.get_restore_history()
            
            total_restores = len(restore_history)
            full_restores = sum(1 for r in restore_history if r.get("type") == "full")
            partial_restores = sum(1 for r in restore_history if r.get("type") == "partial")
            
            successful_restores = sum(1 for r in restore_history if r.get("status") != "failed")
            
            replace_actions = sum(1 for r in restore_history if r.get("table_exists_action") == "REPLACE")
            skip_actions = sum(1 for r in restore_history if r.get("table_exists_action") == "SKIP")
            append_actions = sum(1 for r in restore_history if r.get("table_exists_action") == "APPEND")
            truncate_actions = sum(1 for r in restore_history if r.get("table_exists_action") == "TRUNCATE")
            
            return {
                "total_restores": total_restores,
                "full_restores": full_restores,
                "partial_restores": partial_restores,
                "successful_restores": successful_restores,
                "success_rate": round(successful_restores / total_restores * 100, 2) if total_restores > 0 else 0,
                "replace_actions": replace_actions,
                "skip_actions": skip_actions,
                "append_actions": append_actions,
                "truncate_actions": truncate_actions
            }
        
        except Exception as e:
            self.logger.log_operation("RESTORE", f"Failed to get restore statistics: {str(e)}", "ERROR")
            return {}
    
    def get_available_restore_actions(self) -> List[Dict]:
        return [
            {
                "value": "REPLACE",
                "name": "替换",
                "description": "删除现有表数据并导入新数据"
            },
            {
                "value": "APPEND",
                "name": "追加",
                "description": "将数据追加到现有表中"
            },
            {
                "value": "TRUNCATE",
                "name": "截断",
                "description": "截断现有表并导入新数据"
            },
            {
                "value": "SKIP",
                "name": "跳过",
                "description": "跳过已存在的表"
            }
        ]
    
    def validate_restore_prerequisites(self, connection_info: Dict, restore_file: str,
                                      tables: Optional[List[str]] = None) -> tuple[bool, List[str], str]:
        warnings = []
        
        try:
            connection_result, connection_message = self.connect_to_database(connection_info)
            if not connection_result:
                return False, [], f"数据库连接失败: {connection_message}"
            
            file_validation_result, file_validation_message = self.validate_restore_file(restore_file)
            if not file_validation_result:
                self.disconnect_database()
                return False, [], file_validation_message
            
            if tables:
                for table in tables:
                    exists_result, table_exists, exists_message = self.check_table_exists(table)
                    if exists_result and table_exists:
                        warnings.append(f"表 {table} 已存在，还原时将根据设置处理")
            
            self.disconnect_database()
            
            if warnings:
                return True, warnings, "验证通过，但存在警告"
            else:
                return True, [], "验证通过"
        
        except Exception as e:
            self.disconnect_database()
            error_message = f"验证还原前提条件失败: {str(e)}"
            self.logger.log_operation("RESTORE", error_message, "ERROR")
            return False, [], error_message