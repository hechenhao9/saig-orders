"""测试夹具：内存数据库 + 大模型替身，不联网、不写盘。"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from saigkit import Order, Settings, create_app
from saigkit.llm import FakeLLM

ORDER_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ORDER_ROOT / "backend"))


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def client(llm: FakeLLM) -> Iterator[TestClient]:
    from order00.models import Base
    from order00.routes import router

    app = create_app(
        Order.load(ORDER_ROOT),
        routers=[router],
        metadata=Base.metadata,
        settings=Settings(_env_file=None),
        llm=llm,
        database_url="sqlite://",
    )
    with TestClient(app) as http:
        yield http
