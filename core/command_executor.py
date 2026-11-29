# -*- coding: utf-8 -*-
"""
外部命令执行器
负责调用 exp/expdp/imp/impdp 等命令行工具, 实时回传标准输出与错误输出,
并支持超长任务的取消。命令行中的密码在日志与界面中统一打码。
作者: user-lwl
时间: 2026-11-26 10:40
"""

import subprocess
import threading
import os
import re
import signal
import locale
from typing import Callable, Optional, List
from pathlib import Path
from datetime import datetime
from utils.logger import Logger

# 外部命令输出的解码方式
# expdp/impdp/imp 在 Windows 上按系统 ANSI 代码页（中文为 CP936）输出,
# 不能跟随 Python 的 UTF-8 模式, 否则中文全变乱码, 后续日志解析会失效
COMMAND_ENCODING = 'mbcs' if os.name == 'nt' else (locale.getpreferredencoding(False) or 'utf-8')


def tool_log_path(dump_path, suffix='.log', category='backup'):
    """生成 exp/imp 工具日志的统一存放路径（log 分类子目录下）

    imp/exp 的 log 参数原本与 dmp 同目录, dmp 所在目录可能没有写权限
    （如光盘、共享盘）, 且日志散落各处不好找; 统一收到 log 分类子目录:
    备份(exp)放 log/backup/, 还原(imp)放 log/restore/,
    命名加时间戳避免同名 dmp 的日志互相覆盖。

    参数:
        dump_path: dmp 文件路径（仅取文件名命名日志）
        suffix: 日志扩展名
        category: 分类子目录（'backup'/'restore'）

    返回:
        str: 日志文件绝对路径

    作者: user-lwl
    时间: 2026-11-28 16:30
    """
    from config import get_log_dir
    log_dir = Path(get_log_dir(category))
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        # log 目录建不了时退回 dmp 同目录, 保证命令不因日志路径失败
        return str(Path(dump_path).with_suffix(suffix))
    stem = Path(dump_path).stem or 'dbhelper'
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    return str(log_dir / f'{stem}{suffix.replace(".", "_")}_{timestamp}{suffix}')


class CommandExecutor:
    """命令行工具执行器（同一实例同时只允许一个命令）"""

    def __init__(self):
        """初始化执行器状态与回调占位"""
        self.process = None
        self.is_running = False
        self.logger = Logger()
        self.output_callback = None
        self.error_callback = None
        self.completion_callback = None
        self.log_file = None

    @staticmethod
    def tool_command(name):
        """生成工具的命令片段（优先使用探测到的绝对路径）

        直接写 expdp/imp 依赖 PATH, 多版本客户端并存时容易用错版本,
        因此优先用 core.oracle_tools 探测到的绝对路径, 并加引号避免空格问题。

        参数:
            name: 工具名（exp / imp / expdp / impdp）

        返回:
            str: 可直接拼进命令行的工具片段

        作者: user-lwl
        时间: 2026-11-27 09:04
        """
        try:
            from core import oracle_tools
            path = oracle_tools.tool_path(name)
        except Exception:
            path = ''
        return f'"{path}"' if path else name

    @staticmethod
    def mask_command(command):
        """隐藏命令行中的数据库密码

        expdp/impdp 的连接串形如 "user/password@host:port/sid",
        直接打到界面和日志文件里会泄露密码, 统一替换成 ******。

        参数:
            command: 原始命令行

        返回:
            str: 密码已打码的命令行

        作者: user-lwl
        时间: 2026-11-24 23:40
        """
        return re.sub(r'("[^"/]*)/[^"@]*@', r'\1/******@', str(command))

    def set_output_callback(self, callback: Callable[[str], None]):
        """注册标准输出回调

        参数:
            callback: 收到一行输出时调用, 入参为该行文本
        """
        self.output_callback = callback

    def set_error_callback(self, callback: Callable[[str], None]):
        """注册错误输出回调

        参数:
            callback: 收到一行错误输出时调用, 入参为该行文本
        """
        self.error_callback = callback

    def set_completion_callback(self, callback: Callable[[bool, str], None]):
        """注册执行结束回调

        参数:
            callback: 执行结束时调用, 入参为 (是否成功, 提示信息)
        """
        self.completion_callback = callback

    def execute_command(self, command: str, working_dir: Optional[str] = None,
                       save_log: bool = True, log_filename: Optional[str] = None) -> bool:
        """同步执行一条外部命令, 期间逐行回传输出

        参数:
            command: 完整命令行（密码会被打码后再展示）
            working_dir: 命令工作目录, None 表示当前目录
            save_log: 是否把输出另存为日志文件
            log_filename: 指定日志文件路径, None 表示自动按时间命名

        返回:
            bool: 进程退出码为 0 时返回 True
        """
        if self.is_running:
            self.logger.log_operation("COMMAND", "Command already running", "ERROR")
            return False
        
        try:
            self.is_running = True
            
            if save_log:
                if log_filename:
                    self.log_file = Path(log_filename)
                else:
                    # 外部命令输出统一放 log/command/ 分类子目录（绝对路径, 不随工作目录变化）
                    from config import get_log_dir
                    log_dir = Path(get_log_dir('command'))
                    log_dir.mkdir(parents=True, exist_ok=True)
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    self.log_file = log_dir / f"command_{timestamp}.log"
            
            # 日志与界面都只输出打码后的命令, 避免密码泄露
            self.logger.log_operation("COMMAND", f"Executing: {self.mask_command(command)}")
            
            if self.output_callback:
                self.output_callback(f"执行命令: {self.mask_command(command)}\n")
            
            self.process = subprocess.Popen(
                command,
                shell=True,
                # 标准输入接到空设备: exp/imp 认证失败时会交互式追问用户名,
                # 没有控制台时会一直等待导致任务挂死, 给 EOF 让它直接退出
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=working_dir,
                bufsize=1,
                universal_newlines=True,
                # 固定按系统代码页解码, 不随 Python 的 UTF-8 模式变化;
                # 个别不可解码字符直接替换, 避免读取线程异常中断
                encoding=COMMAND_ENCODING,
                errors='replace'
            )
            
            output_thread = threading.Thread(target=self._read_output, daemon=True)
            error_thread = threading.Thread(target=self._read_error, daemon=True)
            
            output_thread.start()
            error_thread.start()
            
            output_thread.join()
            error_thread.join()
            
            return_code = self.process.wait()
            
            if return_code == 0:
                success_message = "命令执行成功"
                self.logger.log_operation("COMMAND", success_message)
                if self.completion_callback:
                    self.completion_callback(True, success_message)
                return True
            else:
                error_message = f"命令执行失败，返回码: {return_code}"
                self.logger.log_operation("COMMAND", error_message, "ERROR")
                if self.completion_callback:
                    self.completion_callback(False, error_message)
                return False
        
        except Exception as e:
            error_message = f"命令执行异常: {str(e)}"
            self.logger.log_operation("COMMAND", error_message, "ERROR")
            if self.error_callback:
                self.error_callback(error_message + "\n")
            if self.completion_callback:
                self.completion_callback(False, error_message)
            return False
        
        finally:
            self.is_running = False
            self.process = None
    
    def _read_output(self):
        """读取标准输出线程: 逐行写日志、追加到日志文件并回调界面"""
        if self.process:
            try:
                for line in iter(self.process.stdout.readline, ''):
                    if line:
                        line = line.rstrip()
                        self.logger.log_operation("COMMAND_OUTPUT", line)
                        
                        if self.log_file:
                            with open(self.log_file, 'a', encoding='utf-8') as f:
                                f.write(line + '\n')
                        
                        if self.output_callback:
                            self.output_callback(line + '\n')
            except Exception as e:
                error_message = f"读取输出异常: {str(e)}"
                self.logger.log_operation("COMMAND", error_message, "ERROR")
    
    def _read_error(self):
        """读取错误输出线程: 逐行记录 [ERROR] 日志并回调界面"""
        if self.process:
            try:
                for line in iter(self.process.stderr.readline, ''):
                    if line:
                        line = line.rstrip()
                        self.logger.log_operation("COMMAND_ERROR", line, "ERROR")
                        
                        if self.log_file:
                            with open(self.log_file, 'a', encoding='utf-8') as f:
                                f.write(f"[ERROR] {line}\n")
                        
                        if self.error_callback:
                            self.error_callback(line + '\n')
            except Exception as e:
                error_message = f"读取错误输出异常: {str(e)}"
                self.logger.log_operation("COMMAND", error_message, "ERROR")
    
    def cancel(self):
        """终止正在执行的命令

        返回:
            bool: 成功发起终止返回 True, 无运行中命令返回 False
        """
        if self.process and self.is_running:
            try:
                if os.name == 'nt':
                    self.process.terminate()
                else:
                    self.process.send_signal(signal.SIGTERM)
                
                self.logger.log_operation("COMMAND", "Command cancelled")
                
                if self.output_callback:
                    self.output_callback("命令已取消\n")
                
                return True
            except Exception as e:
                error_message = f"取消命令失败: {str(e)}"
                self.logger.log_operation("COMMAND", error_message, "ERROR")
                return False
        return False
    
    def is_command_running(self) -> bool:
        """判断当前是否有命令在执行

        返回:
            bool: 正在执行返回 True
        """
        return self.is_running and self.process is not None

    def get_log_file_path(self) -> Optional[str]:
        """获取本次命令的日志文件路径

        返回:
            str: 日志文件路径, 未生成日志时返回 None
        """
        return str(self.log_file) if self.log_file else None
    
    def execute_backup_command(self, connection_info: dict, backup_file: str, 
                              tables: Optional[List[str]] = None,
                              directory: str = "DATA_PUMP_DIR",
                              dump_name: Optional[str] = None,
                              schemas: Optional[str] = None) -> bool:
        """执行数据泵备份（expdp）

        参数:
            connection_info: 连接信息（username/password/host/port/sid）
            backup_file: 本地 dmp 路径（仅用于确定默认文件名）
            tables: 表名列表（None 表示整库）
            directory: 目录对象名
            dump_name: 服务器端 dump 文件名（None 表示取 backup_file 的文件名）
                       文件名必须是 ASCII, 否则 Oracle 11g 可能报 ORA-31640
            schemas: 要导出的 Schema（执行账号与业务用户不同时必须指定）

        返回:
            bool: 命令是否执行成功

        作者: user-lwl
        时间: 2026-11-24 23:55
        """
        try:
            username = connection_info["username"]
            password = connection_info["password"]
            host = connection_info["host"]
            port = connection_info["port"]
            sid = connection_info["sid"]
            
            connect_string = f"{username}/{password}@{host}:{port}/{sid}"
            name = dump_name or Path(backup_file).name
            
            command_parts = [
                self.tool_command('expdp'),
                f'"{connect_string}"',
                f"directory={directory}",
                f"dumpfile={name}",
                # 服务器端不再写日志文件（会落在目录对象指向的目录）,
                # 过程输出统一由程序收集后存到本机 log 文件夹
                "nologfile=y"
            ]
            
            if schemas:
                command_parts.append(f"schemas={schemas}")
            
            if tables:
                tables_str = ",".join(tables)
                command_parts.append(f"tables={tables_str}")
            
            command = " ".join(command_parts)
            
            backup_dir = Path(backup_file).parent
            backup_dir.mkdir(parents=True, exist_ok=True)
            
            return self.execute_command(command, save_log=True)
        
        except Exception as e:
            error_message = f"构建备份命令失败: {str(e)}"
            self.logger.log_operation("BACKUP", error_message, "ERROR")
            if self.error_callback:
                self.error_callback(error_message + "\n")
            return False
    
    def execute_restore_command(self, connection_info: dict, backup_file: str,
                               tables: Optional[List[str]] = None,
                               directory: str = "DATA_PUMP_DIR",
                               table_exists_action: str = "REPLACE",
                               remap_schema: Optional[str] = None,
                               dump_name: Optional[str] = None) -> bool:
        """执行数据泵还原（impdp）

        参数:
            connection_info: 连接信息（username/password/host/port/sid）
            backup_file: 服务器端 dmp 路径（仅用于确定默认文件名）
            tables: 表名列表（None 表示按 dump 内容导入）
            directory: 目录对象名
            table_exists_action: 表已存在时的处理方式
            remap_schema: 用户映射（原用户:目标用户）
            dump_name: 服务器端 dump 文件名（None 表示取 backup_file 的文件名）

        返回:
            bool: 命令是否执行成功

        作者: user-lwl
        时间: 2026-11-24 23:40
        """
        try:
            username = connection_info["username"]
            password = connection_info["password"]
            host = connection_info["host"]
            port = connection_info["port"]
            sid = connection_info["sid"]
            
            connect_string = f"{username}/{password}@{host}:{port}/{sid}"
            name = dump_name or Path(backup_file).name

            command_parts = [
                self.tool_command('impdp'),
                f'"{connect_string}"',
                f"directory={directory}",
                f"dumpfile={name}",
                # 服务器端不再写日志文件（会落在 dmp 所在目录）,
                # 过程输出统一由程序收集后存到本机 log 文件夹
                "nologfile=y",
                f"table_exists_action={table_exists_action}"
            ]

            # 把 dump 里的原用户重映射到目标用户（源:目标）
            if remap_schema:
                command_parts.append(f"remap_schema={remap_schema}")
            
            if tables:
                tables_str = ",".join(tables)
                command_parts.append(f"tables={tables_str}")
            
            command = " ".join(command_parts)
            
            return self.execute_command(command, save_log=True)
        
        except Exception as e:
            error_message = f"构建还原命令失败: {str(e)}"
            self.logger.log_operation("RESTORE", error_message, "ERROR")
            if self.error_callback:
                self.error_callback(error_message + "\n")
            return False
    
    def execute_exp_command(self, connection_info: dict, backup_file: str,
                           tables: Optional[List[str]] = None,
                           owner: Optional[str] = None) -> bool:
        """执行经典导出（exp）, 文件直接写到本机路径

        exp 是客户端工具: 数据经 SQL*Net 拉到本机后写盘, 不需要目录对象,
        也不需要 SSH, 因此远程数据库同样可用。OWNER 与 TABLES 属于互斥的
        导出模式, 有 TABLES 时由调用方用 库名.表名 限定。

        参数:
            connection_info: 连接信息（username/password/host/port/sid）
            backup_file: 本地导出的 dmp 路径
            tables: 表名列表（None 表示按 owner 导出整个用户）
            owner: 要导出的用户名（tables 为空时生效）

        返回:
            bool: 命令是否执行成功

        作者: user-lwl
        时间: 2026-11-27 09:04
        """
        try:
            username = connection_info["username"]
            password = connection_info["password"]
            host = connection_info["host"]
            port = connection_info["port"]
            sid = connection_info["sid"]

            connect_string = f"{username}/{password}@{host}:{port}/{sid}"

            # 日志统一放到程序 log 文件夹: dmp 所在目录可能没有写权限,
            # 且日志散落在备份目录不好管理
            log_file = tool_log_path(backup_file)

            command_parts = [
                self.tool_command('exp'),
                f'"{connect_string}"',
                f'file="{backup_file}"',
                f'log="{log_file}"',
                # 一致性导出, 保证多表数据来自同一时间点
                "consistent=y",
                # 必须跳过统计信息: 低版本客户端 exp(如 11.2) 导出高版本库(如 19c) 时,
                # 统计信息相关字典表的列结构已经变化, 导出统计信息阶段会报
                # ORA-00904 / ORA-01467 等错误, 导致个别表直接导出失败;
                # statistics=none 只导数据与结构, 不导统计信息, 可完全规避该问题,
                # 同时省掉统计信息导出时间。导入后需要时再重新收集统计信息即可。
                "statistics=none",
                "indexes=y",
                "constraints=y",
                "grants=y",
                "triggers=y",
            ]

            if tables:
                tables_str = ",".join(tables)
                command_parts.append(f"tables=({tables_str})")
            elif owner:
                command_parts.append(f"owner={owner}")

            command = " ".join(command_parts)

            backup_dir = Path(backup_file).parent
            backup_dir.mkdir(parents=True, exist_ok=True)

            return self.execute_command(command, save_log=True)

        except Exception as e:
            error_message = f"构建exp命令失败: {str(e)}"
            self.logger.log_operation("BACKUP", error_message, "ERROR")
            if self.error_callback:
                self.error_callback(error_message + "\n")
            return False
    
    def execute_import_command(self, connection_info: dict, dump_file: str,
                               from_user: Optional[str] = None,
                               to_user: Optional[str] = None,
                               tables: Optional[List[str]] = None) -> bool:
        """导入经典 exp 导出的 dump 文件（imp）

        imp 是客户端工具, 直接按本地路径读取 dump, 不需要 Oracle 目录对象,
        所以用 exp 生成的备份文件走这条路径（impdp 只认 expdp 生成的格式）。

        参数:
            connection_info: 连接信息（username/password/host/port/sid）
            dump_file: 本地 dump 文件路径
            from_user: dump 中的原用户名（None 表示按连接用户）
            to_user: 目标用户名（None 表示导入到原用户）
            tables: 表名列表（None 表示全部）

        返回:
            bool: 命令是否执行成功

        作者: user-lwl
        时间: 2026-11-24 23:55
        """
        try:
            username = connection_info["username"]
            password = connection_info["password"]
            host = connection_info["host"]
            port = connection_info["port"]
            sid = connection_info["sid"]

            connect_string = f"{username}/{password}@{host}:{port}/{sid}"

            # 还原日志放 log/restore/ 分类子目录
            log_file = tool_log_path(dump_file, category='restore')
            command_parts = [
                self.tool_command('imp'),
                f'"{connect_string}"',
                f'file="{dump_file}"',
                f'log="{log_file}"',
                # 已存在的表跳过建表继续导数据, 每张表提交一次避免大事务
                "ignore=y",
                "commit=y",
                "buffer=10485760",
                # 不导入统计信息: 与 exp 端的 statistics=none 保持对称。本工具导出的
                # dump 本就不含统计信息, 加上无任何损失; 而导入外部 dump(尤其低版本
                # 客户端 imp 向高版本库导入) 时, 沿用 dump 里的统计信息可能因系统表
                # 结构差异报 ORA-00904 等错误, 跳过可规避。导入完成后建议重新收集。
                "statistics=none",
            ]

            if from_user:
                command_parts.append(f"fromuser={from_user}")
            if to_user:
                command_parts.append(f"touser={to_user}")
            if tables:
                command_parts.append("tables=(" + ",".join(tables) + ")")

            command = " ".join(command_parts)
            return self.execute_command(command, save_log=True)

        except Exception as e:
            error_message = f"构建 imp 命令失败: {str(e)}"
            self.logger.log_operation("RESTORE", error_message, "ERROR")
            if self.error_callback:
                self.error_callback(error_message + "\n")
            return False

    def execute_imp_command(self, connection_info: dict, backup_file: str,
                           tables: Optional[List[str]] = None,
                           ignore_errors: bool = True) -> bool:
        """执行经典导入（imp）, 读取本地 dump 文件

        参数:
            connection_info: 连接信息（username/password/host/port/sid）
            backup_file: 本地 dump 文件路径
            tables: 表名列表（None 表示全部）
            ignore_errors: 是否加 ignore=y 跳过已存在对象

        返回:
            bool: 命令是否执行成功
        """
        try:
            username = connection_info["username"]
            password = connection_info["password"]
            host = connection_info["host"]
            port = connection_info["port"]
            sid = connection_info["sid"]
            
            connect_string = f"{username}/{password}@{host}:{port}/{sid}"
            
            command_parts = [
                self.tool_command('imp'),
                f'"{connect_string}"',
                f'file="{backup_file}"',
                # 还原日志统一放 log/restore/ 分类子目录
                f'log="{tool_log_path(backup_file, category="restore")}"',
                # 不导入统计信息: 与 exp 端的 statistics=none 对称, 避免低版本
                # 客户端向高版本库导入统计信息时报 ORA-00904 等错误
                "statistics=none"
            ]
            
            if ignore_errors:
                command_parts.append("ignore=y")
            
            if tables:
                tables_str = ",".join(tables)
                command_parts.append(f"tables=({tables_str})")
            
            command = " ".join(command_parts)
            
            return self.execute_command(command, save_log=True)
        
        except Exception as e:
            error_message = f"构建imp命令失败: {str(e)}"
            self.logger.log_operation("RESTORE", error_message, "ERROR")
            if self.error_callback:
                self.error_callback(error_message + "\n")
            return False