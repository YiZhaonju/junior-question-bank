@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

rem 本文件以 GBK(936) 编码保存，切勿用 UTF-8 重新保存。

echo 正在停止题库系统（端口 8501）...

set "FOUND="
set "LASTPID="
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8501" ^| findstr "LISTENING"') do (
    if not "%%a"=="!LASTPID!" (
        taskkill /f /pid %%a >nul 2>&1
        echo 已结束进程 %%a
        set "LASTPID=%%a"
        set "FOUND=1"
    )
)

if not defined FOUND echo 系统当前没有在运行，无需停止。

echo 完成。
ping -n 3 127.0.0.1 >nul 2>&1
