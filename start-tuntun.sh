#!/usr/bin/env sh
# 豚豚互助 #11–#16 一键启动（macOS / Linux）。./start-tuntun.sh [题号] [lan]
cd "$(dirname "$0")"
ORDER=${1:-11}
[ "$2" = "lan" ] && export SAIG_HOST=0.0.0.0
if [ ! -x .venv-tuntun/bin/python ]; then
  python3 -m venv .venv-tuntun && .venv-tuntun/bin/pip install -q -r requirements-tuntun.txt || exit 1
fi
exec .venv-tuntun/bin/python run.py "$ORDER"
