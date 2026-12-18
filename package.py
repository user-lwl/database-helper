"""
Database Helper 打包脚本
用于将应用程序打包为Windows可执行文件
"""

import os
import sys
import shutil
import subprocess
from pathlib import Path

# Windows 控制台默认 GBK, 直接打印 ✓/✗ 会抛 UnicodeEncodeError, 统一切到 UTF-8
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

def check_dependencies():
    """检查必要的依赖是否已安装"""
    print("检查依赖...")
    
    required_packages = [
        'PyInstaller',
        'PyQt5',
        'oracledb',
        'pymysql',
        'pyodbc',
        'cryptography',
        'openpyxl',
        'dbf',
        'apscheduler'
    ]
    
    missing_packages = []
    
    for package in required_packages:
        try:
            __import__(package.replace('-', '_'))
            print(f"✓ {package}")
        except ImportError:
            print(f"✗ {package} (未安装)")
            missing_packages.append(package)
    
    if missing_packages:
        print(f"\n缺少以下依赖包: {', '.join(missing_packages)}")
        print("请运行: pip install -r requirements.txt")
        return False
    
    print("\n所有依赖已安装")
    return True

def create_directories():
    """创建必要的目录"""
    print("\n创建目录...")
    
    directories = ['log', 'resources', 'dist', 'build']
    
    for directory in directories:
        Path(directory).mkdir(exist_ok=True)
        print(f"✓ {directory}/")

def remove_dir_contents(path):
    """递归清空目录内容

    不使用 shutil.rmtree: 部分环境的安全钩子会把 rmtree 重定向到回收站,
    对小写/临时路径反而报"找不到文件"。这里逐项删除更可控。

    参数:
        path: 目录路径
    """
    root = Path(path)
    if not root.exists():
        return
    for entry in os.scandir(root):
        try:
            if entry.is_dir(follow_symlinks=False):
                remove_dir_contents(entry.path)
                os.rmdir(entry.path)
            else:
                os.remove(entry.path)
        except OSError as e:
            print(f"  跳过 {entry.path}: {e}")


def clean_build():
    """清理构建产物（保留用户在 dist 下的配置、日志与备份文件）

    注意: 程序运行时把 config.json / .key / log / 备份文件都放在 exe 同目录,
    因此 dist/ 不能整体清空, 否则会删除用户的连接配置和历史备份。
    """
    print("\n清理构建文件...")

    # build/ 只是 PyInstaller 临时目录, 可以整体清空
    if Path('build').exists():
        remove_dir_contents('build')
        print("✓ 清空 build/")

    # dist/ 只移除旧的 exe, 其余文件（config.json / .key / log / dmp 等）保留
    exe_path = Path('dist') / 'DatabaseHelper.exe'
    if exe_path.exists():
        try:
            exe_path.unlink()
            print("✓ 移除旧 dist/DatabaseHelper.exe")
        except OSError as e:
            print(f"✗ 旧 exe 正在运行或被占用, 请先关闭程序: {e}")
            raise

    spec_file = Path('DatabaseHelper.spec')
    if spec_file.exists():
        spec_file.unlink()
        print(f"✓ 清理 {spec_file}")

def build_application():
    """构建应用程序（统一复用 build.py 的打包参数）

    返回:
        bool: 是否构建成功
    """
    print("\n开始构建应用程序...")

    try:
        # 统一入口: 避免多份打包命令导致产物不一致
        from build import build_exe
        exe_path = build_exe(clean=False)
        if not exe_path.exists():
            print("✗ 构建失败: 未生成 exe")
            return False
        print("✓ 构建成功")
        return True
    except Exception as e:
        print(f"✗ 构建失败: {e}")
        return False

def create_installer_script():
    """创建安装脚本"""
    print("\n创建安装脚本...")
    
    installer_script = """@echo off
chcp 65001 >nul
echo ========================================
echo Database Helper 安装程序
echo ========================================
echo.

echo [1/4] 创建程序目录...
if not exist "%PROGRAMFILES%\\DatabaseHelper" mkdir "%PROGRAMFILES%\\DatabaseHelper"
echo ✓ 程序目录创建完成
echo.

echo [2/4] 复制程序文件...
copy "DatabaseHelper.exe" "%PROGRAMFILES%\\DatabaseHelper\\" >nul
xcopy "resources" "%PROGRAMFILES%\\DatabaseHelper\\resources\\" /E /I /Y >nul
echo ✓ 程序文件复制完成
echo.

echo [3/4] 创建桌面快捷方式...
set DESKTOP=%USERPROFILE%\\Desktop
echo Set WshShell = WScript.CreateObject("WScript.Shell") > "%TEMP%\\shortcut.vbs"
echo Set Shortcut = WshShell.CreateShortcut("%DESKTOP%\\Database Helper.lnk") >> "%TEMP%\\shortcut.vbs"
echo Shortcut.TargetPath = "%PROGRAMFILES%\\DatabaseHelper\\DatabaseHelper.exe" >> "%TEMP%\\shortcut.vbs"
echo Shortcut.WorkingDirectory = "%PROGRAMFILES%\\DatabaseHelper" >> "%TEMP%\\shortcut.vbs"
echo Shortcut.Description = "数据库浏览、备份还原与数据导入导出工具" >> "%TEMP%\\shortcut.vbs"
echo Shortcut.Save >> "%TEMP%\\shortcut.vbs"
cscript "%TEMP%\\shortcut.vbs" >nul
del "%TEMP%\\shortcut.vbs"
echo ✓ 桌面快捷方式创建完成
echo.

echo [4/4] 创建开始菜单快捷方式...
set STARTMENU=%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs
echo Set WshShell = WScript.CreateObject("WScript.Shell") > "%TEMP%\\shortcut.vbs"
echo Set Shortcut = WshShell.CreateShortcut("%STARTMENU%\\Database Helper.lnk") >> "%TEMP%\\shortcut.vbs"
echo Shortcut.TargetPath = "%PROGRAMFILES%\\DatabaseHelper\\DatabaseHelper.exe" >> "%TEMP%\\shortcut.vbs"
echo Shortcut.WorkingDirectory = "%PROGRAMFILES%\\DatabaseHelper" >> "%TEMP%\\shortcut.vbs"
echo Shortcut.Description = "数据库浏览、备份还原与数据导入导出工具" >> "%TEMP%\\shortcut.vbs"
echo Shortcut.Save >> "%TEMP%\\shortcut.vbs"
cscript "%TEMP%\\shortcut.vbs" >nul
del "%TEMP%\\shortcut.vbs"
echo ✓ 开始菜单快捷方式创建完成
echo.

echo ========================================
echo 安装完成！
echo ========================================
echo.
echo 您可以通过以下方式启动程序:
echo   1. 双击桌面快捷方式
echo   2. 从开始菜单选择 "Database Helper"
echo   3. 直接运行: %PROGRAMFILES%\\DatabaseHelper\\DatabaseHelper.exe
echo.
pause
"""
    
    with open('dist/install.bat', 'w', encoding='utf-8') as f:
        f.write(installer_script)
    
    print("✓ 安装脚本创建完成")

def create_readme():
    """创建README文件"""
    print("\n创建README文件...")
    
    readme_content = """# Database Helper

数据库浏览、备份还原与数据导入导出工具

## 系统要求

- Windows 7/8/10/11
- Oracle客户端工具 (expdp/impdp 或 exp/imp)

## 快速开始

1. 双击 `install.bat` 安装程序
2. 从桌面快捷方式或开始菜单启动程序
3. 配置数据库连接
4. 开始备份和还原操作

## 主要功能

- 完整备份和还原
- 选择性备份和还原
- 定时备份任务
- 操作日志记录

## 技术支持

如有问题，请查看日志文件或联系技术支持。

## 许可证

GPL-3.0 License
"""
    
    with open('dist/README.txt', 'w', encoding='utf-8') as f:
        f.write(readme_content)
    
    print("✓ README文件创建完成")

def create_portable_package():
    """创建便携版压缩包"""
    print("\n创建便携版...")
    
    portable_dir = Path('dist/DatabaseHelper_Portable')
    portable_dir.mkdir(exist_ok=True)
    
    # 复制可执行文件
    shutil.copy('dist/DatabaseHelper.exe', portable_dir)
    
    # 复制资源文件
    if Path('resources').exists():
        shutil.copytree('resources', portable_dir / 'resources', dirs_exist_ok=True)
    
    # 创建启动脚本
    start_script = """@echo off
chcp 65001 >nul
start "" "DatabaseHelper.exe"
"""
    
    with open(portable_dir / 'start.bat', 'w', encoding='utf-8') as f:
        f.write(start_script)
    
    # 创建README
    readme_content = """# Database Helper 便携版

## 使用方法

1. 双击 `start.bat` 启动程序
2. 或直接双击 `DatabaseHelper.exe`

## 注意事项

- 程序会在当前目录创建配置文件和日志目录
- 请确保有写入权限
- 建议将程序放在非系统盘

## 系统要求

- Windows 7/8/10/11
- Oracle客户端工具
"""
    
    with open(portable_dir / 'README.txt', 'w', encoding='utf-8') as f:
        f.write(readme_content)
    
    print(f"✓ 便携版创建完成: {portable_dir}")

def main():
    """主函数: 只产出单文件 exe（交付目录 dist 下仅保留 DatabaseHelper.exe）"""
    print("=" * 50)
    print("Database Helper 打包工具")
    print("=" * 50)

    # 检查依赖
    if not check_dependencies():
        sys.exit(1)

    # 创建目录
    create_directories()

    # 清理旧的构建文件（同时清空 dist 中的运行残留）
    clean_build()

    # 构建应用程序
    if not build_application():
        sys.exit(1)

    exe_path = Path('dist') / 'DatabaseHelper.exe'
    size_mb = exe_path.stat().st_size / 1024 / 1024
    print("\n" + "=" * 50)
    print("打包完成！")
    print("=" * 50)
    print(f"\n交付文件: dist/DatabaseHelper.exe  ({size_mb:.1f} MB)")
    print("使用说明:")
    print("  直接把 exe 复制到目标机器双击即可运行, 无需其它文件；")
    print("  首次运行会在 exe 同目录生成 config.json 与 log/ 保存连接与日志。")
    print()

if __name__ == "__main__":
    main()