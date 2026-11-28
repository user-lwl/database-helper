@echo off
chcp 65001 >nul
echo 启动 Database Helper...
python main.py
if %errorlevel% neq 0 (
    echo.
    echo 程序异常退出，错误代码: %errorlevel%
    pause
)