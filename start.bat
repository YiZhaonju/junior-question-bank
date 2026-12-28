@echo off
setlocal
cd /d "%~dp0"

set "PY=.venv\Scripts\python.exe"
set "PORT=8501"

rem ============================================================
rem 本文件以 GBK(936) 编码保存，切勿用 UTF-8 重新保存。
rem 原因：cmd 在批处理中途执行 chcp 会导致后续行字节偏移错位，
rem       表现为中文行被截断、报 “xxx 不是内部或外部命令”。
rem 系统区域为 zh-CN、代码页 936 时，GBK 编码可直接正确显示中文。
rem ============================================================

rem ---------- 已在运行：直接打开浏览器，不再重复启动 ----------
netstat -ano | findstr /c:":%PORT%" | findstr /c:"LISTENING" >nul 2>&1
if not errorlevel 1 (
    echo 系统已经在运行，正在打开浏览器 http://localhost:%PORT%
    start "" "http://localhost:%PORT%"
    ping -n 3 127.0.0.1 >nul 2>&1
    exit /b 0
)

rem ---------- 首次运行：自动创建虚拟环境并安装依赖 ----------
if not exist "%PY%" (
    echo [1/2] 未找到虚拟环境，正在创建 .venv ...
    python -m venv .venv
    if errorlevel 1 (
        echo.
        echo 创建虚拟环境失败。请先安装 Python 3.11 或 3.12，并勾选 Add to PATH。
        pause
        exit /b 1
    )
    echo [2/2] 正在安装依赖，首次安装需要几分钟 ...
    "%PY%" -m pip install -i https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt
    if errorlevel 1 (
        echo.
        echo 依赖安装失败，请检查网络后重试。
        pause
        exit /b 1
    )
)

rem ---------- 老浏览器兼容补丁 ----------
rem Win7 能装的最后一个 Chrome 是 109，它缺 toSorted 和 URL.canParse，
rem 不打补丁的话远程电脑会弹 Bad message format。
rem 补丁改的是 site-packages 里的 index.html，升级 Streamlit 后会被覆盖，
rem 所以每次启动都重打一遍；幂等，失败也不影响本机启动。
if exist "browser_patch.py" (
    "%PY%" browser_patch.py --quiet
    if errorlevel 1 echo [提示] 老浏览器兼容补丁未生效，远程电脑可能报 Bad message format。
)

echo.
echo ============================================================
echo   题库系统正在启动，浏览器会自动打开 http://localhost:%PORT%
echo.
echo   局域网内其他电脑访问：先运行一次 allow_lan.bat 放行防火墙，
echo   再在那台电脑的浏览器打开 http://本机IP:%PORT%
echo.
echo   使用期间请不要关闭本窗口，关闭窗口就等于停止程序。
echo   此时浏览器会提示连接错误，这属于正常现象。
echo.
echo   要停止程序：双击 stop.bat，或直接关掉本窗口。
echo ============================================================
echo.

"%PY%" -m streamlit run app\main.py --server.port %PORT% --server.showEmailPrompt false --browser.gatherUsageStats false

echo.
echo 服务已停止。按任意键关闭本窗口。
pause >nul
