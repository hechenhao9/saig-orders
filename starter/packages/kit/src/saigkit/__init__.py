"""saigkit：各题共用的后端底座。

每道题只写自己的业务（模型、接口、提示词），下面这些都从这里拿：

- ``settings``  配置（.env）
- ``db``        数据库（SQLAlchemy，默认 SQLite）
- ``llm``       大模型（OpenAI 兼容接口，重试、换备用模型、结构化输出、流式、调用记录）
- ``app``       应用工厂（健康检查、统一报错、托管前端页面）
"""

from saigkit.app import create_app
from saigkit.db import TYPE_ANNOTATIONS, SessionDep, SessionFactoryDep
from saigkit.llm import LLMDep
from saigkit.order import Order
from saigkit.settings import Settings, get_settings

__all__ = [
    "TYPE_ANNOTATIONS",
    "LLMDep",
    "Order",
    "SessionDep",
    "SessionFactoryDep",
    "Settings",
    "create_app",
    "get_settings",
]
