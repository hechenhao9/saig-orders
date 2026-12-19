"""让测试能直接导入本题后端模块（orders/<题>/backend/），并且只写临时台账。"""
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
COMMON = Path(__file__).resolve().parents[3] / "common"
for p in (BACKEND, COMMON):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


@pytest.fixture(autouse=True)
def isolated_ledger(tmp_path, monkeypatch):
    """测试产生的提示写进临时台账：正式台账 data/saig.db 是 #10 看板读的那一份，不能留下测试数据。"""
    from saig import db

    monkeypatch.setattr(db, "DATA", tmp_path / "data")
    monkeypatch.setattr(db, "SNAP", tmp_path / "data" / "snapshots")
    monkeypatch.setattr(db, "DB", tmp_path / "data" / "saig.db")
