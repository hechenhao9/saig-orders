@echo off
chcp 65001 >nul
rem 填写大模型 Key 并测试（文字 / 看图 / 画图）。Key 只存在本机 llm.env，不会进 GitHub。
cd /d %~dp0
if exist runtime\python.exe (set PY=runtime\python.exe) else if exist .venv\Scripts\python.exe (set PY=.venv\Scripts\python.exe) else (where py >nul 2>nul && (set PY=py -3) || (set PY=python))
%PY% tools\llm_setup.py %*
