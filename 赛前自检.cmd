@echo off
chcp 65001 >nul
rem 赛前自检：依赖、模型、端口、局域网地址、浏览器
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONNOUSERSITE=1
if exist runtime\python.exe (set "PY=runtime\python.exe") else (if exist .venv\Scripts\python.exe (set "PY=.venv\Scripts\python.exe") else (set "PY=python"))
"%PY%" tools\selfcheck.py
pause
