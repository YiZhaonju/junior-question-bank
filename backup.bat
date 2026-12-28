@echo off
setlocal
cd /d "%~dp0"

rem 本文件以 GBK(936) 编码保存，切勿用 UTF-8 重新保存。

set "PY=.venv\Scripts\python.exe"

if not exist "%PY%" (
    echo 未找到虚拟环境，请先运行 start.bat。
    pause
    exit /b 1
)

echo 正在创建完整备份...
echo.
"%PY%" backup_cli.py
echo.
pause
