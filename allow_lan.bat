@echo off
setlocal
cd /d "%~dp0"

rem ============================================================
rem 本文件以 GBK(936) 编码保存，切勿用 UTF-8 重新保存。
rem 用途：放行 Windows 防火墙的 8501 端口，让局域网内其他电脑
rem       能访问本机的题库系统。只需运行一次。
rem 用法：双击运行即可（会自动请求管理员权限）。
rem       想撤销放行：在 allow_lan.bat 上点右键 → 以管理员身份运行，
rem       或在命令行执行  allow_lan.bat /remove
rem ============================================================

set "PY=.venv\Scripts\python.exe"
set "PORT=8501"
set "RULENAME=初中题库系统 8501"

rem ---------- 提权：没有管理员权限就重新以管理员身份启动自己 ----------
net session >nul 2>&1
if errorlevel 1 (
    echo 需要管理员权限，正在请求提权，请在弹出的窗口点「是」...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -ArgumentList '%*' -Verb RunAs" >nul 2>&1
    if errorlevel 1 (
        echo.
        echo 提权失败。请手动操作：在 allow_lan.bat 上点右键，
        echo 选择「以管理员身份运行」。
        pause
    )
    exit /b 0
)

rem ---------- 移除模式 ----------
if /i "%~1"=="/remove" goto remove

rem ---------- 已有规则就不重复添加 ----------
netsh advfirewall firewall show rule name="%RULENAME%" >nul 2>&1
if not errorlevel 1 (
    echo 防火墙规则已存在，无需重复添加。
    goto show
)

echo 正在添加防火墙入站规则...
rem 只放行本地子网，不对公网开放。
rem profile=any 是为了避免主机把网络识别成「公用网络」时规则不生效。
netsh advfirewall firewall add rule name="%RULENAME%" dir=in action=allow protocol=TCP localport=%PORT% profile=any remoteip=localsubnet >nul
if errorlevel 1 (
    echo.
    echo 添加失败。请确认本窗口是以管理员身份运行的。
    pause
    exit /b 1
)
echo 已放行 TCP %PORT%（来源限定：本地子网）

:show
echo.
echo ============================================================
echo   本机地址：
if exist "%PY%" (
    "%PY%" -c "import socket;s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.connect(('8.8.8.8',80));open(r'%TEMP%\qb_lan_ip.txt','w').write(s.getsockname()[0]);s.close()" >nul 2>&1
)
if exist "%TEMP%\qb_lan_ip.txt" (
    set /p LANIP=<"%TEMP%\qb_lan_ip.txt"
    del "%TEMP%\qb_lan_ip.txt" >nul 2>&1
)
if defined LANIP (
    echo     http://%LANIP%:%PORT%
) else (
    echo     用 ipconfig 查看本机 IPv4 地址，再访问 http://该地址:%PORT%
)
echo.
echo   前提：本机的题库系统已经在运行（start.bat）。
echo.
echo   Windows 7 那台电脑请注意：
echo     1. 自带 IE 打不开本系统，需要 Chrome 94+ 或 Firefox 93+；
echo     2. Chrome 91 及更早版本会白屏（前端语法它不支持），
echo        请升级到 Chrome 109（Win7 能装的最后版本）。
echo     3. Chrome 109 本身少两个 JS 方法，start.bat 启动时会自动
echo        打兼容补丁；若远程弹 Bad message format，说明补丁没生效，
echo        回主机跑一次 browser_patch.py --check 看状态。
echo ============================================================
echo.
pause
exit /b 0

:remove
netsh advfirewall firewall delete rule name="%RULENAME%" >nul 2>&1
if errorlevel 1 (
    echo 没有找到该规则，可能之前没有添加过。
) else (
    echo 已移除防火墙规则，局域网访问将不再可用。
)
echo.
pause
exit /b 0
