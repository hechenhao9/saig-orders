"""仓库根目录的定位。"""

from __future__ import annotations

import os
from functools import cache
from pathlib import Path

_MARKER = "competition.toml"


@cache
def repo_root() -> Path:
    """仓库根目录：环境变量 SAIG_ROOT，否则从当前目录往上找 competition.toml。"""
    if env := os.environ.get("SAIG_ROOT"):
        return Path(env).resolve()
    here = Path.cwd().resolve()
    for folder in (here, *here.parents):
        if (folder / _MARKER).is_file():
            return folder
    raise RuntimeError(f"找不到仓库根目录：请在仓库里运行，或设置 SAIG_ROOT（根目录里应有 {_MARKER}）")
