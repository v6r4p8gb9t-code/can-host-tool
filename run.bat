@echo off
chcp 65001>nul
cd /d "%~dp0"

rem 常见 USB-CAN 盒子的 ControlCAN.dll 基本都是 32 位，
rem 所以优先用 32 位解释器；有 64 位驱动时 64 位也能跑。
py -3-32 -c "import tkinter" >nul 2>&1
if %errorlevel%==0 (
    echo [启动] 32 位 Python（兼容 32 位 ControlCAN.dll）
    py -3-32 main.py
    goto end
)

py -3 -c "import tkinter" >nul 2>&1
if %errorlevel%==0 (
    echo [启动] 默认 Python。若配套 ControlCAN.dll 是 32 位时会被拒绝加载：
    echo         装一个 32 位 Python 即可，本脚本下次会自动优先用它。
    py -3 main.py
    goto end
)

python -c "import tkinter" >nul 2>&1
if %errorlevel%==0 (
    echo [启动] python（PATH 里的解释器）
    python main.py
    goto end
)

echo 没找到带 tkinter 的 Python。请装 Python 3.9+（安装时保留 tcl/tk）。
echo 若配套 ControlCAN.dll 是 32 位，请使用 32 位版本解释器。
pause
exit /b 1

:end
if errorlevel 1 pause
