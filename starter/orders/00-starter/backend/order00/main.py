"""后端入口：``python -m saigkit.run 00``。"""

from pathlib import Path

from order00.models import Base
from order00.routes import router
from saigkit import Order, create_app

order = Order.load(Path(__file__).resolve().parents[2])
app = create_app(order, routers=[router], metadata=Base.metadata)
