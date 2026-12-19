@echo off
chcp 65001 >nul
rem 免安装启动：双击后输入题号。也可以 启动.cmd 17 或 启动.cmd 17 lan（手机扫码）
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONNOUSERSITE=1
if exist runtime\python.exe (set "PY=runtime\python.exe") else (if exist .venv\Scripts\python.exe (set "PY=.venv\Scripts\python.exe") else (set "PY=python"))
"%PY%" tools\launch.py %*
pause
