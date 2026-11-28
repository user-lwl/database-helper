@echo off
chcp 65001 >nul
echo ========================================
echo Oracle Helper 安装脚本
echo ========================================
echo.

echo [1/3] 检查Python环境...
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo 错误: 未找到Python，请先安装Python 3.8或更高版本
    pause
    exit /b 1
)
echo Python环境检查通过
echo.

echo [2/3] 安装依赖包...
pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo 错误: 依赖安装失败
    pause
    exit /b 1
)
echo 依赖安装完成
echo.

echo [3/3] 创建必要目录...
if not exist "log" mkdir log
if not exist "resources" mkdir resources
echo 目录创建完成
echo.

echo ========================================
echo 安装完成！
echo ========================================
echo.
echo 使用方法:
echo   运行应用程序: python main.py
echo   或双击 run.bat
echo.
pause