#!/usr/bin/env bash
# 一键启动（macOS / Linux）：./start.sh 01
set -e
cd "$(dirname "$0")"
ORDER="${1:-01}"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install -U pip
  .venv/bin/python -m pip install -r requirements.txt
fi
.venv/bin/python tools/check_models.py
exec .venv/bin/python run.py "$ORDER"
