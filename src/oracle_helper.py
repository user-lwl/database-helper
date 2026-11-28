import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import subprocess
import os
import sys
import threading
import re

def get_app_path():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    else:
        return os.path.dirname(os.path.abspath(__file__))

def add_copyright_info(parent, y_offset=5):
    import webbrowser
    
    def open_link(event):
        webbrowser.open("https://www.user-lwl.cn/")
    
    copyright_label = ttk.Label(parent, text="author: user-lwl", 
                                foreground="blue", cursor="hand2",
                                font=('Arial', 9, 'underline'))
    copyright_label.pack(side='bottom', pady=(0, y_offset))
    copyright_label.bind("<Button-1>", open_link)

class DBConnection:
    def __init__(self):
        self.service = ""
        self.username = ""
        self.password = ""
        self.version = ""
        self.major_version = 0

class OracleHelperApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Oracle数据库备份还原工具")
        self.root.geometry("800x620")
        
        self.conn = DBConnection()
        
        self.create_menu()
        
        # 先添加版权信息，再添加主框架，确保版权信息在底部
        add_copyright_info(self.root)
        self.create_main_frame()
    
    def create_menu(self):
        menubar = tk.Menu(self.root)
        
        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="连接数据库", command=self.show_connect_dialog)
        file_menu.add_command(label="更改连接", command=self.change_connection)
        file_menu.add_separator()
        file_menu.add_command(label="备份", command=self.show_backup_dialog)
        file_menu.add_command(label="导入", command=self.show_import_dialog)
        file_menu.add_command(label="创建用户", command=self.show_create_user_dialog)
        file_menu.add_separator()
        file_menu.add_command(label="退出", command=self.root.quit)
        menubar.add_cascade(label="文件", menu=file_menu)
        
        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="关于", command=self.show_about)
        menubar.add_cascade(label="帮助", menu=help_menu)
        
        self.root.config(menu=menubar)
    
    def create_main_frame(self):
        self.main_frame = ttk.Frame(self.root)
        self.main_frame.pack(fill=tk.BOTH, expand=True)
        
        self.status_label = ttk.Label(self.main_frame, text="请通过\"文件->连接数据库\"连接到Oracle数据库", 
                                      font=('Arial', 12))
        self.status_label.place(relx=0.5, rely=0.5, anchor='center')
        
        self.sql_panel = None
    
    def show_sql_panel(self):
        if self.sql_panel:
            return
        
        self.status_label.place_forget()
        
        self.sql_panel = ttk.Frame(self.main_frame)
        self.sql_panel.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        ttk.Label(self.sql_panel, text="SQL语句:", font=('Arial', 10)).pack(anchor='w')
        
        self.sql_text = tk.Text(self.sql_panel, height=10, font=('Consolas', 10))
        self.sql_text.pack(fill=tk.X, pady=(0, 5))
        
        button_frame = ttk.Frame(self.sql_panel)
        button_frame.pack(fill=tk.X, pady=(0, 5))
        
        ttk.Button(button_frame, text="执行", command=self.execute_sql).pack(side='left', padx=5)
        ttk.Button(button_frame, text="清除", command=self.clear_result).pack(side='right', padx=5)
        
        ttk.Label(self.sql_panel, text="执行结果:", font=('Arial', 10)).pack(anchor='w')
        
        self.result_text = tk.Text(self.sql_panel, height=20, font=('Consolas', 10), state='disabled')
        self.result_text.pack(fill=tk.BOTH, expand=True)
        
        self.result_scrollbar = ttk.Scrollbar(self.sql_panel, orient="vertical", command=self.result_text.yview)
        self.result_scrollbar.pack(side='right', fill='y')
        self.result_text.config(yscrollcommand=self.result_scrollbar.set)
        
        self.result_message = ttk.Label(self.sql_panel, text="", font=('Consolas', 10), wraplength=800)
        self.result_message.pack(fill=tk.X, pady=(5, 0))
        
        self.result_message.config(text=f"已连接到: {self.conn.username}@{self.conn.service}\n数据库版本: {self.conn.version}")
    
    def hide_sql_panel(self):
        if self.sql_panel:
            self.sql_panel.destroy()
            self.sql_panel = None
        
        self.status_label.config(text="请通过\"文件->连接数据库\"连接到Oracle数据库")
        self.status_label.place(relx=0.5, rely=0.5, anchor='center')
    
    def clear_result(self):
        self.result_text.config(state='normal')
        self.result_text.delete(1.0, tk.END)
        self.result_text.config(state='disabled')
    
    def execute_sql(self):
        sql = self.sql_text.get(1.0, tk.END).strip()
        if not sql:
            messagebox.showwarning("提示", "请输入SQL语句")
            return
        
        thread = threading.Thread(target=self._execute_sql_thread, args=(sql,))
        thread.daemon = True
        thread.start()
    
    def _execute_sql_thread(self, sql):
        result = self.execute_oracle_command(sql)
        self.root.after(0, self._execute_done, result)
    
    def _execute_done(self, result):
        success, output = result
        
        self.result_text.config(state='normal')
        self.result_text.delete(1.0, tk.END)
        
        if success:
            self.result_text.insert(tk.END, output)
        else:
            self.result_text.insert(tk.END, f"执行失败:\n{output}")
        
        self.result_text.config(state='disabled')
    
    def execute_oracle_command(self, sql):
        import tempfile
        
        temp_dir = tempfile.gettempdir()
        sql_file = os.path.join(temp_dir, f"sql_exec_{os.getpid()}.sql")
        
        try:
            with open(sql_file, "w") as f:
                f.write(f"SET LINESIZE 2000\nSET PAGESIZE 50000\nSET COLSEP '|'\nSET TRIMSPOOL ON\nSET HEADING ON\n{sql}\nEXIT;\n")
            
            cmd = f"sqlplus -S {self.conn.username}/{self.conn.password}@{self.conn.service} @{sql_file}"
            
            result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=60)
            output = result.stdout + result.stderr
            
            os.remove(sql_file)
            
            if result.returncode != 0:
                if "ORA-" in output:
                    return (False, output)
                return (False, f"命令执行失败，返回码: {result.returncode}")
            
            lines = output.split('\n')
            sql_upper = sql.strip().upper()
            
            if sql_upper.startswith(('SELECT', 'WITH')):
                data_lines = []
                for line in lines:
                    line = line.strip()
                    if not line:
                        continue
                    if line.startswith("SQL>"):
                        continue
                    if "COLSEP" in line or "LINESIZE" in line or "PAGESIZE" in line or "TRIMSPOOL" in line or "HEADING" in line:
                        continue
                    if "已选择" in line or "rows selected" in line.lower():
                        continue
                    data_lines.append(line)
                
                if not data_lines:
                    return (True, "查询结果为空")
                
                if '|' in data_lines[0]:
                    header = data_lines[0]
                    data_rows = data_lines[1:]
                    
                    columns = [col.strip() for col in header.split('|')]
                    
                    max_widths = []
                    for i, col in enumerate(columns):
                        max_len = len(col)
                        for row in data_rows:
                            vals = row.split('|')
                            if i < len(vals):
                                val = vals[i].strip()
                                max_len = max(max_len, len(val))
                        max_widths.append(max_len + 2)
                    
                    result_lines = []
                    header_line = "|".join(f"{col:{max_widths[i]}}" for i, col in enumerate(columns))
                    result_lines.append(header_line)
                    result_lines.append("-" * len(header_line))
                    
                    for row in data_rows:
                        vals = row.split('|')
                        line_parts = []
                        for i, col in enumerate(columns):
                            if i < len(vals):
                                val = vals[i].strip()
                            else:
                                val = ""
                            line_parts.append(f"{val:{max_widths[i]}}")
                        result_lines.append("|".join(line_parts))
                    
                    result_lines.append(f"\n共 {len(data_rows)} 条记录")
                    return (True, "\n".join(result_lines))
                else:
                    return (True, "\n".join(data_lines))
            else:
                clean_lines = []
                for line in lines:
                    line = line.strip()
                    if not line:
                        continue
                    if line.startswith("SQL>"):
                        continue
                    if "COLSEP" in line or "LINESIZE" in line or "PAGESIZE" in line or "TRIMSPOOL" in line or "HEADING" in line:
                        continue
                    if "已选择" in line or "rows selected" in line.lower():
                        continue
                    clean_lines.append(line)
                
                row_count = None
                for line in clean_lines:
                    import re
                    match = re.search(r'(\d+)\s*行', line)
                    if match:
                        row_count = int(match.group(1))
                        break
                
                if "已创建" in output or "created" in output.lower():
                    return (True, "执行成功")
                elif "已删除" in output or "dropped" in output.lower():
                    return (True, "执行成功")
                elif "已更新" in output or "updated" in output.lower():
                    if row_count is not None:
                        return (True, f"执行成功，共更新 {row_count} 条记录")
                    return (True, "执行成功")
                elif "已插入" in output or "inserted" in output.lower():
                    if row_count is not None:
                        return (True, f"执行成功，共插入 {row_count} 条记录")
                    return (True, "执行成功")
                elif "PL/SQL procedure successfully completed" in output:
                    return (True, "执行成功")
                elif "Commit complete" in output:
                    return (True, "执行成功")
                elif "Rollback complete" in output:
                    return (True, "执行成功")
                
                if row_count is not None:
                    if sql_upper.startswith('INSERT'):
                        return (True, f"执行成功，共插入 {row_count} 条记录")
                    elif sql_upper.startswith('UPDATE'):
                        return (True, f"执行成功，共更新 {row_count} 条记录")
                    elif sql_upper.startswith('DELETE'):
                        return (True, f"执行成功，共删除 {row_count} 条记录")
                
                if clean_lines:
                    return (True, "\n".join(clean_lines))
                return (True, "执行成功")
                    
        except subprocess.TimeoutExpired:
            try:
                os.remove(sql_file)
            except:
                pass
            return (False, "SQL执行超时")
        except Exception as e:
            try:
                os.remove(sql_file)
            except:
                pass
            return (False, str(e))
    
    def commit_transaction(self):
        self.append_result("SQL> COMMIT;\n")
        thread = threading.Thread(target=self._commit_thread)
        thread.daemon = True
        thread.start()
    
    def _commit_thread(self):
        result = self.execute_sqlplus_command("COMMIT;")
        self.root.after(0, self._commit_done, result)
    
    def _commit_done(self, result):
        success, output = result
        if success:
            self.append_result("事务已提交\n")
        else:
            self.append_result(f"提交失败: {output}\n")
    
    def rollback_transaction(self):
        if not messagebox.askyesno("确认", "确定要回滚当前事务吗？"):
            return
        
        self.append_result("SQL> ROLLBACK;\n")
        thread = threading.Thread(target=self._rollback_thread)
        thread.daemon = True
        thread.start()
    
    def _rollback_thread(self):
        result = self.execute_sqlplus_command("ROLLBACK;")
        self.root.after(0, self._rollback_done, result)
    
    def _rollback_done(self, result):
        success, output = result
        if success:
            self.append_result("事务已回滚\n")
        else:
            self.append_result(f"回滚失败: {output}\n")
    
    def execute_sqlplus_command(self, sql):
        import tempfile
        
        temp_dir = tempfile.gettempdir()
        sql_file = os.path.join(temp_dir, f"sql_exec_{os.getpid()}.sql")
        
        try:
            with open(sql_file, "w") as f:
                f.write(f"{sql}\nEXIT;\n")
            
            cmd = f"sqlplus -S {self.conn.username}/{self.conn.password}@{self.conn.service} @{sql_file}"
            
            try:
                result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=60)
                output = result.stdout + result.stderr
                
                if result.returncode == 0 or ("PL/SQL procedure successfully completed" in output):
                    lines = output.split('\n')
                    clean_lines = []
                    for line in lines:
                        line = line.strip()
                        if line and line != "SQL>" and not line.startswith("----------"):
                            clean_lines.append(line)
                    
                    clean_output = '\n'.join(clean_lines)
                    return (True, clean_output)
                else:
                    return (False, output)
                    
            except subprocess.TimeoutExpired:
                return (False, "SQL执行超时（60秒）")
                
        except Exception as e:
            return (False, str(e))
        finally:
            try:
                os.remove(sql_file)
            except:
                pass
    
    def show_connect_dialog(self):
        dialog = ConnectDialog(self.root, self.conn)
        self.root.wait_window(dialog.top)
        if self.conn.username:
            self.show_sql_panel()
    
    def show_backup_dialog(self):
        if not self.conn.username:
            messagebox.showwarning("提示", "请先连接数据库")
            return
        dialog = BackupDialog(self.root, self.conn)
        self.root.wait_window(dialog.top)
    
    def show_import_dialog(self):
        if not self.conn.username:
            messagebox.showwarning("提示", "请先连接数据库")
            return
        dialog = ImportDialog(self.root, self, self.conn)
        self.root.wait_window(dialog.top)
    
    def show_about(self):
        messagebox.showinfo("关于", "Oracle数据库备份还原工具\n版本 1.1\n支持Oracle 10g及以上版本")
    
    def change_connection(self):
        if not self.conn.username:
            messagebox.showwarning("提示", "请先连接数据库")
            return
        
        if messagebox.askyesno("确认", "确定要断开当前连接并重新连接吗？"):
            self.hide_sql_panel()
            self.conn.service = ""
            self.conn.username = ""
            self.conn.password = ""
            self.conn.version = ""
            self.conn.major_version = 0
            self.show_connect_dialog()
    
    def show_create_user_dialog(self):
        if not self.conn.username:
            messagebox.showwarning("提示", "请先连接数据库")
            return
        
        if not self.check_create_user_privilege():
            messagebox.showwarning("权限不足", "当前用户没有创建用户的权限，请使用SYSTEM、SYS等管理员用户连接。")
            return
        
        dialog = CreateUserDialog(self.root, self.conn)
        self.root.wait_window(dialog.top)
    
    def check_create_user_privilege(self):
        import tempfile
        
        temp_dir = tempfile.gettempdir()
        sql_file = os.path.join(temp_dir, f"check_priv_{os.getpid()}.sql")
        
        try:
            with open(sql_file, "w") as f:
                f.write("SELECT COUNT(*) FROM session_privs WHERE privilege = 'CREATE USER';\nEXIT;\n")
            
            cmd = f"sqlplus -S {self.conn.username}/{self.conn.password}@{self.conn.service} @{sql_file}"
            
            result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=30)
            output = result.stdout + result.stderr
            
            lines = output.split("\n")
            for line in lines:
                line = line.strip()
                if line.isdigit() and int(line) > 0:
                    os.remove(sql_file)
                    return True
            
            os.remove(sql_file)
            return False
        except:
            try:
                os.remove(sql_file)
            except:
                pass
            return False

def analyze_connection_error(output, timeout=False):
    if timeout:
        return ("连接超时", 
                "连接数据库超时，可能的原因：\n"
                "1. 网络不通或防火墙阻止连接\n"
                "2. 数据库服务未启动\n"
                "3. 服务名配置错误\n"
                "4. 数据库服务器无响应\n\n"
                "建议检查：\n"
                "- ping数据库服务器IP\n"
                "- 检查监听是否启动(lsnrctl status)\n"
                "- 检查tnsnames.ora配置")
    
    error_patterns = [
        ("ORA-12154", "TNS:无法解析指定的连接标识符", 
         "服务名解析失败，可能的原因：\n"
         "1. 服务名输入错误\n"
         "2. tnsnames.ora中没有配置该服务名\n"
         "3. ORACLE_HOME环境变量未正确配置\n"
         "4. sqlnet.ora配置问题"),
        ("ORA-12541", "TNS:无监听程序", 
         "监听程序未启动，可能的原因：\n"
         "1. 数据库服务器上的监听未启动\n"
         "2. 监听端口被防火墙阻止\n"
         "3. 服务器IP或端口配置错误\n"
         "建议：在服务器上执行 lsnrctl status 检查监听状态"),
        ("ORA-12543", "TNS:无法连接目的地", 
         "无法连接到目标数据库，可能的原因：\n"
         "1. 数据库服务器IP地址错误\n"
         "2. 网络不通或防火墙阻止\n"
         "3. 数据库实例未启动"),
        ("ORA-01017", "invalid username/password", 
         "用户名或密码错误，可能的原因：\n"
         "1. 用户名输入错误\n"
         "2. 密码输入错误\n"
         "3. 密码大小写敏感\n"
         "4. 用户被锁定"),
        ("ORA-28000", "the account is locked", 
         "账户已被锁定，可能的原因：\n"
         "1. 多次登录失败导致账户锁定\n"
         "2. 管理员手动锁定账户\n"
         "建议：联系DBA解锁账户"),
        ("ORA-28001", "the password has expired", 
         "密码已过期，可能的原因：\n"
         "1. 密码超过有效期\n"
         "建议：修改密码或联系DBA"),
        ("ORA-01034", "ORACLE not available", 
         "数据库实例未启动，可能的原因：\n"
         "1. 数据库实例未启动\n"
         "2. 数据库正在启动或关闭中\n"
         "建议：在服务器上检查数据库状态"),
        ("ORA-12500", "TNS:监听程序无法启动专用服务器进程", 
         "无法启动服务器进程，可能的原因：\n"
         "1. 数据库实例未启动\n"
         "2. 服务器内存不足\n"
         "3. 数据库参数配置问题"),
        ("ORA-12170", "TNS:连接超时", 
         "连接超时，可能的原因：\n"
         "1. 网络延迟或不稳定\n"
         "2. 防火墙超时设置\n"
         "3. 服务器负载过高"),
        ("SP2-0751", "Unable to connect to Oracle", 
         "无法连接到Oracle，可能的原因：\n"
         "1. Oracle客户端未正确安装\n"
         "2. ORACLE_HOME环境变量未设置\n"
         "3. PATH中缺少Oracle客户端路径"),
        ("'sqlplus' 不是内部或外部命令", "sqlplus命令不存在", 
         "未找到sqlplus命令，可能的原因：\n"
         "1. Oracle客户端未安装\n"
         "2. Oracle客户端未正确配置环境变量\n"
         "3. ORACLE_HOME/bin未添加到PATH中\n"
         "建议：检查Oracle客户端安装和环境变量配置"),
        ("'sqlplus' is not recognized", "sqlplus命令不存在", 
         "未找到sqlplus命令，可能的原因：\n"
         "1. Oracle客户端未安装\n"
         "2. Oracle客户端未正确配置环境变量\n"
         "3. ORACLE_HOME/bin未添加到PATH中\n"
         "建议：检查Oracle客户端安装和环境变量配置"),
    ]
    
    output_lower = output.lower()
    for pattern, title, solution in error_patterns:
        if pattern.lower() in output_lower:
            return (title, solution)
    
    if "ERROR" in output.upper() or "error" in output:
        lines = output.split('\n')
        error_lines = [line.strip() for line in lines if 'ORA-' in line or 'SP2-' in line or 'ERROR' in line.upper()]
        error_info = '\n'.join(error_lines[:5]) if error_lines else output[:200]
        return ("连接失败", f"连接数据库失败，错误信息：\n{error_info}\n\n请检查输入的连接信息是否正确。")
    
    return ("连接失败", "连接数据库失败，请检查：\n"
                        "1. 服务名是否正确\n"
                        "2. 用户名和密码是否正确\n"
                        "3. 网络是否通畅\n"
                        "4. 数据库是否正常运行")

class ConnectDialog:
    def __init__(self, parent, conn):
        self.conn = conn
        self.top = tk.Toplevel(parent)
        self.top.title("连接数据库")
        self.top.geometry("350x240")
        self.top.resizable(False, False)
        self.top.transient(parent)
        self.top.grab_set()
        
        self.result_version = None
        self.result_major_version = 0
        self.result_error = None
        self.connecting = False
        
        self.create_widgets()
        
        add_copyright_info(self.top)
    
    def create_widgets(self):
        ttk.Label(self.top, text="服务名:").place(x=20, y=30)
        self.service_var = tk.StringVar(value=self.conn.service)
        ttk.Entry(self.top, textvariable=self.service_var, width=35).place(x=80, y=30)
        
        ttk.Label(self.top, text="用户名:").place(x=20, y=65)
        self.username_var = tk.StringVar(value=self.conn.username)
        ttk.Entry(self.top, textvariable=self.username_var, width=35).place(x=80, y=65)
        
        ttk.Label(self.top, text="密码:").place(x=20, y=100)
        self.password_var = tk.StringVar(value=self.conn.password)
        ttk.Entry(self.top, textvariable=self.password_var, show="*", width=35).place(x=80, y=100)
        
        self.status_label = ttk.Label(self.top, text="", foreground="blue")
        self.status_label.place(x=20, y=135, width=310)
        
        self.test_btn = ttk.Button(self.top, text="测试连接", command=self.test_connection)
        self.test_btn.place(x=20, y=165)
        self.ok_btn = ttk.Button(self.top, text="确定", command=self.connect)
        self.ok_btn.place(x=130, y=165)
        self.cancel_btn = ttk.Button(self.top, text="取消", command=self.top.destroy)
        self.cancel_btn.place(x=230, y=165)
    
    def validate_input(self):
        service = self.service_var.get().strip()
        username = self.username_var.get().strip()
        password = self.password_var.get()
        
        if not service:
            messagebox.showwarning("提示", "请输入服务名")
            return None
        if not username:
            messagebox.showwarning("提示", "请输入用户名")
            return None
        if not password:
            messagebox.showwarning("提示", "请输入密码")
            return None
        
        return (service, username, password)
    
    def test_connection(self):
        if self.connecting:
            return
        
        result = self.validate_input()
        if not result:
            return
        service, username, password = result
        
        self.set_buttons_state(False)
        self.status_label.config(text="正在连接，请稍候...")
        self.connecting = True
        
        thread = threading.Thread(target=self._test_thread, args=(username, password, service))
        thread.daemon = True
        thread.start()
    
    def _test_thread(self, username, password, service):
        version, major_version, error_title, error_msg = self.execute_sqlplus_with_detail(
            username, password, service)
        
        self.top.after(0, self._test_done, version, major_version, error_title, error_msg)
    
    def _test_done(self, version, major_version, error_title, error_msg):
        self.connecting = False
        self.status_label.config(text="")
        self.set_buttons_state(True)
        
        if version:
            messagebox.showinfo("测试连接", f"连接成功！\n数据库版本: {version}")
        else:
            messagebox.showerror(error_title, error_msg)
    
    def connect(self):
        if self.connecting:
            return
        
        result = self.validate_input()
        if not result:
            return
        service, username, password = result
        
        self.set_buttons_state(False)
        self.status_label.config(text="正在连接，请稍候...")
        self.connecting = True
        
        thread = threading.Thread(target=self._connect_thread, args=(username, password, service))
        thread.daemon = True
        thread.start()
    
    def _connect_thread(self, username, password, service):
        version, major_version, error_title, error_msg = self.execute_sqlplus_with_detail(
            username, password, service)
        
        self.top.after(0, self._connect_done, version, major_version, service, username, password, error_title, error_msg)
    
    def _connect_done(self, version, major_version, service, username, password, error_title, error_msg):
        self.connecting = False
        self.status_label.config(text="")
        self.set_buttons_state(True)
        
        if version:
            self.conn.service = service
            self.conn.username = username
            self.conn.password = password
            self.conn.version = version
            self.conn.major_version = major_version
            self.top.destroy()
        else:
            messagebox.showerror(error_title, error_msg)
    
    def set_buttons_state(self, enabled):
        state = tk.NORMAL if enabled else tk.DISABLED
        self.test_btn.config(state=state)
        self.ok_btn.config(state=state)
        self.cancel_btn.config(state=tk.NORMAL)
    
    def execute_sqlplus_with_detail(self, username, password, service):
        import tempfile
        
        temp_dir = tempfile.gettempdir()
        sql_file = os.path.join(temp_dir, f"temp_query_{os.getpid()}.sql")
        
        try:
            with open(sql_file, "w") as f:
                f.write("SELECT banner FROM v$version WHERE banner LIKE 'Oracle%';\nEXIT;\n")
            
            cmd = f"sqlplus -S {username}/{password}@{service} @{sql_file}"
            
            try:
                result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=30)
                output = result.stdout + result.stderr
                
                ptr = output.find("Oracle Database")
                if ptr != -1:
                    end = output.find("\n", ptr)
                    if end != -1:
                        version = output[ptr:end].strip()
                    else:
                        version = output[ptr:].strip()
                    
                    major_version = 10
                    if "10g" in version:
                        major_version = 10
                    elif "11g" in version:
                        major_version = 11
                    elif "12c" in version:
                        major_version = 12
                    elif "18c" in version:
                        major_version = 18
                    elif "19c" in version:
                        major_version = 19
                    elif "21c" in version:
                        major_version = 21
                    else:
                        try:
                            match = re.search(r'Oracle Database (\d+)', version)
                            if match:
                                major_version = int(match.group(1))
                        except:
                            pass
                    
                    os.remove(sql_file)
                    return (version, major_version, None, None)
                else:
                    ptr = output.find("Oracle")
                    if ptr != -1:
                        end = output.find("\n", ptr)
                        if end != -1:
                            version = output[ptr:end].strip()
                        else:
                            version = output[ptr:].strip()
                        os.remove(sql_file)
                        return (version, 10, None, None)
                    
                    error_title, error_msg = analyze_connection_error(output, False)
                    os.remove(sql_file)
                    return (None, 0, error_title, error_msg)
                    
            except subprocess.TimeoutExpired:
                error_title, error_msg = analyze_connection_error("", True)
                os.remove(sql_file)
                return (None, 0, error_title, error_msg)
                
        except Exception as e:
            try:
                os.remove(sql_file)
            except:
                pass
            return (None, 0, "连接错误", f"连接数据库时发生异常：\n{str(e)}")

class CreateUserDialog:
    def __init__(self, parent, conn):
        self.conn = conn
        self.top = tk.Toplevel(parent)
        self.top.title("创建用户")
        self.top.geometry("450x350")
        self.top.resizable(False, False)
        
        self.create_widgets()
        
        add_copyright_info(self.top)
    
    def create_widgets(self):
        ttk.Label(self.top, text="用户名:", font=('Arial', 10)).place(x=50, y=30)
        self.username_var = tk.StringVar()
        ttk.Entry(self.top, textvariable=self.username_var, width=30).place(x=120, y=30)
        
        ttk.Label(self.top, text="密码:", font=('Arial', 10)).place(x=50, y=70)
        self.password_var = tk.StringVar()
        ttk.Entry(self.top, textvariable=self.password_var, width=30, show="*").place(x=120, y=70)
        
        ttk.Label(self.top, text="确认密码:", font=('Arial', 10)).place(x=50, y=110)
        self.confirm_var = tk.StringVar()
        ttk.Entry(self.top, textvariable=self.confirm_var, width=30, show="*").place(x=120, y=110)
        
        ttk.Label(self.top, text="表空间:", font=('Arial', 10)).place(x=50, y=150)
        self.tablespace_var = tk.StringVar(value="USERS")
        ttk.Entry(self.top, textvariable=self.tablespace_var, width=30).place(x=120, y=150)
        
        ttk.Label(self.top, text="临时表空间:", font=('Arial', 10)).place(x=50, y=190)
        self.temp_var = tk.StringVar(value="TEMP")
        ttk.Entry(self.top, textvariable=self.temp_var, width=30).place(x=120, y=190)
        
        ttk.Button(self.top, text="创建用户", command=self.create_user).place(x=100, y=250)
        ttk.Button(self.top, text="取消", command=self.top.destroy).place(x=250, y=250)
    
    def create_user(self):
        username = self.username_var.get().strip()
        password = self.password_var.get().strip()
        confirm = self.confirm_var.get().strip()
        tablespace = self.tablespace_var.get().strip()
        temp_tablespace = self.temp_var.get().strip()
        
        if not username:
            messagebox.showwarning("提示", "请输入用户名")
            return
        
        if not password:
            messagebox.showwarning("提示", "请输入密码")
            return
        
        if password != confirm:
            messagebox.showwarning("提示", "两次输入的密码不一致")
            return
        
        if not tablespace:
            tablespace = "USERS"
        
        if not temp_tablespace:
            temp_tablespace = "TEMP"
        
        import tempfile
        temp_dir = tempfile.gettempdir()
        sql_file = os.path.join(temp_dir, f"create_user_{os.getpid()}.sql")
        
        try:
            with open(sql_file, "w") as f:
                f.write(f"CREATE USER {username} IDENTIFIED BY {password} "
                        f"DEFAULT TABLESPACE {tablespace} TEMPORARY TABLESPACE {temp_tablespace};\n")
                f.write(f"GRANT CONNECT, RESOURCE TO {username};\n")
                f.write(f"GRANT CREATE SESSION TO {username};\n")
                f.write("EXIT;\n")
            
            cmd = f"sqlplus -S {self.conn.username}/{self.conn.password}@{self.conn.service} @{sql_file}"
            
            try:
                result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=60)
                output = result.stdout + result.stderr
                
                if result.returncode == 0 and "ORA-" not in output:
                    messagebox.showinfo("成功", f"用户 {username} 创建成功！\n\n已授予权限：\n- CONNECT\n- RESOURCE\n- CREATE SESSION")
                    self.top.destroy()
                else:
                    messagebox.showerror("错误", f"创建用户失败:\n{output}")
            except subprocess.TimeoutExpired:
                messagebox.showerror("错误", "创建用户超时")
        except Exception as e:
            messagebox.showerror("错误", f"创建用户时发生异常：\n{str(e)}")
        finally:
            try:
                os.remove(sql_file)
            except:
                pass

class BackupDialog:
    def __init__(self, parent, conn):
        self.conn = conn
        self.top = tk.Toplevel(parent)
        self.top.title("数据库备份")
        self.top.geometry("650x550")
        self.top.resizable(False, False)
        
        self.tables = []
        self.selected_tables = []
        self.backup_type = tk.StringVar(value="full")
        
        self.create_widgets()
        
        add_copyright_info(self.top)
    
    def create_widgets(self):
        ttk.Label(self.top, text="执行用户:", font=('Arial', 10)).place(x=20, y=20)
        ttk.Label(self.top, text="(以该用户角色执行备份，建议使用system)", font=('Arial', 8, 'italic')).place(x=20, y=42)
        self.backup_user_var = tk.StringVar(value="system")
        ttk.Entry(self.top, textvariable=self.backup_user_var, width=20).place(x=100, y=20)
        
        ttk.Label(self.top, text="执行密码:", font=('Arial', 10)).place(x=250, y=20)
        self.backup_pass_var = tk.StringVar()
        ttk.Entry(self.top, textvariable=self.backup_pass_var, width=20, show="*").place(x=330, y=20)
        
        ttk.Radiobutton(self.top, text="全库备份", variable=self.backup_type, value="full", 
                        command=self.on_backup_type_change).place(x=20, y=60)
        ttk.Radiobutton(self.top, text="指定表备份", variable=self.backup_type, value="tables", 
                        command=self.on_backup_type_change).place(x=140, y=60)
        
        ttk.Label(self.top, text="选择要备份的表:").place(x=20, y=95)
        
        self.table_listbox = tk.Listbox(self.top, selectmode=tk.MULTIPLE, width=75, height=8)
        self.table_listbox.place(x=20, y=115)
        
        self.scrollbar = ttk.Scrollbar(self.top, orient="vertical", command=self.table_listbox.yview)
        self.scrollbar.place(x=620, y=115, height=130)
        self.table_listbox.config(yscrollcommand=self.scrollbar.set)
        
        self.load_tables()
        
        ttk.Label(self.top, text="输出目录:").place(x=20, y=260)
        self.output_dir_var = tk.StringVar()
        ttk.Entry(self.top, textvariable=self.output_dir_var, width=45).place(x=80, y=260)
        ttk.Button(self.top, text="浏览...", command=self.browse_output).place(x=550, y=260)
        
        ttk.Label(self.top, text="文件名:").place(x=20, y=290)
        import time
        default_filename = f"{self.conn.username.upper()}_{time.strftime('%Y%m%d%H%M%S')}"
        self.filename_var = tk.StringVar(value=default_filename)
        ttk.Entry(self.top, textvariable=self.filename_var, width=50).place(x=80, y=290)
        
        self.add_remark_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(self.top, text="添加备注", variable=self.add_remark_var, 
                       command=self.on_remark_check).place(x=20, y=320)
        
        self.remark_var = tk.StringVar()
        self.remark_entry = ttk.Entry(self.top, textvariable=self.remark_var, width=40, state='disabled')
        self.remark_entry.place(x=100, y=320)
        
        ttk.Button(self.top, text="开始备份", command=self.start_backup).place(x=270, y=360)
        
        ttk.Label(self.top, text="备份日志:", font=('Arial', 10)).place(x=20, y=400)
        self.log_text = tk.Text(self.top, height=6, font=('Consolas', 9), state='disabled')
        self.log_text.place(x=20, y=420, width=610)
        
        self.log_scrollbar = ttk.Scrollbar(self.top, orient="vertical", command=self.log_text.yview)
        self.log_scrollbar.place(x=630, y=420, height=90)
        self.log_text.config(yscrollcommand=self.log_scrollbar.set)
        
        self.on_backup_type_change()
    
    def load_tables(self):
        self.table_listbox.delete(0, tk.END)
        tables, count = self.get_table_list()
        self.tables = tables
        for table in tables:
            self.table_listbox.insert(tk.END, table)
    
    def get_table_list(self):
        import tempfile
        
        temp_dir = tempfile.gettempdir()
        sql_file = os.path.join(temp_dir, "temp_query.sql")
        with open(sql_file, "w") as f:
            f.write("SELECT table_name FROM user_tables ORDER BY table_name;\nEXIT;\n")
        
        cmd = f"sqlplus -S {self.conn.username}/{self.conn.password}@{self.conn.service} @{sql_file}"
        
        try:
            result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=30)
            output = result.stdout + result.stderr
            
            lines = output.split("\n")
            tables = []
            
            for line in lines:
                line = line.strip()
                if line and line != "TABLE_NAME" and "----------" not in line and "USER_TABLES" not in line:
                    tables.append(line)
            
            os.remove(sql_file)
            return tables, len(tables)
        except:
            os.remove(sql_file)
            return [], 0
    
    def on_backup_type_change(self):
        if self.backup_type.get() == "tables":
            self.table_listbox.config(state=tk.NORMAL)
        else:
            self.table_listbox.config(state=tk.DISABLED)
    
    def browse_output(self):
        folder_path = filedialog.askdirectory(title="选择备份目录")
        if folder_path:
            self.output_dir_var.set(folder_path)
        self.top.lift()
        self.top.focus_force()
    
    def on_remark_check(self):
        if self.add_remark_var.get():
            self.remark_entry.config(state='normal')
            self.remark_entry.focus()
        else:
            self.remark_entry.config(state='disabled')
    
    def start_backup(self):
        output_dir = self.output_dir_var.get()
        
        if not output_dir:
            messagebox.showwarning("提示", "请选择输出目录")
            self.top.lift()
            self.top.focus_force()
            return
        
        if not os.path.isdir(output_dir):
            messagebox.showwarning("提示", "输出目录不存在")
            self.top.lift()
            self.top.focus_force()
            return
        
        filename = self.filename_var.get().strip()
        
        if not filename:
            messagebox.showwarning("提示", "请输入文件名")
            self.top.lift()
            self.top.focus_force()
            return
        
        if self.add_remark_var.get():
            remark = self.remark_var.get().strip()
            if remark:
                filename = f"{filename}_{remark}"
        
        output_path = os.path.join(output_dir, f"{filename}.dmp")
        
        if os.path.exists(output_path):
            if not messagebox.askyesno("提示", "文件已存在，是否覆盖？"):
                self.top.lift()
                self.top.focus_force()
                return
        
        backup_type = self.backup_type.get()
        
        if backup_type == "tables":
            selected_indices = self.table_listbox.curselection()
            if not selected_indices:
                messagebox.showwarning("提示", "请至少选择一个表")
                self.top.lift()
                self.top.focus_force()
                return
            
            selected_tables = [self.tables[i] for i in selected_indices]
            tables_str = ",".join(selected_tables)
            
            self.execute_backup(output_path, tables_str, len(selected_tables))
        else:
            self.execute_backup(output_path, None, 0)
    
    def execute_backup(self, output_path, tables, table_count):
        log_path = output_path.replace(".dmp", ".log")
        
        execute_user = self.backup_user_var.get().strip()
        execute_pass = self.backup_pass_var.get().strip()
        
        if not execute_user:
            messagebox.showwarning("提示", "请输入执行用户名")
            return
        
        if not execute_pass:
            messagebox.showwarning("提示", "请输入执行密码")
            return
        
        target_user = self.conn.username
        
        if table_count > 0 and tables:
            cmd = f"exp {execute_user}/{execute_pass}@{self.conn.service} " \
                  f"file={output_path} log={log_path} tables=({target_user}.{tables})"
        else:
            cmd = f"exp {execute_user}/{execute_pass}@{self.conn.service} " \
                  f"file={output_path} log={log_path} owner={target_user}"
        
        self.append_log(f"开始执行备份命令:\n{cmd}\n\n")
        
        import queue
        self.log_queue = queue.Queue()
        
        thread = threading.Thread(target=self._run_backup_command, args=(cmd, log_path))
        thread.daemon = True
        thread.start()
        
        self.top.after(100, self._update_backup_log)
    
    def _run_backup_command(self, cmd, log_path):
        try:
            process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, 
                                       stderr=subprocess.STDOUT, text=True, bufsize=1)
            
            for line in iter(process.stdout.readline, ''):
                self.log_queue.put(line)
            
            process.wait(timeout=300)
            
            log_dir = os.path.join(get_app_path(), "log", "导出日志")
            os.makedirs(log_dir, exist_ok=True)
            
            # Oracle日志默认使用GBK编码，需要用GBK读取
            try:
                with open(log_path, "r", encoding="gbk", errors='ignore') as f:
                    full_log = f.read()
            except:
                # 如果GBK读取失败，尝试utf-8
                with open(log_path, "r", encoding="utf-8", errors='ignore') as f:
                    full_log = f.read()
            
            log_filename = os.path.basename(log_path)
            backup_log_path = os.path.join(log_dir, log_filename)
            
            # 统一转换为utf-8保存
            with open(backup_log_path, "w", encoding="utf-8") as f:
                f.write(full_log)
            
            self.log_queue.put(None)
        except subprocess.TimeoutExpired:
            self.log_queue.put("备份超时\n")
            self.log_queue.put(None)
        except Exception as e:
            self.log_queue.put(f"备份失败: {str(e)}\n")
            self.log_queue.put(None)
    
    def _update_backup_log(self):
        self.top.lift()
        while not self.log_queue.empty():
            line = self.log_queue.get()
            if line is None:
                self._check_backup_result()
                return
            self.append_log(line)
        
        self.top.after(100, self._update_backup_log)
    
    def append_log(self, text):
        self.log_text.config(state='normal')
        self.log_text.insert(tk.END, text)
        self.log_text.see(tk.END)
        self.log_text.config(state='disabled')
    
    def _check_backup_result(self):
        full_log = self.log_text.get(1.0, tk.END)
        
        log_dir = os.path.join(get_app_path(), "log", "导出日志")
        
        success = False
        backup_log_path = ""
        output_path = ""
        
        for line in full_log.split('\n'):
            if "file=" in line:
                parts = line.split()
                for part in parts:
                    if part.startswith("file="):
                        output_path = part[5:]
                        log_path = output_path.replace(".dmp", ".log")
                        log_filename = os.path.basename(log_path)
                        backup_log_path = os.path.join(log_dir, log_filename)
                        break
        
        if "Export terminated successfully" in full_log or \
           "terminated successfully" in full_log or \
           "successfully" in full_log.lower():
            success = True
        elif output_path and os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            success = True
        
        if success:
            self.top.lift()
            messagebox.showinfo("完成", f"备份成功！\n\n日志已保存到:\n{backup_log_path}")
            self.top.lift()
        else:
            self.top.lift()
            messagebox.showerror("错误", "备份失败，请查看日志")
            self.top.lift()

class ImportDialog:
    def __init__(self, parent, app, conn):
        self.parent = parent
        self.app = app
        self.conn = conn
        self.top = tk.Toplevel(parent)
        self.top.title("数据库导入")
        self.top.geometry("700x800")
        self.top.resizable(True, True)
        
        self.import_mode = tk.StringVar(value="recreate")
        self.duplicate_action = tk.StringVar(value="replace")
        
        self.create_widgets()
        
        add_copyright_info(self.top)
    
    def create_widgets(self):
        ttk.Label(self.top, text="备份文件:").place(x=20, y=20)
        self.input_var = tk.StringVar()
        ttk.Entry(self.top, textvariable=self.input_var, width=55).place(x=100, y=20)
        ttk.Button(self.top, text="浏览...", command=self.browse_input).place(x=580, y=20)
        
        ttk.Label(self.top, text="DMP用户名:", font=('Arial', 10)).place(x=20, y=55)
        ttk.Label(self.top, text="(DMP文件中导出数据的原始用户名)", font=('Arial', 8, 'italic')).place(x=20, y=77)
        self.dmp_user_var = tk.StringVar(value=self.conn.username)
        ttk.Entry(self.top, textvariable=self.dmp_user_var, width=20).place(x=120, y=55)
        
        ttk.Label(self.top, text="导入模式:", font=('Arial', 10, 'bold')).place(x=20, y=105)
        
        ttk.Radiobutton(self.top, text="删除用户重新创建", 
                        variable=self.import_mode, value="recreate", 
                        command=self.on_import_mode_change).place(x=30, y=135)
        
        ttk.Radiobutton(self.top, text="追加导入全部数据", 
                        variable=self.import_mode, value="append_full", 
                        command=self.on_import_mode_change).place(x=30, y=165)
        
        ttk.Radiobutton(self.top, text="导入指定表", 
                        variable=self.import_mode, value="tables", 
                        command=self.on_import_mode_change).place(x=30, y=195)
        
        ttk.Label(self.top, text="表名（一行一个）:", font=('Arial', 10)).place(x=50, y=230)
        self.tables_text = tk.Text(self.top, height=4, width=60, font=('Consolas', 10))
        self.tables_text.place(x=50, y=250)
        self.tables_text.config(state=tk.DISABLED)
        
        ttk.Label(self.top, text="重复表处理:", font=('Arial', 10, 'bold')).place(x=20, y=330)
        
        self.duplicate_replace_btn = ttk.Radiobutton(self.top, text="删除表重新创建", 
                        variable=self.duplicate_action, value="replace")
        self.duplicate_replace_btn.place(x=30, y=360)
        
        self.duplicate_append_btn = ttk.Radiobutton(self.top, text="追加导入（保留原表数据）", 
                        variable=self.duplicate_action, value="append")
        self.duplicate_append_btn.place(x=30, y=390)
        
        self.duplicate_skip_btn = ttk.Radiobutton(self.top, text="忽略（跳过已存在的表）", 
                        variable=self.duplicate_action, value="skip")
        # 暂时隐藏，后续可能会使用
        # self.duplicate_skip_btn.place(x=30, y=420)
        
        ttk.Label(self.top, text="执行用户:", font=('Arial', 10)).place(x=20, y=460)
        ttk.Label(self.top, text="(以该用户角色执行导入，建议使用system)", font=('Arial', 8, 'italic')).place(x=20, y=482)
        self.import_user_var = tk.StringVar(value="system")
        ttk.Entry(self.top, textvariable=self.import_user_var, width=20).place(x=120, y=460)
        
        ttk.Label(self.top, text="执行密码:", font=('Arial', 10)).place(x=270, y=460)
        self.import_pass_var = tk.StringVar()
        ttk.Entry(self.top, textvariable=self.import_pass_var, width=20, show="*").place(x=350, y=460)
        
        ttk.Button(self.top, text="开始导入", command=self.start_import).place(x=300, y=510)
        
        ttk.Label(self.top, text="导入日志:", font=('Arial', 10)).place(x=20, y=530)
        self.log_text = tk.Text(self.top, height=12, font=('Consolas', 9), state='disabled')
        self.log_text.place(x=20, y=550, width=660)
        
        self.log_scrollbar = ttk.Scrollbar(self.top, orient="vertical", command=self.log_text.yview)
        self.log_scrollbar.place(x=680, y=550, height=180)
        self.log_text.config(yscrollcommand=self.log_scrollbar.set)
        
        self.on_import_mode_change()
    
    def on_import_mode_change(self):
        mode = self.import_mode.get()
        
        if mode == "tables":
            self.tables_text.config(state=tk.NORMAL)
            self.duplicate_replace_btn.config(state=tk.NORMAL)
            self.duplicate_append_btn.config(state=tk.NORMAL)
            self.duplicate_skip_btn.config(state=tk.NORMAL)
        elif mode == "append_full":
            self.tables_text.config(state=tk.DISABLED)
            self.duplicate_replace_btn.config(state=tk.NORMAL)
            self.duplicate_append_btn.config(state=tk.NORMAL)
            self.duplicate_skip_btn.config(state=tk.NORMAL)
        else:
            self.tables_text.config(state=tk.DISABLED)
            self.duplicate_replace_btn.config(state=tk.DISABLED)
            self.duplicate_append_btn.config(state=tk.DISABLED)
            self.duplicate_skip_btn.config(state=tk.DISABLED)
    
    def browse_input(self):
        file_path = filedialog.askopenfilename(filetypes=[("DMP文件", "*.dmp"), ("所有文件", "*.*")],
                                               title="选择备份文件")
        if file_path:
            self.input_var.set(file_path)
        self.top.lift()
        self.top.focus_force()
    
    def start_import(self):
        input_path = self.input_var.get()
        
        if not input_path:
            messagebox.showwarning("提示", "请选择输入文件")
            self.top.lift()
            self.top.focus_force()
            return
        
        if not os.path.exists(input_path):
            messagebox.showwarning("提示", "文件不存在")
            self.top.lift()
            self.top.focus_force()
            return
        
        import_user = self.import_user_var.get().strip()
        import_pass = self.import_pass_var.get().strip()
        
        if not import_user:
            messagebox.showwarning("提示", "请输入导入用户名")
            self.top.lift()
            self.top.focus_force()
            return
        
        if not import_pass:
            messagebox.showwarning("提示", "请输入导入密码")
            self.top.lift()
            self.top.focus_force()
            return
        
        import_mode = self.import_mode.get()
        dmp_user = self.dmp_user_var.get().strip()
        
        if not dmp_user:
            messagebox.showwarning("提示", "请输入DMP用户名")
            self.top.lift()
            self.top.focus_force()
            return
        
        if import_mode == "tables":
            tables_text = self.tables_text.get("1.0", tk.END).strip()
            if not tables_text:
                messagebox.showwarning("提示", "请输入要导入的表名")
                self.top.lift()
                self.top.focus_force()
                return
        
        if import_mode == "recreate":
            if not messagebox.askyesno("警告", "删除用户重新创建将删除当前用户并重新创建！\n\n"
                                        "确定继续吗？"):
                self.top.lift()
                self.top.focus_force()
                return
        
        self.execute_import(input_path, import_user, import_pass, dmp_user)
    
    def execute_import(self, input_path, import_user, import_pass, dmp_user):
        log_path = input_path.replace(".dmp", "_import.log")
        
        import_mode = self.import_mode.get()
        duplicate_action = self.duplicate_action.get()
        
        self.original_user = self.conn.username
        self.original_pass = self.conn.password
        self.original_service = self.conn.service
        
        target_user = self.conn.username
        
        if import_mode == "recreate":
            self._execute_recreate_import(input_path, import_user, import_pass, dmp_user, log_path)
            return
        
        if duplicate_action == "replace":
            if import_mode == "append_full":
                dmp_tables = self._get_tables_from_dmp(input_path, import_user, import_pass, dmp_user)
                self._drop_tables(target_user, dmp_tables, import_user, import_pass)
            else:
                tables_text = self.tables_text.get("1.0", tk.END).strip()
                table_lines = [line.strip() for line in tables_text.split("\n") if line.strip()]
                self._drop_tables(target_user, table_lines, import_user, import_pass)
            ignore_flag = "ignore=y"
        elif duplicate_action == "append":
            ignore_flag = "ignore=y"
        else:
            ignore_flag = "ignore=y"
        
        if import_mode == "append_full":
            cmd = f"imp {import_user}/{import_pass}@{self.conn.service} " \
                  f"file={input_path} log={log_path} fromuser={dmp_user} touser={target_user} " \
                  f"{ignore_flag}"
        else:
            tables_text = self.tables_text.get("1.0", tk.END).strip()
            table_lines = [line.strip() for line in tables_text.split("\n") if line.strip()]
            tables = ",".join(table_lines)
            
            cmd = f"imp {import_user}/{import_pass}@{self.conn.service} " \
                  f"file={input_path} log={log_path} fromuser={dmp_user} touser={target_user} " \
                  f"tables=({tables}) {ignore_flag}"
        
        self.append_log(f"开始执行导入命令:\n{cmd}\n\n")
        
        import queue
        self.log_queue = queue.Queue()
        
        thread = threading.Thread(target=self._run_import_command, args=(cmd, log_path))
        thread.daemon = True
        thread.start()
        
        self.top.after(100, self._update_import_log)
    
    def _drop_tables(self, target_user, tables, import_user, import_pass):
        self.append_log(f"正在删除已存在的表...\n")
        drop_sql_file = os.path.join(get_app_path(), "temp_drop_tables.sql")
        with open(drop_sql_file, "w") as f:
            f.write("SET ECHO OFF\nSET FEEDBACK OFF\nSET VERIFY OFF\n")
            for table in tables:
                f.write(f"DROP TABLE {target_user}.{table.upper()} CASCADE CONSTRAINTS;\n")
            f.write("EXIT;\n")
        
        drop_cmd = f"sqlplus {import_user}/{import_pass}@{self.conn.service} @\"{drop_sql_file}\""
        process = subprocess.Popen(drop_cmd, shell=True, stdout=subprocess.PIPE, 
                                   stderr=subprocess.STDOUT, text=True, bufsize=1)
        for line in iter(process.stdout.readline, ''):
            self.append_log(line)
        process.wait(timeout=60)
        
        if os.path.exists(drop_sql_file):
            os.remove(drop_sql_file)
        self.append_log(f"表删除完成\n")
    
    def _get_tables_from_dmp(self, input_path, import_user, import_pass, dmp_user):
        self.append_log(f"正在获取DMP文件中的表列表...\n")
        tables = []
        
        show_cmd = f"imp {import_user}/{import_pass}@{self.conn.service} " \
                   f"file={input_path} fromuser={dmp_user} show=y"
        
        process = subprocess.Popen(show_cmd, shell=True, stdout=subprocess.PIPE, 
                                   stderr=subprocess.STDOUT, text=True, bufsize=1)
        
        for line in iter(process.stdout.readline, ''):
            line = line.strip()
            if "CREATE TABLE" in line:
                parts = line.split()
                for i, part in enumerate(parts):
                    if part == "TABLE":
                        if i + 1 < len(parts):
                            table_name = parts[i + 1].strip('"')
                            tables.append(table_name)
                            break
        
        process.wait(timeout=60)
        
        if tables:
            self.append_log(f"DMP文件中包含表: {', '.join(tables)}\n")
        else:
            self.append_log(f"未从DMP文件中获取到表列表\n")
        
        return tables
    
    def _execute_recreate_import(self, input_path, import_user, import_pass, dmp_user, log_path):
        target_user = self.conn.username
        target_pass = self.conn.password
        
        self.append_log(f"开始执行删除用户重新创建导入...\n")
        self.append_log(f"DMP用户: {dmp_user}\n")
        self.append_log(f"目标用户: {target_user}\n\n")
        
        import queue
        self.log_queue = queue.Queue()
        
        thread = threading.Thread(target=self._run_recreate_command, 
                                   args=(input_path, import_user, import_pass, dmp_user, 
                                         target_user, target_pass, log_path))
        thread.daemon = True
        thread.start()
        
        self.top.after(100, self._update_import_log)
    
    def _run_recreate_command(self, input_path, import_user, import_pass, dmp_user, 
                               target_user, target_pass, log_path):
        try:
            self.log_queue.put("步骤1: 断开当前连接...\n")
            
            self.log_queue.put("步骤2: 终止目标用户会话...\n")
            kill_sql_file = os.path.join(get_app_path(), "temp_kill.sql")
            kill_commands_file = os.path.join(get_app_path(), "temp_kill_commands.sql")
            with open(kill_sql_file, "w") as f:
                f.write(f"""SET ECHO OFF
SET FEEDBACK OFF
SET VERIFY OFF
SET HEADING OFF
SPOOL "{kill_commands_file}"
SELECT 'ALTER SYSTEM KILL SESSION '''||sid||','||serial#||''' IMMEDIATE;' FROM v$session WHERE username = UPPER('{target_user}');
SPOOL OFF
@"{kill_commands_file}"
EXIT;
""")
            kill_cmd = f"sqlplus -S {import_user}/{import_pass}@{self.conn.service} @\"{kill_sql_file}\""
            process = subprocess.Popen(kill_cmd, shell=True, stdout=subprocess.PIPE, 
                                       stderr=subprocess.STDOUT, text=True, bufsize=1)
            for line in iter(process.stdout.readline, ''):
                self.log_queue.put(line)
            process.wait(timeout=30)
            if os.path.exists(kill_sql_file):
                os.remove(kill_sql_file)
            if os.path.exists(kill_commands_file):
                os.remove(kill_commands_file)
            
            self.log_queue.put("步骤3: 删除目标用户...\n")
            drop_sql_file = os.path.join(get_app_path(), "temp_drop.sql")
            with open(drop_sql_file, "w") as f:
                f.write(f"""SET ECHO OFF
SET FEEDBACK OFF
SET VERIFY OFF
DROP USER {target_user} CASCADE;
EXIT;
""")
            drop_cmd = f"sqlplus -S {import_user}/{import_pass}@{self.conn.service} @\"{drop_sql_file}\""
            process = subprocess.Popen(drop_cmd, shell=True, stdout=subprocess.PIPE, 
                                       stderr=subprocess.STDOUT, text=True, bufsize=1)
            for line in iter(process.stdout.readline, ''):
                self.log_queue.put(line)
            process.wait(timeout=60)
            if os.path.exists(drop_sql_file):
                os.remove(drop_sql_file)
            
            self.log_queue.put("步骤4: 重新创建目标用户...\n")
            create_sql_file = os.path.join(get_app_path(), "temp_create.sql")
            with open(create_sql_file, "w") as f:
                f.write(f"""SET ECHO OFF
SET FEEDBACK OFF
SET VERIFY OFF
CREATE USER {target_user} IDENTIFIED BY {target_pass};
GRANT CONNECT, RESOURCE TO {target_user};
ALTER USER {target_user} QUOTA UNLIMITED ON USERS;
EXIT;
""")
            create_cmd = f"sqlplus -S {import_user}/{import_pass}@{self.conn.service} @\"{create_sql_file}\""
            process = subprocess.Popen(create_cmd, shell=True, stdout=subprocess.PIPE, 
                                       stderr=subprocess.STDOUT, text=True, bufsize=1)
            for line in iter(process.stdout.readline, ''):
                self.log_queue.put(line)
            process.wait(timeout=30)
            if os.path.exists(create_sql_file):
                os.remove(create_sql_file)
            
            self.log_queue.put("步骤5: 执行全量导入...\n")
            cmd = f"imp {import_user}/{import_pass}@{self.conn.service} " \
                  f"file={input_path} log={log_path} fromuser={dmp_user} touser={target_user} " \
                  f"ignore=y"
            
            self.log_queue.put(f"执行命令: {cmd}\n")
            
            process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, 
                                       stderr=subprocess.STDOUT, text=True, bufsize=1)
            
            for line in iter(process.stdout.readline, ''):
                self.log_queue.put(line)
            
            process.wait(timeout=300)
            
            log_dir = os.path.join(get_app_path(), "log", "导入日志")
            os.makedirs(log_dir, exist_ok=True)
            
            # Oracle日志默认使用GBK编码，需要用GBK读取
            try:
                with open(log_path, "r", encoding="gbk", errors='ignore') as f:
                    full_log = f.read()
            except:
                # 如果GBK读取失败，尝试utf-8
                with open(log_path, "r", encoding="utf-8", errors='ignore') as f:
                    full_log = f.read()
            
            log_filename = os.path.basename(log_path)
            self.import_log_path = os.path.join(log_dir, log_filename)
            
            # 统一转换为utf-8保存
            with open(self.import_log_path, "w", encoding="utf-8") as f:
                f.write(full_log)
            
            self.log_queue.put(None)
        except Exception as e:
            self.log_queue.put(f"导入失败: {str(e)}\n")
            self.log_queue.put(None)
    
    def _run_import_command(self, cmd, log_path):
        try:
            process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, 
                                       stderr=subprocess.STDOUT, text=True, bufsize=1)
            
            for line in iter(process.stdout.readline, ''):
                self.log_queue.put(line)
            
            process.wait(timeout=300)
            
            log_dir = os.path.join(get_app_path(), "log", "导入日志")
            os.makedirs(log_dir, exist_ok=True)
            
            # Oracle日志默认使用GBK编码，需要用GBK读取
            try:
                with open(log_path, "r", encoding="gbk", errors='ignore') as f:
                    full_log = f.read()
            except:
                # 如果GBK读取失败，尝试utf-8
                with open(log_path, "r", encoding="utf-8", errors='ignore') as f:
                    full_log = f.read()
            
            log_filename = os.path.basename(log_path)
            self.import_log_path = os.path.join(log_dir, log_filename)
            
            # 统一转换为utf-8保存
            with open(self.import_log_path, "w", encoding="utf-8") as f:
                f.write(full_log)
            
            self.log_queue.put(None)
        except subprocess.TimeoutExpired:
            self.log_queue.put("导入超时\n")
            self.log_queue.put(None)
        except Exception as e:
            self.log_queue.put(f"导入失败: {str(e)}\n")
            self.log_queue.put(None)
    
    def _update_import_log(self):
        self.top.lift()
        while not self.log_queue.empty():
            line = self.log_queue.get()
            if line is None:
                self._check_import_result()
                return
            self.append_log(line)
        
        self.top.after(100, self._update_import_log)
    
    def append_log(self, text):
        self.log_text.config(state='normal')
        self.log_text.insert(tk.END, text)
        self.log_text.see(tk.END)
        self.log_text.config(state='disabled')
    
    def _check_import_result(self):
        full_log = self.log_text.get(1.0, tk.END)
        import_mode = self.import_mode.get()
        
        success = False
        if "Import terminated successfully" in full_log or \
           "terminated successfully" in full_log or \
           "successfully" in full_log.lower() or \
           "成功终止" in full_log or \
           "成功终止导入" in full_log:
            success = True
        
        if success:
            if import_mode == "recreate":
                self.app.hide_sql_panel()
                
                self.conn.service = self.original_service
                self.conn.username = self.original_user
                self.conn.password = self.original_pass
                
                version_check_file = os.path.join(get_app_path(), "temp_version.sql")
                version_output_file = os.path.join(get_app_path(), "temp_version.txt")
                with open(version_check_file, "w") as f:
                    f.write(f"""SET ECHO OFF
SET FEEDBACK OFF
SET VERIFY OFF
SET HEADING OFF
SPOOL "{version_output_file}"
SELECT banner FROM v$version WHERE rownum <= 1;
SPOOL OFF
EXIT;
""")
                version_cmd = f"sqlplus -S {self.original_user}/{self.original_pass}@{self.original_service} @\"{version_check_file}\""
                try:
                    process = subprocess.Popen(version_cmd, shell=True, stdout=subprocess.PIPE, 
                                               stderr=subprocess.STDOUT, text=True, bufsize=1)
                    process.wait(timeout=30)
                    
                    if os.path.exists(version_output_file):
                        with open(version_output_file, "r") as f:
                            version_info = f.read().strip()
                        if version_info:
                            self.conn.version = version_info
                            version_str = version_info.split()[3]
                            self.conn.major_version = int(version_str.split(".")[0])
                    
                    self.app.show_sql_panel()
                    self.top.lift()
                    messagebox.showinfo("完成", f"导入成功！\n\n"
                                              "原用户已删除并重新创建，\n"
                                              "已自动重新连接。\n\n"
                                              f"日志已保存到:\n{self.import_log_path}")
                    self.top.lift()
                except Exception as e:
                    self.app.show_sql_panel()
                    self.top.lift()
                    messagebox.showinfo("完成", f"导入成功！\n\n"
                                          "原用户已删除并重新创建，\n"
                                          "已自动重新连接。\n\n"
                                          f"日志已保存到:\n{self.import_log_path}")
                    self.top.lift()
                finally:
                    if os.path.exists(version_check_file):
                        os.remove(version_check_file)
                    if os.path.exists(version_output_file):
                        os.remove(version_output_file)
            else:
                self.top.lift()
                messagebox.showinfo("完成", f"导入成功！\n\n日志已保存到:\n{self.import_log_path}")
                self.top.lift()
        else:
            self.top.lift()
            messagebox.showerror("错误", "导入失败，请查看日志")
            self.top.lift()

def main():
    root = tk.Tk()
    app = OracleHelperApp(root)
    root.mainloop()

if __name__ == "__main__":
    main()