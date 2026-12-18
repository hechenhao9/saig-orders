@echo off
chcp 65001 >nul
rem 豚豚互助 #11–#16 一键启动（Windows）。用法：双击；或 start-tuntun.cmd 12 打开 #12；start-tuntun.cmd 11 lan 让同一 Wi-Fi 的手机扫码进入
setlocal
cd /d %~dp0
set ORDER=%1
if "%ORDER%"=="" set ORDER=11
if /i "%2"=="lan" set SAIG_HOST=0.0.0.0
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist .venv-tuntun\Scripts\python.exe (
  echo 首次运行：创建虚拟环境并安装 4 个依赖（约 1 分钟，需联网一次）...
  %PY% -m venv .venv-tuntun || goto :nopython
  .venv-tuntun\Scripts\python -m pip install -q -r requirements-tuntun.txt || goto :fail
)
.venv-tuntun\Scripts\python run.py %ORDER%
goto :eof
:nopython
echo 没找到 Python。请先安装 Python 3.10 以上（https://www.python.org/downloads/ ，勾选 Add to PATH）。
pause & goto :eof
:fail
echo 安装失败，请检查网络后重试。
pause
