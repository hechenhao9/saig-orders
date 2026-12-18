@echo off
chcp 65001 >nul
rem 一键启动（Windows）：首次会自动建虚拟环境并安装依赖（约 5–10 分钟，需联网一次），之后离线可用。
rem 用法：双击，或 start.cmd 01
setlocal
cd /d %~dp0
set ORDER=%1
if "%ORDER%"=="" set ORDER=01
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist .venv\Scripts\python.exe (
  echo [1/2] 创建虚拟环境 .venv ...
  %PY% -m venv .venv || goto :nopython
  echo [2/2] 安装依赖（CPU 版）...
  .venv\Scripts\python -m pip install -U pip
  .venv\Scripts\python -m pip install -r requirements.txt || goto :fail
)
.venv\Scripts\python tools\check_models.py || goto :fail
.venv\Scripts\python run.py %ORDER%
goto :eof
:nopython
echo 没找到 Python。请先安装 Python 3.10 以上（https://www.python.org/downloads/ ，勾选 Add to PATH）。
pause & goto :eof
:fail
echo 安装或校验失败，请把上面的报错截图发给我们。
pause
